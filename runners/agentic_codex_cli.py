import argparse
import json
import os
import pathlib
import subprocess
import time
import uuid
from typing import Optional

from opentelemetry import trace
from wrappers.utils import parse_github_commit_url, validate_cve_link, fetch_cve_description, initialize_phoenix_tracing

# Local clones of the projects, prepared by tools/clone_repos.py (override with CODEX_REPO_DIR)
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_DIR = os.getenv("CODEX_REPO_DIR", os.path.join(PROJECT_ROOT, "repo"))


FULL_SYSTEM_PROMPT = """You are a Java vulnerable method analysis expert. Your task is to analyze the provided CVE description and corresponding code changes to identify the vulnerable methods.

Input:
1.CVE Description:
{cve_description}

2.Project repo: {repo_dir}, before and after fix commit: {fix_commit}

Output Format: {{ "vulnerable_methods":
    [ {{ "rank": 1, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}}, {{ "rank": 2, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}}, {{ "rank": 3, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}}...]}}
    If no vulnerable method can be found, output: {{ "vulnerable_methods": [] }}
"""


def generate_content_with_codex_cli(
    cve_description: str,
    local_repo_path: str,
    fix_commit: str,
    model_name: str = "gpt-5.1-codex-max",
    use_local_only: bool = True
):
    """Generate analysis using OpenAI Codex CLI"""

    # Get tracer
    tracer = trace.get_tracer(__name__)

    # Construct the prompt
    prompt = FULL_SYSTEM_PROMPT.format(
        cve_description=cve_description,
        repo_dir=local_repo_path,
        fix_commit=fix_commit
    )

    print(f"Using model: {model_name}")
    print(f"Local repository: {local_repo_path}")
    print(f"Fix commit: {fix_commit}")

    # Build codex CLI command
    cmd = [
        "codex",
        "exec",
        "--sandbox", "read-only" if use_local_only else "workspace-write",
        "--cd", local_repo_path,
        "--model", model_name,
        "--json",
        "-"
    ]

    print(f"\nRunning Codex CLI...")

    # Record start time
    start_time = time.time()

    # Initialize variables
    input_tokens = 0
    output_tokens = 0
    cached_tokens = 0
    result_text = ""

    try:
        # Run codex CLI with prompt via stdin
        result = subprocess.run(
            cmd,
            input=prompt,
            capture_output=True,
            text=True,
            timeout=600
        )

        # Calculate duration
        duration_seconds = time.time() - start_time

        if result.returncode != 0:
            print(f"ERROR: Codex CLI failed with return code {result.returncode}")
            print(f"STDERR: {result.stderr}")
            raise RuntimeError(f"Codex CLI execution failed: {result.stderr}")

        # Parse JSONL output
        for line in result.stdout.strip().split('\n'):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
                event_type = event.get("type", "")

                # Extract token usage
                if event_type == "turn.completed":
                    usage = event.get("usage", {})
                    input_tokens = usage.get("input_tokens", 0)
                    cached_tokens = usage.get("cached_input_tokens", 0)
                    output_tokens = usage.get("output_tokens", 0)
                    print(f"✓ Extracted detailed token usage:")
                    print(f"  Input tokens: {input_tokens:,}")
                    print(f"  Cached tokens: {cached_tokens:,}")
                    print(f"  Output tokens: {output_tokens:,}")
                    print(f"  Total tokens: {input_tokens + cached_tokens + output_tokens:,}")

                # Extract result text
                elif event_type == "item.completed":
                    item = event.get("item", {})
                    if item.get("type") == "agent_message":
                        text = item.get("text", "")
                        if text:
                            result_text = text
            except json.JSONDecodeError:
                continue

        # Fallback: extract from stderr
        if not result_text and result.stderr.strip():
            result_text = result.stderr.strip()

        # Record to Phoenix with detailed input/output
        try:
            # Prepare input messages for Phoenix
            system_prompt = """You are a Java vulnerable method analysis expert. Your task is to analyze the provided CVE description and corresponding code changes (in git diff format) to identify the vulnerable methods.

Input:
1.CVE Description: A textual description of the vulnerability. May contain explicit references to specific classes, methods.
2.Git Diff: Changes between the vulnerable version and the fixed version.

Analysis Steps:
1.Read the CVE description to understand the vulnerability and its type
2.Analyze the vulnerable function based on the provided vulnerability description
3.Examine the git diff to identify removed/modified methods that are directly vulnerable

Output Format: { "vulnerable_methods":
    [ { "rank": 1, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}, { "rank": 2, "method": "full.package.path.ClassName.methodName(ParameterType parameterName)"}]}
    If no vulnerable method can be found, output: { "vulnerable_methods": [] }
"""

            # Construct user message with CVE description
            user_message = f"""Here is the CVE description:
---
{cve_description}
---

Here is the Vulnerability Description:
---
Improper validation of untrusted input before use in file-based operations, which can cause directory traversal and unrestricted file upload
---

Here is the Vulnerable Method Indicator:
---
Functions that take user input without proper validation, fix normally conducts input/file-type validation, path canonicalization, filename sanitization, allowlist filtering, and file-size limits
---

Here is the git diff for the fix:
---
Commit: {fix_commit}
Repository: {local_repo_path}

Note: Codex CLI has direct access to the repository and will analyze the git diff independently.
---

Please analyze the above information and identify the vulnerable methods following the specified format."""

            input_messages = [
                {
                    "role": "system",
                    "content": system_prompt
                },
                {
                    "role": "user",
                    "content": user_message
                }
            ]

            # Prepare output data for Phoenix
            output_data = {
                "id": f"codex_{uuid.uuid4().hex[:24]}",
                "created_at": time.time(),
                "model": model_name,
                "object": "response",
                "output": [
                    {
                        "id": f"msg_{uuid.uuid4().hex[:24]}",
                        "content": [{"text": result_text[:2000], "type": "output_text"}],
                        "role": "assistant",
                        "status": "completed",
                        "type": "message"
                    }
                ],
                "usage": {
                    "input_tokens": input_tokens,
                    "input_tokens_details": {
                        "cached_tokens": cached_tokens
                    },
                    "output_tokens": output_tokens,
                    "total_tokens": input_tokens + cached_tokens + output_tokens
                },
                "status": "completed",
                "reasoning": {
                    "effort": "high"  # Codex CLI typically uses high reasoning effort
                }
            }

            # Create span and record to Phoenix
            print("  Creating span...")
            span = tracer.start_span("codex_cli.call")

            try:
                print("  Setting attributes...")
                # Record basic attributes
                span.set_attribute("model", model_name)
                span.set_attribute("local_repo_path", local_repo_path)
                span.set_attribute("fix_commit", fix_commit)
                span.set_attribute("use_local_only", use_local_only)
                span.set_attribute("span_type", "codex_cli_call")
                span.set_attribute("duration_seconds", duration_seconds)

                # Record usage as separate attributes for easy querying
                span.set_attribute("usage.input_tokens", input_tokens)
                span.set_attribute("usage.cached_tokens", cached_tokens)
                span.set_attribute("usage.output_tokens", output_tokens)
                span.set_attribute("usage.total_tokens", input_tokens + cached_tokens + output_tokens)
                span.set_attribute("usage.billable_tokens", input_tokens + output_tokens - cached_tokens)

                # Record input/output for Phoenix UI display
                # Use simple attribute names to avoid nesting in "llm" object
                span.set_attribute("LLM.input", json.dumps({
                    "input": input_messages,
                    "model": model_name,
                    "reasoning": {"effort": "high"}
                }, ensure_ascii=False))

                span.set_attribute("LLM.output", json.dumps({
                    "id": f"codex_{uuid.uuid4().hex[:24]}",
                    "object": "response",
                    "model": model_name,
                    "created_at": time.time(),
                    "output": [
                        {
                            "id": f"msg_{uuid.uuid4().hex[:24]}",
                            "role": "assistant",
                            "type": "message",
                            "status": "completed",
                            "content": [
                                {
                                    "type": "output_text",
                                    "text": result_text[:10000]
                                }
                            ]
                        }
                    ],
                    "usage": {
                        "input_tokens": input_tokens,
                        "input_tokens_details": {"cached_tokens": cached_tokens},
                        "output_tokens": output_tokens,
                        "total_tokens": input_tokens + cached_tokens + output_tokens
                    },
                    "reasoning": {"effort": "high"},
                    "status": "completed"
                }, ensure_ascii=False))

                print("  Ending span...")
                span.end()
                print("✓ Phoenix tracing completed successfully")

            except Exception as span_error:
                print(f"⚠ Error in span operations: {span_error}")
                try:
                    span.end()
                except:
                    pass

        except Exception as e:
            print(f"⚠ Warning: Could not record to Phoenix: {e}")
            import traceback
            traceback.print_exc()

        return result_text, input_tokens, output_tokens, cached_tokens, duration_seconds

    except subprocess.TimeoutExpired:
        raise RuntimeError("Codex CLI execution timeout after 10 minutes")
    except Exception as e:
        raise RuntimeError(f"Error running Codex CLI: {e}")


def run(
    repo,
    fix,
    cve_link,
    commit_url,
    out='codex_cli_output.json',
    upload_to_sheet=False,
    sheet_column=None,
    model_name='gpt-5.1-codex-max',
    sheet_name='',
    think=None,
    reasoning_effort='high',
    use_local_only=True
):
    """
    Main analysis function using OpenAI Codex CLI.
    """
    # Extract repo name and local path from commit_url
    parts = commit_url.strip().split('/')
    if len(parts) < 5:
        print(f"ERROR: Invalid commit URL format: {commit_url}")
        return None

    owner = parts[3]
    repo_name = parts[4]
    local_repo_path = os.path.join(REPO_DIR, repo_name)

    # Convert output path to absolute path
    out = os.path.abspath(out)

    # Verify local repository exists
    if not os.path.exists(local_repo_path):
        print(f"ERROR: Local repository not found at {local_repo_path}")
        return None

    print(f"Step 1: Preparing analysis")
    print(f"  CVE Link: {cve_link}")
    print(f"  Local repo: {local_repo_path}")
    print(f"  Fix commit: {fix}")

    # Fetch CVE description
    print(f"\nStep 2: Fetching CVE description...")
    try:
        cve_text = fetch_cve_description(cve_link)
        print(f"  ✓ CVE description fetched successfully ({len(cve_text)} characters)")
    except Exception as e:
        print(f"  ⚠ WARNING: Failed to fetch CVE description: {e}")
        cve_text = ""

    print(f"\nStep 3: Analyzing with OpenAI Codex CLI...")
    try:
        result_text, input_tokens, output_tokens, cached_tokens, duration_seconds = generate_content_with_codex_cli(
            cve_description=cve_text,
            local_repo_path=local_repo_path,
            fix_commit=fix,
            model_name=model_name,
            use_local_only=use_local_only
        )
    except Exception as e:
        print(f"ERROR: Failed to run Codex CLI: {e}")
        import traceback
        traceback.print_exc()
        return None

    print("Analysis complete.")
    print(f"Duration: {duration_seconds:.2f} seconds")

    # Clean output - extract JSON
    cleaned_text = result_text
    json_start = result_text.find('{')
    if json_start != -1:
        brace_count = 0
        json_end = -1
        for i in range(json_start, len(result_text)):
            if result_text[i] == '{':
                brace_count += 1
            elif result_text[i] == '}':
                brace_count -= 1
                if brace_count == 0:
                    json_end = i + 1
                    break
        if json_end != -1:
            cleaned_text = result_text[json_start:json_end].strip()

    # Validate output format
    result_json = None
    try:
        result_json = json.loads(cleaned_text)
        print(f"Successfully parsed JSON with keys: {list(result_json.keys())}")
    except json.JSONDecodeError as e:
        print(f"ERROR: Output is not valid JSON - {e}")
        result_json = {"vulnerable_methods": []}

    # Prepare output with metadata
    output_data = {
        "vulnerable_methods": result_json.get("vulnerable_methods", []),
        "metadata": {
            "input_tokens": input_tokens,
            "cached_tokens": cached_tokens,
            "output_tokens": output_tokens,
            "billable_tokens": input_tokens + output_tokens - cached_tokens,
            "total_tokens": input_tokens + cached_tokens + output_tokens,
            "duration_seconds": duration_seconds,
            "model": model_name,
            "method": "codex_cli",
            "raw_output": cleaned_text
        }
    }

    pathlib.Path(out).write_text(json.dumps(output_data, indent=2), encoding="utf-8")
    print(f"\nOutput successfully written to {out}")

    # Upload result to Google Sheets
    if upload_to_sheet:
        if not cve_link:
            print("\nWARNING: Cannot upload to Google Sheets - CVE link not provided")
        else:
            print("\n" + "="*80)
            print("Uploading results to Google Sheets...")
            try:
                from wrappers.save_result_to_google_sheet import save_result_to_sheet

                success = save_result_to_sheet(
                    sheet_name,
                    out,
                    cve_link,
                    column_name=sheet_column if sheet_column else 'Vulnerable Methods (Codex CLI)',
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    duration_seconds=duration_seconds
                )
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
    p = argparse.ArgumentParser(description="Analyze CVE and local repository code to find vulnerable methods using OpenAI Codex CLI.")
    p.add_argument('--commit-url', required=True, help="GitHub commit URL")
    p.add_argument('--cve-link', required=True, help="CVE link")
    p.add_argument('--out', default='codex_cli_output.json', help="Output JSON file path.")
    p.add_argument('--upload-to-sheet', action='store_true', help="Upload results to Google Sheets")
    p.add_argument('--sheet-column', help="Custom column name for experiments")
    p.add_argument('--model-name', default='gpt-5.1-codex-max', help="Codex model name")
    p.add_argument('--sheet-name', default='', help="Google sheet name to use")
    p.add_argument('--enable-tracing', action='store_true', help="Enable Phoenix AI tracing")
    p.add_argument('--phoenix-project', default='', help="Phoenix project name for tracing")
    p.add_argument('--think', required=False, help="Think level (not used by Codex CLI)")
    p.add_argument('--reasoning-effort', default='high', choices=['low', 'medium', 'high'])
    p.add_argument('--enable-web-search', action='store_true', help="Enable web search")

    args = p.parse_args()

    use_local_only = not args.enable_web_search

    # Initialize Phoenix tracing
    if args.phoenix_project:
        phoenix_project = args.phoenix_project
    else:
        phoenix_project = f"Codex-CLI-{args.model_name.replace('.', '-').replace(' ', '-')}"

    initialize_phoenix_tracing(phoenix_project)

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

    run(repo, fix, cve_link, args.commit_url, args.out,
        args.upload_to_sheet, args.sheet_column, args.model_name, args.sheet_name,
        args.think, args.reasoning_effort, use_local_only)

