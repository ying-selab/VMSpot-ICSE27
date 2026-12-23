import json
import anthropic
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from openinference.semconv.trace import SpanAttributes
from openinference.instrumentation import using_session

tracer = trace.get_tracer(__name__)


@tracer.start_as_current_span(name="agent", attributes={SpanAttributes.OPENINFERENCE_SPAN_KIND: "llm"})
def claude_message_with_tracing(
    system_prompt: str,
    user_prompt: str,
    model_name: str,
    session_id: str,
    commit_url: str = None,
    max_tokens: int = 16384,
    output_schema: dict = None,
    tools_enabled: bool = False,
):
    client = anthropic.Anthropic()

    llm_span = trace.get_current_span()
    llm_span.update_name(commit_url)
    llm_span.set_attribute("url", commit_url)
    llm_span.set_attribute("llm.model_name", model_name)

    # Build messages
    messages = [{"role": "user", "content": user_prompt}]

    # Record input
    input_dict = {
        "system": system_prompt,
        "messages": messages,
        "model": model_name,
        "max_tokens": max_tokens,
        "betas": ["structured-outputs-2025-11-13"],
        "output_format": output_schema if output_schema else None
    }
    llm_span.set_attribute("input.value", json.dumps(input_dict, ensure_ascii=False, indent=2, default=str))
    llm_span.set_attribute("input.mime_type", "application/json")
    tools = [{
        "type": "web_search_20250305",
        "name": "web_search",
        "max_uses": 5
    }]
    try:
        message = client.beta.messages.create(
            max_tokens=max_tokens,
            system=system_prompt,
            model=model_name,
            messages=messages,
            thinking={
                "type": "enabled",
                "budget_tokens": 10000
            },
            betas=["structured-outputs-2025-11-13"],
            output_format=output_schema,
            tools=tools if tools_enabled else []
        )

        # Extract token usage
        input_tokens = message.usage.input_tokens
        output_tokens = message.usage.output_tokens
        total_tokens = input_tokens + output_tokens

        # Extract content (separate thinking and text blocks)
        content_text = ""
        thinking_text = ""
        for block in message.content:
            if hasattr(block, 'type'):
                if block.type == 'text':
                    content_text = block.text
                elif block.type == 'thinking':
                    thinking_text = block.thinking

        # Build output dict
        output_dict = {
            "id": message.id,
            "model": message.model,
            "role": message.role,
            "content": content_text,
            "thinking": thinking_text,
            "stop_reason": message.stop_reason,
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

        # Set success status
        llm_span.set_status(Status(StatusCode.OK))

        return message

    except Exception as e:
        # Record error in span
        llm_span.set_status(Status(StatusCode.ERROR, str(e)))
        llm_span.record_exception(e)
        raise
