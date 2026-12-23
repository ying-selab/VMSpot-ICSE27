import os
import argparse
import json
import pathlib
import re
import uuid
import time

from google import genai
from google.genai import types
from openai import OpenAI

from wrappers.claude_wrapper import claude_message_with_tracing
from wrappers.ollama_wrapper import ollama_with_web_search
from wrappers.openai_wrapper import infron_web_search_message, infron_output_text
from wrappers.save_result_to_google_sheet import save_result_to_sheet

from wrappers.utils import validate_cve_link, fetch_cve_description, initialize_phoenix_tracing

SYSTEM_PROMPT = """You are a Java vulnerable method analysis expert. Your task is to analyze the provided CVE description and GitHub commit link to identify the vulnerable methods.

Input:
1.CVE Description: A textual description of the vulnerability. May contain explicit references to specific classes, methods.
2.GitHub Commit Link: A URL pointing to the fix commit on GitHub. You need to visit this link to understand the code changes between the vulnerable version and the fixed version.

Output Format: { "vulnerable_methods":
    [ { "rank": 1, "method": "full.package.path.ClassName.methodName(ParameterType1 parameterName1， ParameterType2 parameterName2,.....)"}，{ "rank": 2, "method": "full.package.path.ClassName.methodName(ParameterType1 parameterName1， ParameterType2 parameterName2,.....)"}，{ "rank": 3, "method": "full.package.path.ClassName.methodName(ParameterType1 parameterName1， ParameterType2 parameterName2,.....)"}...]}
    If no vulnerable method can be found, output: { "vulnerable_methods": [] }
"""


def generate_content_with_llm(system_prompt: str, user_prompt: str, model_type: str = "gemini", model_name: str = None, commit_url: str = None):
    if model_type.lower() == "gemini":
        # Use Gemini API
        if not os.getenv("GOOGLE_API_KEY"):
            raise RuntimeError("GOOGLE_API_KEY not set for Gemini model")

        client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])

        # Enable Google Search grounding
        grounding_tool = types.Tool(
            google_search=types.GoogleSearch()
        )

        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            system_instruction=system_prompt,
            tools=[grounding_tool]
            # temperature=0.0
        )

        resp = client.models.generate_content(
            model=model_name,
            contents=[{"role": "user", "parts": [{"text": user_prompt}]}],
            config=config
        )

        return resp

    elif model_type.lower() == "ollama":
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]

        return ollama_with_web_search(messages, str(uuid.uuid4()), commit_url)

    elif model_type.lower() == "openai":
        # Use OpenAI API
        if not os.getenv("OPENAI_API_KEY"):
            raise RuntimeError("OPENAI_API_KEY not set for OpenAI model")

        if model_name is None:
            model_name = "gpt-5.1"

        client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])

        # Combine system and user prompts for GPT-5.1 input
        combined_input = f"{system_prompt}\n\n{user_prompt}"

        response = client.responses.create(
            model=model_name,
            input=combined_input,
            tools=[{"type": "web_search"}],
            reasoning={"effort": "high"},
        )

        return response

    elif model_type.lower() == "infron":
        # Gemini via the gateway: Google Search grounding on Vertex AI, reasoning effort high
        return infron_web_search_message(model_name, system_prompt, user_prompt)

    elif model_type.lower() == "claude":
        # Use the manual tracing wrapper for Claude
        message = claude_message_with_tracing(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model_name=model_name,
            session_id=str(uuid.uuid4()),
            commit_url=commit_url,
            max_tokens=16384,
            output_schema={
                "type": "json_schema",
                "schema": {
                    "type": "object",
                    "properties": {
                        "vulnerable_methods": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "rank": {"type": "integer"},
                                    "method": {"type": "string"}
                                },
                                "required": ["rank", "method"],
                                "additionalProperties": False
                            }
                        }
                    },
                    "required": ["vulnerable_methods"],
                    "additionalProperties": False
                }
            },
            tools_enabled=True
        )

        return message

    else:
        raise ValueError(f"Unsupported model_type: {model_type}. Use 'gemini', 'ollama', 'openai', 'claude' or 'infron'.")


# Extract CVE ID from a CVE link
def extract_cve_id_from_link(cve_link):
    match = re.search(r'(CVE-\d{4}-\d+)', cve_link, re.IGNORECASE)
    if match:
        return match.group(1).upper()
    
    raise ValueError(f"Could not extract CVE ID from link: {cve_link}")


def run(commit_url, cve_text, out, cve_link=None, upload_to_sheet=False, sheet_column=None, model_type='gemini', model_name=None, sheet_name=None):

    print(f"Step 1: Preparing analysis with commit URL: {commit_url}")
    print(f"CVE Description: {cve_text[:200]}..." if len(cve_text) > 200 else f"CVE Description: {cve_text}")

    print(f"\nStep 2: Analyzing with Large Language Model (using {model_type})...")
    print("The LLM will visit the GitHub commit link to examine the code changes.")

    prompt = (
        f"Here is the CVE description:\n---\n{cve_text}\n---\n\n"
        f"Here is the GitHub commit link for the fix:\n---\n{commit_url}\n---\n\n"
        f"Please visit the GitHub commit link to examine the code changes and identify the vulnerable methods based on the CVE description and the code modifications you observe."
    )

    # Record start time for duration tracking
    start_time = time.time()

    # Use the unified LLM wrapper function
    response = generate_content_with_llm(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=prompt,
        model_type=model_type,
        model_name=model_name,
        commit_url=commit_url,
    )

    # Calculate actual duration
    duration_seconds = time.time() - start_time

    # Extract result text and tokens based on model type
    if model_type.lower() == "ollama":
        # For ollama, response is the ollama response object
        result_text = response.message.content
        input_tokens = getattr(response, 'prompt_eval_count', 0)
        output_tokens = getattr(response, 'eval_count', 0)
    elif model_type.lower() == "gemini":
        result_text = response.text
        input_tokens = response.usage_metadata.prompt_token_count
        output_tokens = response.usage_metadata.total_token_count - input_tokens
    elif model_type.lower() == "claude":
        # Extract text content (filter out thinking blocks)
        result_text = ""
        for block in response.content:
            if hasattr(block, 'type'):
                if block.type == 'text':
                    result_text = block.text
        input_tokens = response.usage.input_tokens
        output_tokens = response.usage.output_tokens
    elif model_type.lower() == "openai":
        result_text = response.output_text
        input_tokens = response.usage.input_tokens
        output_tokens = response.usage.output_tokens
    elif model_type.lower() == "infron":
        result_text = infron_output_text(response)
        input_tokens = response.usage.prompt_tokens
        output_tokens = response.usage.total_tokens - input_tokens  # same formula as the gemini branch
        # Keep the grounding evidence (search queries, sources) next to the result file
        message = response.choices[0].message.model_dump()
        grounding = {"finish_reason": response.choices[0].finish_reason,
                     # OpenRouter: the upstream reason behind a generic "error" (e.g. SAFETY, RECITATION)
                     "native_finish_reason": (response.choices[0].model_extra or {}).get("native_finish_reason"),
                     "usage": response.usage.model_dump(),
                     "grounding_metadata": message.get("grounding_metadata"), "annotations": message.get("annotations")}
        pathlib.Path(out).with_suffix(".grounding.json").write_text(json.dumps(grounding, ensure_ascii=False, indent=2), encoding="utf-8")
        meta = grounding["grounding_metadata"] or {}  # Infron; OpenRouter returns the sources as annotations
        sources = len(meta.get('groundingChunks') or []) or len(grounding["annotations"] or [])
        print(f"Grounding: {sources} sources, queries {meta.get('webSearchQueries')}, "
              f"finish_reason {grounding['finish_reason']} (native {grounding['native_finish_reason']})")

    print("Analysis complete.")
    print(f"Token usage - Input: {input_tokens}, Output: {output_tokens}")
    print(f"Duration: {duration_seconds:.2f} seconds")
    
    # Debug output
    print("\n" + "="*80)
    print("MODEL RESPONSE:")
    print("="*80)
    print(result_text)
    print("="*80 + "\n")

    # Validate output format
    try:
        result_json = json.loads(result_text)
        print(f"Successfully parsed JSON with keys: {list(result_json.keys())}")
        
        if "vulnerable_methods" in result_json:
            methods = result_json['vulnerable_methods']
            if len(methods) == 0:
                print("\nNo root vulnerable methods identified.")
                print("This could mean:")
                print("  - AST diff is empty and CVE doesn't mention specific methods")
                print("  - No removed/modified methods found in AST diff")
                print("  - Unable to determine root cause from available information")
            else:
                print(f"\nFound {len(methods)} vulnerable method(s) (ranked by likelihood):\n")
                for method_info in methods:
                    rank = method_info.get('rank', '?')
                    change_type = method_info.get('change_type', 'N/A')
                    method = method_info.get('method', 'N/A')
                    reason = method_info.get('reason', 'N/A')
                    mentioned_in_cve = method_info.get('mentioned_in_cve', False)
                    related = method_info.get('related_changes', [])

                    print(f"{'='*80}")
                    cve_marker = " [Explicitly mentioned in CVE]" if mentioned_in_cve else ""
                    print(f"Rank #{rank}{cve_marker} | Change: {change_type}")
                    print(f"{'='*80}")
                    print(f"Method: {method}")
                    print(f"Reason: {reason}")
                    if related:
                        print(f"Related changes:")
                        for rel in related:
                            print(f"  - {rel}")
                    print()
        else:
            print("Warning: 'vulnerable_methods' key not found in output")
            print(f"Available keys: {list(result_json.keys())}")
    except json.JSONDecodeError as e:
        print(f"ERROR: Output is not valid JSON - {e}")
        print(f"First 500 chars of response: {result_text[:500]}")

    pathlib.Path(out).write_text(result_text, encoding="utf-8")
    print(f"\nOutput successfully written to {out}")

    # Upload result to Google Sheets
    if upload_to_sheet:
        if not cve_link:
            print("\nWARNING: Cannot upload to Google Sheets - CVE link not provided")
        else:
            print("\n" + "="*80)
            print("Uploading results to Google Sheets...")
            if sheet_column:
                print(f"Target column: {sheet_column}")
            print("="*80)
            try:
                # Use custom column name if provided, otherwise use default
                column_name = sheet_column if sheet_column else 'Vulnerable Methods (Tool Result)'
                success = save_result_to_sheet(sheet_name, out, cve_link, column_name, input_tokens, output_tokens, duration_seconds)
                if success:
                    print("✓ Successfully uploaded to Google Sheets")
                else:
                    print("✗ Failed to upload to Google Sheets")
            except Exception as e:
                print(f"✗ Error uploading to Google Sheets: {e}")
                import traceback
                traceback.print_exc()

    return result_text

if __name__ == '__main__':
    p = argparse.ArgumentParser(description="Analyze CVE and GitHub commit link to find the root cause methods using LLM.")
    p.add_argument('--commit-url', required=True, help="GitHub commit URL (e.g., https://github.com/owner/repo/commit/hash)")
    p.add_argument('--cve-link', required=True, help="CVE link (e.g., https://www.cve.org/CVERecord?id=CVE-2025-7365)")
    p.add_argument('--out', default='agent_output.json', help="Output JSON file path.")
    p.add_argument('--upload-to-sheet', action='store_true', help="Upload results to Google Sheets (requires credentials.json)")
    p.add_argument('--sheet-column', help="Custom column name for ablation experiments (e.g., 'ablation_no_ast_diff')")
    p.add_argument('--model-type', default='gemini', choices=['gemini', 'ollama', 'openai', 'claude', 'infron'], help="LLM model type to use (default: gemini)")
    p.add_argument('--model-name', default=None, help="Specific model name (e.g., 'gemini-2.5-pro' for Gemini, 'gpt-oss:120b' for Ollama, 'gpt-5.1' for OpenAI)")
    p.add_argument('--enable-tracing', action='store_true', help="Enable Phoenix AI tracing (default: disabled)")
    p.add_argument('--sheet-name', default='', help="google sheet name to use")
    p.add_argument('--row-number', default=0, help="row number")

    args = p.parse_args()

    # Initialize Phoenix tracing if enabled
    initialize_phoenix_tracing(args.sheet_name)

    # Validate commit URL format (no need to parse, pass directly to LLM)
    if not (args.commit_url.startswith('https://github.com/') or args.commit_url.startswith('http://github.com/')):
        p.error(f"Invalid GitHub commit URL: {args.commit_url}\nExpected format: https://github.com/owner/repo/commit/hash or http://github.com/owner/repo/commit/hash")

    # Validate CVE link
    try:
        cve_link = validate_cve_link(args.cve_link)
    except ValueError as e:
        p.error(str(e))

    # Fetch CVE description
    print(f"\nFetching CVE description from link...")
    try:
        cve_text = fetch_cve_description(cve_link)
        print(f"CVE description fetched successfully\n")
    except Exception as e:
        p.error(f"Failed to fetch CVE description: {e}")

    run(args.commit_url, cve_text, args.out, cve_link, args.upload_to_sheet, args.sheet_column, args.model_type, args.model_name, args.sheet_name)
