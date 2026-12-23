#!/usr/bin/env python3
"""
Batch runner for Codex CLI model analysis.

Reads CVE links and GitHub commit URLs from dataset.csv,
runs agentic_codex_cli.py for each entry, and uploads results to Google Sheets.

Usage:
# Process all rows
PYTHONPATH=. python3 runners/batch_codex_cli_runner.py

# Process specific row range
PYTHONPATH=. python3 runners/batch_codex_cli_runner.py --start-row 2 --end-row 10

# Reprocess all rows (skip already processed check)
PYTHONPATH=. python3 runners/batch_codex_cli_runner.py --no-skip-processed

# Dry run (don't upload to sheet)
PYTHONPATH=. python3 runners/batch_codex_cli_runner.py --dry-run
"""

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional, Tuple

from config import CREDENTIALS_FILE, SCOPES, SPREADSHEET_ID
from wrappers.save_result_to_google_sheet import load_credentials, format_methods_for_sheet, get_or_create_column
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from tools.calculate_score import get_column_data

# Local clones of the projects, prepared by tools/clone_repos.py (override with CODEX_REPO_DIR)
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_DIR = os.getenv("CODEX_REPO_DIR", os.path.join(PROJECT_ROOT, "repo"))


def extract_repo_info(commit_url: str) -> Tuple[str, str, str]:
    """
    Extract repo information from commit URL.

    Args:
        commit_url: GitHub commit URL (e.g., https://github.com/owner/repo/commit/hash)

    Returns:
        Tuple of (repo_name, commit_hash, local_repo_path)
    """
    # Extract owner/repo and commit hash
    parts = commit_url.strip().split('/')
    owner = parts[3]
    repo = parts[4]
    commit_hash = parts[6]

    repo_name = f"{owner}/{repo}"
    local_repo_path = os.path.join(REPO_DIR, repo)

    return repo_name, commit_hash, local_repo_path


def check_row_processed(service, sheet_id: str, sheet_name: str, row_number: int, result_column: str = "result") -> bool:
    """
    Check if a row has already been processed (has a value in result column).

    Args:
        service: Google Sheets API service
        sheet_id: Google Sheet ID
        sheet_name: Google Sheet name
        row_number: Row number (1-indexed)
        result_column: Column name to check (default: "result")

    Returns:
        True if row has been processed, False otherwise
    """
    try:
        # Get or create the result column to find its letter
        column_letter = get_or_create_column(service, sheet_id, sheet_name, result_column)

        # Get the specific cell value
        range_name = f"{sheet_name}!{column_letter}{row_number}"
        result = service.spreadsheets().values().get(spreadsheetId=sheet_id, range=range_name).execute()
        values = result.get('values', [])

        # If the cell has a value, it's been processed
        return bool(values and values[0] and values[0][0].strip())

    except Exception as e:
        print(f"Warning: Could not check if row {row_number} is processed: {e}")
        return False


def upload_result_to_sheet(
    service,
    sheet_id: str,
    sheet_name: str,
    row_number: int,
    output_file: str,
    cve_link: str,
    repo_dir: str,
    result_column: str = "codex_cli_result"
) -> bool:
    """
    Upload analysis result to Google Sheet.

    Args:
        service: Google Sheets API service
        sheet_id: Google Sheet ID
        sheet_name: Google Sheet name
        row_number: Row number to update (1-indexed)
        output_file: Path to output JSON file
        cve_link: CVE link for this entry
        repo_dir: Local repository path
        result_column: Column name to write result (default: "codex_cli_result")

    Returns:
        True if successful, False otherwise
    """
    try:
        # Read output JSON
        with open(output_file, 'r', encoding='utf-8') as f:
            result_data = json.load(f)

        # Extract methods
        method_list = []
        vulnerable_methods = result_data.get('vulnerable_methods', [])
        for item in vulnerable_methods:
            method = item.get('method', '')
            if method:
                method_list.append(method)

        # Format for sheet (newline-separated)
        result_text = '\n'.join(method_list) if method_list else "No vulnerable methods found"

        # Get or create the result column
        column_letter = get_or_create_column(service, sheet_id, sheet_name, result_column)

        # Update the result cell (column letter + row number)
        range_name = f"{sheet_name}!{column_letter}{row_number}"

        body = {
            'values': [[result_text]]
        }

        service.spreadsheets().values().update(
            spreadsheetId=sheet_id,
            range=range_name,
            valueInputOption="RAW",
            body=body
        ).execute()

        print(f"  ✓ Uploaded result to {column_letter}{row_number}")

        # Extract metadata and upload token/duration statistics
        metadata = result_data.get('metadata', {})
        input_tokens = metadata.get('input_tokens', 0)
        cached_tokens = metadata.get('cached_tokens', 0)
        output_tokens = metadata.get('output_tokens', 0)
        billable_tokens = metadata.get('billable_tokens', 0)
        duration_seconds = metadata.get('duration_seconds', 0)

        # Upload additional statistics columns
        stats_columns = {
            'Input Tokens (CLI)': str(input_tokens),
            'Cached Tokens (CLI)': str(cached_tokens),
            'Output Tokens (CLI)': str(output_tokens),
            'Billable Tokens (CLI)': str(billable_tokens),
            'Duration (seconds, CLI)': f"{duration_seconds:.2f}",
            'repo_dir (CLI)': repo_dir
        }

        for stat_name, stat_value in stats_columns.items():
            try:
                stat_column_letter = get_or_create_column(service, sheet_id, sheet_name, stat_name)
                stat_range = f"{sheet_name}!{stat_column_letter}{row_number}"

                service.spreadsheets().values().update(
                    spreadsheetId=sheet_id,
                    range=stat_range,
                    valueInputOption="RAW",
                    body={'values': [[stat_value]]}
                ).execute()
            except Exception as e:
                print(f"  ⚠ Could not upload {stat_name}: {e}")

        return True

    except Exception as e:
        print(f"  ✗ Failed to upload result: {e}")
        import traceback
        traceback.print_exc()
        return False


def main():
    parser = argparse.ArgumentParser(
        description="Batch runner for Codex CLI model analysis",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument('--start-row', type=int, default=2,
                       help="Start row number (default: 2, skips header)")
    parser.add_argument('--end-row', type=int, default=None,
                       help="End row number (default: process all rows)")
    parser.add_argument('--no-skip-processed', action='store_true',
                       help="Don't skip rows that already have results")
    parser.add_argument('--dry-run', action='store_true',
                       help="Dry run (don't upload to sheet)")
    parser.add_argument('--sheet-name', default=" Codex CLI result",
                       help="Google Sheet name (default: ' Codex CLI result')")
    parser.add_argument('--sheet-id', default=None,
                       help="Google Sheet ID (default: use config.py)")
    parser.add_argument('--result-column', default="codex_cli_result",
                       help="Column name for results (default: 'codex_cli_result')")
    parser.add_argument('--model-name', default="gpt-5.1-codex-max",
                       help="Codex model name (default: gpt-5.1-codex-max)")
    parser.add_argument('--result-dir', default="codex_result",
                       help="Folder to keep per-row output JSON files (default: codex_result)")

    args = parser.parse_args()

    # Check if dataset.csv exists
    if not os.path.exists("dataset.csv"):
        print("ERROR: dataset.csv not found")
        sys.exit(1)

    # Load Google Sheets credentials (always load to read data, even in dry-run)
    service = None
    sheet_id = args.sheet_id if args.sheet_id else SPREADSHEET_ID

    try:
        credentials = load_credentials()
        service = build('sheets', 'v4', credentials=credentials)
        print(f"Connected to Google Sheet: {args.sheet_name} (ID: {sheet_id})")
    except Exception as e:
        print(f"ERROR: Could not connect to Google Sheets: {e}")
        if not args.dry_run:
            print("Use --dry-run to test without uploading")
        sys.exit(1)

    # Read data from Google Sheets
    print(f"Reading data from Google Sheet: {args.sheet_name}...")
    try:
        # Read cve_link and github_commit_links columns
        cve_links = get_column_data(service, sheet_id, args.sheet_name, "cve_link")
        commit_links = get_column_data(service, sheet_id, args.sheet_name, "github_commit_links")

        # Ensure both columns have same length
        total_rows = min(len(cve_links), len(commit_links))
        print(f"Found {total_rows} data rows")
    except Exception as e:
        print(f"ERROR: Failed to read data from Google Sheets: {e}")
        sys.exit(1)

    # Determine row range
    start_row = args.start_row
    end_row = args.end_row if args.end_row else total_rows + 1  # +1 because data is 0-indexed

    print(f"Processing rows {start_row} to {end_row - 1} (total: {end_row - start_row} rows)")
    print(f"Model: {args.model_name}")
    print(f"Using Codex CLI (local file system access)")
    print(f"Dry run: {args.dry_run}")
    print()

    # Track statistics
    success_count = 0
    skip_count = 0
    error_count = 0

    # Process each row
    # cve_links from Google Sheets already has header excluded
    # cve_links[0] = row 2 (first data row)
    # cve_links[1] = row 3 (second data row)
    # cve_links[182] = row 185 (last data row, if total_rows = 183)
    for i in range(start_row - 2, min(end_row - 1, len(cve_links))):
        row_number = i + 2  # Convert index back to actual row number

        cve_link = cve_links[i].strip() if i < len(cve_links) else ''
        commit_url = commit_links[i].strip() if i < len(commit_links) else ''

        if not cve_link or not commit_url:
            print(f"Row {row_number}: Skipping - missing CVE link or commit URL")
            skip_count += 1
            continue

        # Extract repo info
        try:
            repo_name, commit_hash, local_repo_path = extract_repo_info(commit_url)
        except Exception as e:
            print(f"Row {row_number}: ERROR - Could not parse commit URL: {e}")
            error_count += 1
            continue

        # Check if local repo exists
        if not os.path.exists(local_repo_path):
            print(f"Row {row_number}: Skipping {repo_name} - local repo not found at {local_repo_path}")
            skip_count += 1
            continue

        # Check if already processed
        if not args.no_skip_processed and service and not args.dry_run:
            if check_row_processed(service, sheet_id, args.sheet_name, row_number, args.result_column):
                print(f"Row {row_number}: Skipping {repo_name} - already processed")
                skip_count += 1
                continue

        # Prepare output file (named by row number)
        output_file = f"{row_number}.json"

        print(f"Row {row_number}: Processing {repo_name} (commit {commit_hash[:8]})...")

        # Run agentic_codex_cli.py
        cmd = [
            sys.executable, os.path.join(PROJECT_ROOT, "runners", "agentic_codex_cli.py"),
            "--commit-url", commit_url,
            "--cve-link", cve_link,
            "--out", output_file,
            "--model-name", args.model_name,
            "--sheet-name", args.sheet_name,
            "--enable-tracing",
        ]

        try:
            # Run the analysis
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=600,  # 10 minutes timeout
                # the script imports wrappers/ and tools/ from the project root
                env={**os.environ, 'PYTHONPATH': os.pathsep.join(p for p in (PROJECT_ROOT, os.environ.get('PYTHONPATH')) if p)},
            )

            if result.returncode == 0:
                print(f"  ✓ Analysis completed")

                # Upload to sheet
                if not args.dry_run and service:
                    if os.path.exists(output_file):
                        upload_result_to_sheet(
                            service, sheet_id, args.sheet_name, row_number,
                            output_file, cve_link, local_repo_path, args.result_column
                        )
                        success_count += 1
                    else:
                        print(f"  ✗ Output file not found: {output_file}")
                        error_count += 1
                else:
                    success_count += 1
                    if args.dry_run:
                        print(f"  [DRY RUN] Would upload to {args.result_column}{row_number}")

                # Save output file to the result folder instead of deleting
                if os.path.exists(output_file):
                    try:
                        import shutil
                        os.makedirs(args.result_dir, exist_ok=True)
                        dest_file = f"{args.result_dir}/{os.path.basename(output_file)}"
                        shutil.move(output_file, dest_file)
                        print(f"  ✓ Saved result to {dest_file}")
                    except Exception as e:
                        print(f"  ⚠ Could not save output file: {e}")

            else:
                print(f"  ✗ Analysis failed (exit code {result.returncode})")
                if result.stderr:
                    print(f"  Error: {result.stderr[:200]}")
                error_count += 1

        except subprocess.TimeoutExpired:
            print(f"  ✗ Timeout after 10 minutes")
            error_count += 1
        except Exception as e:
            print(f"  ✗ Error: {e}")
            error_count += 1

        print()

        # Rate limiting: wait between requests
        time.sleep(2)

    # Print summary
    print("="*60)
    print("Batch Processing Summary:")
    print(f"  Successfully processed: {success_count}")
    print(f"  Skipped: {skip_count}")
    print(f"  Failed: {error_count}")
    print(f"  Total: {end_row - start_row}")
    print("="*60)

    if error_count > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
