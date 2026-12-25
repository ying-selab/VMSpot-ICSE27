import os
import argparse
import json
import pathlib
import time
import uuid
from typing import Optional

from google import genai
from google.genai import types

from wrappers import openai_wrapper
from wrappers.agent_tools import tool_ast_diff, STATE
from tools.vcs_optimized import checkout_pair_optimized
from wrappers.claude_wrapper import claude_message_with_tracing
from wrappers.ollama_wrapper import ollama_message
from wrappers.save_result_to_google_sheet import save_result_to_sheet


from wrappers.utils import initialize_phoenix_tracing, parse_github_commit_url, validate_cve_link, fetch_cve_description

FULL_SYSTEM_PROMPT = """You are a Java vulnerable method analysis expert. Your task is to analyze the provided CVE description and corresponding code changes (in AST diff format) to identify the vulnerable methods.

Input:
1.CVE Description: A textual description of the vulnerability. May contain explicit references to specific classes, methods.
2.AST Diff For Non-Test File: A JSON object showing precise code changes between the vulnerable version and the fixed version.
3.AST Diff For The Test File: A JSON object showing precise code changes for the test file.

Analysis Steps:
1.Read the CVE description to understand the vulnerability and its type
2.If the AST diff is not empty, examine each item by kind:
(1)Methods explicitly mentioned in CVE, and called by any updated/modified test method
(2)Methods (removed/modified): Direct vulnerable implementations - these are the primary focus. Removed methods: completely deleted, indicating they cannot be fixed, usually the most severe vulnerabilities; Modified methods: have security flaws but can be patched
(3)Methods (added): Remediation solutions, useful for understanding the vulnerability but not root causes. Analyze which method they replace.
(4)Fields/Constants: Value changes affecting security logic. If constants change, methods that use them may contain hardcoded vulnerabilities.
(5)Annotations: Security configurations (e.g., @Validated, @Sanitized). If annotations are added to a  method, such an addition can indicate that the method was previously vulnerable.

3.Rank methods based on the criteria below, prioritized from highest to lowest:
(1)Methods explicitly mentioned in CVE and REMOVED or MODIFIED in AST diff
(2)Methods explicitly mentioned in CVE and in ast_diff_test that call them
(3)REMOVED or MODIFIED methods in AST diff (not explicitly mentioned in CVE)
(4)Methods explicitly mentioned in CVE but not found in AST diff: must be included, ranked lower
(5)ADDED methods: should not be vulnerable methods; they are remediation solutions
(6)Field/constant/annotation changes: can be mentioned in the reason to help explain why a certain removed/modified method is the vulnerable method

Output Format: { "vulnerable_methods":
    [ { "rank": 1, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}，{ "rank": 2, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}，{ "rank": 3, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}...]}
    If no vulnerable method can be found, output: { "vulnerable_methods": [] }
"""



SYSTEM_PROMPT_MISSING_1 = """You are a Java vulnerable method analysis expert. Your task is to to identify the vulnerable methods.

Input:
1.CVE Description: A textual description of the vulnerability. May contain explicit references to specific classes, methods.
2.AST Diff For Non-Test File: A JSON object showing precise code changes between the vulnerable version and the fixed version.
3.AST Diff For The Test File: A JSON object showing precise code changes for the test file.

Analysis Steps:
1.If the AST diff is not empty, examine each item by kind:
(1)Methods explicitly mentioned in CVE, and called by any updated/modified test method
(2)Methods (removed/modified): Direct vulnerable implementations - these are the primary focus. Removed methods: completely deleted, indicating they cannot be fixed, usually the most severe vulnerabilities; Modified methods: have security flaws but can be patched
(3)Methods (added): Remediation solutions, useful for understanding the vulnerability but not root causes. Analyze which method they replace.
(4)Fields/Constants: Value changes affecting security logic. If constants change, methods that use them may contain hardcoded vulnerabilities.
(5)Annotations: Security configurations (e.g., @Validated, @Sanitized). If annotations are added to a  method, such an addition can indicate that the method was previously vulnerable.

2.Rank methods based on the criteria below, prioritized from highest to lowest:
(1)Methods explicitly mentioned in CVE and REMOVED or MODIFIED in AST diff
(2)Methods explicitly mentioned in CVE and in ast_diff_test that call them
(3)REMOVED or MODIFIED methods in AST diff (not explicitly mentioned in CVE)
(4)Methods explicitly mentioned in CVE but not found in AST diff: must be included, ranked lower
(5)ADDED methods: should not be vulnerable methods; they are remediation solutions
(6)Field/constant/annotation changes: can be mentioned in the reason to help explain why a certain removed/modified method is the vulnerable method

Output Format: { "vulnerable_methods":
    [ { "rank": 1, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}，{ "rank": 2, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}，{ "rank": 3, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}...]}
    If no vulnerable method can be found, output: { "vulnerable_methods": [] }
"""

SYSTEM_PROMPT_MISSING_2 = """You are a Java vulnerable method analysis expert. Your task is to to identify the vulnerable methods.

Input:
1.CVE Description: A textual description of the vulnerability. May contain explicit references to specific classes, methods.
2.AST Diff For Non-Test File: A JSON object showing precise code changes between the vulnerable version and the fixed version.
3.AST Diff For The Test File: A JSON object showing precise code changes for the test file.

Analysis Steps:
1.Read the CVE description to understand the vulnerability and its type
2.Rank methods based on the criteria below, prioritized from highest to lowest:
(1)Methods explicitly mentioned in CVE and REMOVED or MODIFIED in AST diff
(2)Methods explicitly mentioned in CVE and in ast_diff_test that call them
(3)REMOVED or MODIFIED methods in AST diff (not explicitly mentioned in CVE)
(4)Methods explicitly mentioned in CVE but not found in AST diff: must be included, ranked lower
(5)ADDED methods: should not be vulnerable methods; they are remediation solutions
(6)Field/constant/annotation changes: can be mentioned in the reason to help explain why a certain removed/modified method is the vulnerable method

Output Format: { "vulnerable_methods":
    [ { "rank": 1, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}，{ "rank": 2, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}，{ "rank": 3, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}...]}
    If no vulnerable method can be found, output: { "vulnerable_methods": [] }
"""

SYSTEM_PROMPT_MISSING_3 = """You are a Java vulnerable method analysis expert. Your task is to to identify the vulnerable methods.

Input:
1.CVE Description: A textual description of the vulnerability. May contain explicit references to specific classes, methods.
2.AST Diff For Non-Test File: A JSON object showing precise code changes between the vulnerable version and the fixed version.
3.AST Diff For The Test File: A JSON object showing precise code changes for the test file.

Analysis Steps:
1.Read the CVE description to understand the vulnerability and its type
2.If the AST diff is not empty, examine each item by kind:
(1)Methods explicitly mentioned in CVE, and called by any updated/modified test method
(2)Methods (removed/modified): Direct vulnerable implementations - these are the primary focus. Removed methods: completely deleted, indicating they cannot be fixed, usually the most severe vulnerabilities; Modified methods: have security flaws but can be patched
(3)Methods (added): Remediation solutions, useful for understanding the vulnerability but not root causes. Analyze which method they replace.
(4)Fields/Constants: Value changes affecting security logic. If constants change, methods that use them may contain hardcoded vulnerabilities.
(5)Annotations: Security configurations (e.g., @Validated, @Sanitized). If annotations are added to a  method, such an addition can indicate that the method was previously vulnerable.

Output Format: { "vulnerable_methods":
    [ { "rank": 1, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}，{ "rank": 2, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}，{ "rank": 3, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}...]}
    If no vulnerable method can be found, output: { "vulnerable_methods": [] }
"""

# Global counter for project index (auto-increments from 1)
_project_counter = 1

def generate_content_with_llm(system_prompt: str, user_prompt: str, model_type: str = "gemini", model_name: str = None, commit_url: str = None, think: Optional[str] = None):
    if model_type.lower() == "gemini":
        if not os.getenv("GOOGLE_API_KEY"):
            raise RuntimeError("GOOGLE_API_KEY not set for Gemini model")

        if model_name is None:
            model_name = "gemini-3-pro-preview"

        client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])

        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            system_instruction=system_prompt,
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
        return ollama_message(messages, str(uuid.uuid4()), commit_url, think)
    elif model_type.lower() == "openai":
        return openai_wrapper.openai_message(model_name, system_prompt, user_prompt)

    elif model_type.lower() == "ollama-vllm":
        return openai_wrapper.vllm_message(model_name, system_prompt, user_prompt, think)

    elif model_type.lower() == "infron":
        return openai_wrapper.infron_message(model_name, system_prompt, user_prompt, think)

    elif model_type.lower() == "claude":
        if model_name is None:
            model_name = "claude-opus-4-5-20251101"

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
            }
        )
        return message
    else:
        raise ValueError(f"Unsupported model_type: {model_type}. Use 'gemini', 'ollama', 'claude', 'openai', 'ollama-vllm' or 'infron'.")


def run(repo, fix, cve_text, out, ast_diff_output='ast_diff_output.json', ast_diff_test_output='ast_diff_test_output.json',
        cve_link=None, upload_to_sheet=False, sheet_column=None, model_type='gemini', model_name=None, sheet_name=None,
        missing_step=-1, commit_url=None, think=None):

    global _project_counter

    # Use optimized checkout - only fetch changed files
    print("Step 1: Checking out repository (optimized - only changed files)...")

    # Increment project counter
    _project_counter += 1

    # Use commit_url for optimized checkout
    before_dir, after_dir, tmp_dir = checkout_pair_optimized(
        commit_url=commit_url,
        dataset_dir='file_dataset',
        project_index=_project_counter
    )
    print(f"✓ Optimized checkout complete (Project #{_project_counter}):")
    print(f"  Before: {before_dir}")
    print(f"  After:  {after_dir}")

    # Set STATE for tool_ast_diff compatibility
    STATE['before'] = str(before_dir)
    STATE['after'] = str(after_dir)
    STATE['tmp'] = str(tmp_dir)
    STATE['repo_url'] = repo
    STATE['fix_commit'] = fix
    STATE['shas'] = (None, None)

    print("Step 2: Performing AST diff...")
    ast_diff_result = tool_ast_diff()
    print(f"AST diff metadata: {ast_diff_result}")

    # Read AST diff output file
    if not os.path.exists(ast_diff_output):
        print(f"WARNING: AST diff output file not found: {ast_diff_output}")
        print("Proceeding with empty AST diff...")
        ast_diff_data = []
    else:
        print(f"Reading AST diff from: {ast_diff_output}")
        with open(ast_diff_output, 'r', encoding='utf-8') as f:
            ast_diff_data = json.load(f)
        print(f"Loaded AST diff with {len(ast_diff_data) if isinstance(ast_diff_data, list) else 'unknown'} changes")

    # Read AST diff test output file
    if not os.path.exists(ast_diff_test_output):
        print(f"WARNING: AST diff test output file not found: {ast_diff_test_output}")
        print("Proceeding with empty AST diff for test...")
        ast_diff_test_data = []
    else:
        print(f"Reading AST diff test from: {ast_diff_test_output}")
        with open(ast_diff_test_output, 'r', encoding='utf-8') as f:
            ast_diff_test_data = json.load(f)
        print(f"Loaded AST diff test with {len(ast_diff_test_data) if isinstance(ast_diff_test_data, list) else 'unknown'} changes")

    # Validate AST diff content
    if isinstance(ast_diff_data, list) and len(ast_diff_data) == 0:
        print("WARNING: AST diff is empty. Will analyze based on CVE description only.")
        ast_diff_json = "[]"
        changes_summary = "No changes found in AST diff."
    else:
        ast_diff_json = json.dumps(ast_diff_data, indent=2)
        print(f"AST diff JSON length: {len(ast_diff_json)} characters")

        # Categorize AST diff changes by type
        changes_by_kind = {}
        if isinstance(ast_diff_data, list):
            for item in ast_diff_data:
                if isinstance(item, dict):
                    kind = item.get('kind', 'unknown')
                    if kind not in changes_by_kind:
                        changes_by_kind[kind] = []
                    changes_by_kind[kind].append(item)

        # Generate detailed summary
        summary_parts = []
        summary_parts.append("Changes by type:")

        for kind, items in sorted(changes_by_kind.items()):
            summary_parts.append(f"\n  {kind.upper()} changes ({len(items)}):")
            for item in items:
                symbol = item.get('symbol', 'unknown')
                change_type = item.get('change_type', 'unknown')
                summary_parts.append(f"    - {symbol} [{change_type}]")

        changes_summary = "\n".join(summary_parts)
        print("\n" + changes_summary)

    print(f"\nStep 3: Analyzing with Large Language Model (using {model_type})...")

    ast_diff_test_output_json = json.dumps(ast_diff_test_data, indent=2)

    prompt = (
        f"Here is the CVE description:\n---\n{cve_text}\n---\n\n"
        f"Here is the full AST diff for the fix:\n---\n{ast_diff_json}\n---\n\n"
        f"Here is the full AST diff for the test file:\n---\n{ast_diff_test_output_json}\n---\n\n"
    )
    system_prompt = ""
    if missing_step == '0':
        system_prompt = FULL_SYSTEM_PROMPT
    if missing_step == '1':
        system_prompt = SYSTEM_PROMPT_MISSING_1
    elif missing_step == '2':
        system_prompt = SYSTEM_PROMPT_MISSING_2
    elif missing_step == '3':
        system_prompt = SYSTEM_PROMPT_MISSING_3
    # Record start time for duration tracking

    start_time = time.time()

    # Use the unified LLM wrapper function
    response = generate_content_with_llm(
        system_prompt=system_prompt,
        user_prompt=prompt,
        model_type=model_type,
        model_name=model_name,
        commit_url=commit_url,
        think=think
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
    elif model_type.lower() == "openai" or model_type.lower() == "ollama-vllm":
        result_text = response.output_text
        input_tokens = response.usage.input_tokens
        output_tokens = response.usage.output_tokens
    elif model_type.lower() == "infron":
        result_text = openai_wrapper.infron_output_text(response)
        input_tokens = response.usage.input_tokens
        output_tokens = response.usage.output_tokens

    print("Analysis complete.")
    print(f"Token usage: input={input_tokens}, output={output_tokens}")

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
                success = save_result_to_sheet(sheet_name, out, cve_link, column_name, input_tokens, output_tokens, duration_seconds=duration_seconds)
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
    p = argparse.ArgumentParser(description="Analyze CVE and AST diff to find the root cause methods.")
    p.add_argument('--commit-url', required=True, help="GitHub commit URL (e.g., https://github.com/owner/repo/commit/hash)")
    p.add_argument('--cve-link', required=True, help="CVE link (e.g., https://www.cve.org/CVERecord?id=CVE-2025-7365)")
    p.add_argument('--out', default='agent_output.json', help="Output JSON file path.")
    p.add_argument('--ast-diff-output', default='ast_diff_output.json', help="AST diff output JSON file path.")
    p.add_argument('--ast-diff-test-output', default='ast_diff_test_output.json', help="AST diff test output JSON file path.")
    p.add_argument('--upload-to-sheet', action='store_true', help="Upload results to Google Sheets (requires credentials.json)")
    p.add_argument('--sheet-column', help="Custom column name for ablation experiments (e.g., 'ablation_step1')")
    p.add_argument('--model-type', default='gemini', choices=['gemini', 'ollama', 'openai', 'claude', 'ollama-vllm', 'infron'], help="LLM model type to use (default: gemini)")
    p.add_argument('--model-name', default=None, help="Specific model name (e.g., 'gemini-2.5-pro' for Gemini, 'gpt-oss:120b' for Ollama, 'gpt-5.1' for OpenAI, 'claude-opus-4-5-20251101' for Claude)")
    p.add_argument('--enable-tracing', action='store_true', help="Enable Phoenix AI tracing (default: disabled)")
    p.add_argument('--sheet-name', default='', help="google sheet name to use")
    p.add_argument('--missing-step', default='0', help="the step should be excluded in the system prompt")
    p.add_argument('--row-number', default=0, help="row number")
    p.add_argument('--think', required=False, help="think level")

    args = p.parse_args()

    initialize_phoenix_tracing(args.sheet_name)

    # Parse repo and fix from commit URL
    try:
        repo, fix = parse_github_commit_url(args.commit_url)
    except ValueError as e:
        p.error(str(e))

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
        print(f"WARNING: Failed to fetch CVE description: {e}")
        print(f"Continuing without CVE description...")
        cve_text = ""

    run(repo, fix, cve_text, args.out, args.ast_diff_output, args.ast_diff_test_output,
        cve_link, args.upload_to_sheet, args.sheet_column, args.model_type, args.model_name, args.sheet_name,
        args.missing_step, args.commit_url, args.think)
