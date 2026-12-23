from typing import Union
import re
import requests
import json

from openinference.instrumentation import using_session
from openinference.semconv.trace import SpanAttributes

from ollama import WebFetchResponse, WebSearchResponse, Client
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from config import SEARXNG_URL, CRAWL4AI_URL, CRAWL4AI_API_TOKEN, OLLAMA_HOST, TOOL_RESULT_LIMIT

tracer = trace.get_tracer(__name__)


def web_search(query: str) -> WebSearchResponse:
    """
    Perform web search using SearXNG endpoint
    """
    try:
        response = requests.get(
            SEARXNG_URL,
            params={
                'q': query,
                'format': 'json',
                'language': 'en'
            },
            timeout=30
        )
        response.raise_for_status()
        data = response.json()

        results = []
        for item in data.get('results', [])[:10]:  # Limit to top 10 results
            results.append({
                'title': item.get('title', ''),
                'url': item.get('url', ''),
                'content': item.get('content', '') or item.get('snippet', '')
            })
        print(results)
        # Wrap in WebSearchResponse
        return WebSearchResponse(results=results)

    except Exception as e:
        print(f"Error in web_search: {e}")
        # Return empty results on error
        return WebSearchResponse(results=[])


GITHUB_COMMIT_URL = re.compile(r"https?://github\.com/[^/]+/[^/]+/commit/[0-9a-f]+/?(?:[?#].*)?$")  # same page with #diff-... anchors


def strip_github_commit_page(content: str) -> str:
    """
    GitHub commit pages now render ~8K characters of site navigation plus a file tree before the diff, so the
    8000-character cap on tool results cut the diff off entirely (when the original experiments ran, the diff
    started within the first ~600 characters). Keep the commit header and the per-file diffs only.
    """
    start = content.find("# Commit ")
    if start == -1:
        return content
    first_file = content.find("### [`", start)
    if first_file == -1:
        return content[start:]
    tree = content.find("## File tree", start, first_file)
    return content[start:tree if tree != -1 else first_file] + content[first_file:]


def web_fetch(url: str) -> WebFetchResponse:
    """
    Fetch and extract content from URL using Crawl4AI endpoint
    """
    try:
        response = requests.post(
            CRAWL4AI_URL,
            json={'urls': [url]},
            headers={'Authorization': f'Bearer {CRAWL4AI_API_TOKEN}'} if CRAWL4AI_API_TOKEN else None,
            timeout=60
        )
        response.raise_for_status()
        data = response.json()

        # Extract first result from results array
        if data.get('success') and data.get('results'):
            result = data['results'][0]
            metadata = result.get('metadata', {})
            markdown_data = result.get('markdown', {})
            links_data = result.get('links', {})

            # Extract links
            all_links = []
            if isinstance(links_data, dict):
                all_links.extend([link.get('href', '') for link in links_data.get('external', [])])
                all_links.extend([link.get('href', '') for link in links_data.get('internal', [])])

            content = markdown_data.get('raw_markdown', '') or result.get('cleaned_html', '')
            if GITHUB_COMMIT_URL.match(url):
                content = strip_github_commit_page(content)

            # Wrap in WebFetchResponse
            return WebFetchResponse(
                title=metadata.get('title', ''),
                content=content,
                links=all_links[:20]  # Limit to 20 links
            )
        else:
            return WebFetchResponse(title='', content='No results returned', links=[])

    except Exception as e:
        print(f"Error in web_fetch: {e}")
        # Return empty response on error
        return WebFetchResponse(title='', content=f'Error fetching URL: {str(e)}', links=[])


def format_tool_results(
        results: Union[WebSearchResponse, WebFetchResponse],
        user_search: str,
):
    output = []
    if isinstance(results, WebSearchResponse):
        output.append(f'Search results for "{user_search}":')
        for result in results.results:
            output.append(f'{result.title}' if result.title else f'{result.content}')
            output.append(f'   URL: {result.url}')
            output.append(f'   Content: {result.content}')
            output.append('')
        return '\n'.join(output).rstrip()

    elif isinstance(results, WebFetchResponse):
        output.append(f'Fetch results for "{user_search}":')
        output.extend(
            [
                f'Title: {results.title}',
                f'URL: {user_search}' if user_search else '',
                f'Content: {results.content}',
            ]
        )
        if results.links:
            output.append(f'Links: {", ".join(results.links)}')
        output.append('')
        return '\n'.join(output).rstrip()

# TOOL_RESULT_LIMIT='budget' (holdout runs): instead of capping every tool result at ~2000 tokens, truncate tool
# results to whatever is left of this context budget, and stop the run (counted as a failure) once it is used up
TOKEN_BUDGET = 64 * 1024
CHARS_PER_TOKEN = 4  # same estimate as the ~2000-token (2000 * 4 characters) per-result cap


@tracer.start_as_current_span(name="agent", attributes={SpanAttributes.OPENINFERENCE_SPAN_KIND: "agent"})
def ollama_with_web_search(messages, session_id, commit_url):
    available_tools = {'web_search': web_search, 'web_fetch': web_fetch}
    tracer = trace.get_tracer(__name__)
    client = Client(host=OLLAMA_HOST)
    model_name = 'gpt-oss:120b'
    current_span = trace.get_current_span()
    current_span.update_name(commit_url)
    current_span.set_attribute("url", commit_url)
    iteration = 0
    with using_session(session_id):
        while True:
            if iteration > 30:
                raise Exception("Iteration limit reached")
            iteration += 1
            try:
                # Create a new child span for each LLM call
                with tracer.start_as_current_span(
                    name=f"llm_{model_name}",
                    attributes={"openinference.span.kind": "LLM"}
                ) as llm_span:
                    # Set LLM span attributes
                    llm_span.set_attribute("llm.model_name", model_name)

                    # Record input
                    input_dict = {
                        "messages": messages,
                        "model": model_name,
                        "think": "high",
                        "tools": ["web_search", "web_fetch"]
                    }
                    llm_span.set_attribute("input.value", json.dumps(input_dict, ensure_ascii=False, indent=2, default=str))
                    llm_span.set_attribute("input.mime_type", "application/json")

                    response = client.chat(model=model_name, messages=messages, tools=[web_search, web_fetch], think="high")

                    # Extract token usage
                    input_tokens = getattr(response, 'prompt_eval_count', 0)
                    output_tokens = getattr(response, 'eval_count', 0)
                    total_tokens = input_tokens + output_tokens

                    # Get thinking and content
                    thinking_text = response.message.thinking if hasattr(response.message,
                                                                         'thinking') and response.message.thinking else ""
                    content_text = response.message.content if response.message.content else ""

                    # Get tool calls if any
                    tool_calls_data = []
                    if response.message.tool_calls:
                        for tc in response.message.tool_calls:
                            tool_calls_data.append({
                                "function": {
                                    "name": tc.function.name,
                                    "arguments": tc.function.arguments
                                }
                            })

                    # Build output dict
                    output_dict = {
                        "id": f"chatcmpl-{hash(str(response.created_at))}",
                        "created_at": response.created_at,
                        "model": response.model,
                        "thinking": thinking_text,
                        "content": content_text,
                        "tool_calls": tool_calls_data,
                        "usage": {
                            "input_tokens": input_tokens,
                            "output_tokens": output_tokens,
                            "total_tokens": total_tokens
                        }
                    }

                    # Record output
                    llm_span.set_attribute("output.value", json.dumps(output_dict, ensure_ascii=False, indent=2, default=str))
                    llm_span.set_attribute("output.mime_type", "application/json")

                    # Record token usage
                    llm_span.set_attribute("llm.token_count.prompt", input_tokens)
                    llm_span.set_attribute("llm.token_count.completion", output_tokens)
                    llm_span.set_attribute("llm.token_count.total", total_tokens)

                    llm_span.set_status(Status(StatusCode.OK))

                if response.message.thinking:
                    print('Thinking: ')
                    print(response.message.thinking[0:100] + '\n\n', flush=True)
                if response.message.content:
                    print('Content: ')
                    print(response.message.content[0:100] + '\n', flush=True)

                messages.append(response.message)

                if response.message.tool_calls:
                    if TOOL_RESULT_LIMIT == 'budget':
                        # conversation size after this turn, as counted by Ollama
                        remaining_chars = (TOKEN_BUDGET - input_tokens - output_tokens) * CHARS_PER_TOKEN
                        if remaining_chars <= 0:
                            raise Exception("Token budget exceeded")
                    for tool_call in response.message.tool_calls:
                        function_to_call = available_tools.get(tool_call.function.name)
                        if function_to_call:
                            # Create a TOOL span for each tool call
                            with tracer.start_as_current_span(
                                name=f"tool_{tool_call.function.name}",
                                attributes={"openinference.span.kind": "TOOL"}
                            ) as tool_span:
                                args = tool_call.function.arguments

                                # Record tool call details
                                tool_span.set_attribute("tool_call.function.name", tool_call.function.name)
                                tool_span.set_attribute("tool_call.function.arguments", json.dumps(args, ensure_ascii=False))
                                tool_span.set_attribute("input.value", json.dumps(args, ensure_ascii=False, indent=2))
                                tool_span.set_attribute("input.mime_type", "application/json")

                                try:
                                    result: Union[WebSearchResponse, WebFetchResponse] = function_to_call(**args)

                                    print('Result from tool call name:', tool_call.function.name, 'with arguments:', flush=True)
                                    print(args, flush=True)
                                    print()

                                    user_search = args.get('query', '') or args.get('url', '')
                                    formatted_tool_results = format_tool_results(result, user_search=user_search)
                                    if TOOL_RESULT_LIMIT == 'budget':
                                        if remaining_chars <= 0:
                                            raise Exception("Token budget exceeded")
                                        # truncate to what is left of the context budget
                                        formatted_tool_results = formatted_tool_results[:remaining_chars]
                                        remaining_chars -= len(formatted_tool_results)
                                    else:
                                        # caps the result at ~2000 tokens
                                        formatted_tool_results = formatted_tool_results[:2000 * 4]

                                    print(formatted_tool_results[:600], flush=True)
                                    print()

                                    # Record tool output
                                    output_data = {
                                        "result": formatted_tool_results,
                                        "tool_name": tool_call.function.name
                                    }
                                    tool_span.set_attribute("output.value", json.dumps(output_data, ensure_ascii=False, indent=2))
                                    tool_span.set_attribute("output.mime_type", "application/json")
                                    tool_span.set_status(Status(StatusCode.OK))

                                    messages.append({
                                        'role': 'tool',
                                        'content': formatted_tool_results,
                                        'tool_name': tool_call.function.name
                                    })
                                except TypeError as type_error:
                                    # Handle parameter mismatch errors - return error to LLM so it can retry
                                    error_message = f"Error: {str(type_error)}\n\nPlease check the function signature and use only the correct parameters."
                                    print(f'Tool call error: {error_message}')

                                    tool_span.set_attribute("output.value", json.dumps({"error": error_message}, ensure_ascii=False))
                                    tool_span.set_attribute("output.mime_type", "application/json")
                                    tool_span.set_status(Status(StatusCode.ERROR, str(type_error)))
                                    tool_span.record_exception(type_error)

                                    # Return error to LLM so it can see the problem and retry
                                    messages.append({
                                        'role': 'tool',
                                        'content': error_message,
                                        'tool_name': tool_call.function.name
                                    })
                                except Exception as tool_error:
                                    # Handle other errors - log and re-raise
                                    tool_span.set_status(Status(StatusCode.ERROR, str(tool_error)))
                                    tool_span.record_exception(tool_error)
                                    raise
                        else:
                            print(f'Tool {tool_call.function.name} not found')
                            messages.append({
                                'role': 'tool',
                                'content': f'Tool {tool_call.function.name} not found',
                                'tool_name': tool_call.function.name
                            })
                else:
                    # no more tool calls, we can stop the loop and return the result
                    return response

            except Exception as e:
                # This will be caught by the outer agent span
                raise

@tracer.start_as_current_span(name="agent", attributes={SpanAttributes.OPENINFERENCE_SPAN_KIND: "agent"})
def ollama_message(messages, session_id, commit_url, think=None):
    if think is None:
        think = "high"
    client = Client(host=OLLAMA_HOST)
    model_name = 'gpt-oss:120b'
    llm_span = trace.get_current_span()
    llm_span.set_attribute("url", commit_url)

    # Set LLM span attributes
    llm_span.set_attribute("llm.model_name", model_name)

    # Record input
    input_dict = {
        "messages": messages,
        "model": model_name,
        "think": think,
    }
    llm_span.set_attribute("input.value", json.dumps(input_dict, ensure_ascii=False, indent=2, default=str))
    llm_span.set_attribute("input.mime_type", "application/json")

    response = client.chat(model=model_name, messages=messages, think=think, format='json')

    # Extract token usage
    input_tokens = getattr(response, 'prompt_eval_count', 0)
    output_tokens = getattr(response, 'eval_count', 0)
    total_tokens = input_tokens + output_tokens

    # Get thinking and content
    thinking_text = response.message.thinking if hasattr(response.message,
                                                         'thinking') and response.message.thinking else ""
    content_text = response.message.content if response.message.content else ""

    # Build output dict
    output_dict = {
        "id": f"chatcmpl-{hash(str(response.created_at))}",
        "created_at": response.created_at,
        "model": response.model,
        "thinking": thinking_text,
        "content": content_text,
        "usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens
        }
    }

    # Record output
    llm_span.set_attribute("output.value", json.dumps(output_dict, ensure_ascii=False, indent=2, default=str))
    llm_span.set_attribute("output.mime_type", "application/json")

    # Record token usage
    llm_span.set_attribute("llm.token_count.prompt", input_tokens)
    llm_span.set_attribute("llm.token_count.completion", output_tokens)
    llm_span.set_attribute("llm.token_count.total", total_tokens)

    llm_span.set_status(Status(StatusCode.OK))

    if response.message.thinking:
        print('Thinking: ')
        print(response.message.thinking[0:100] + '\n\n', flush=True)
    if response.message.content:
        print('Content: ')
        print(response.message.content[0:100] + '\n', flush=True)

    return response


if __name__ == "__main__":
    # Initialize Phoenix tracing
    # initialize_phoenix_tracing()

    # Run the ollama with web search
    ollama_with_web_search([{"role": "user", "content": "what is the headline today?"}])
