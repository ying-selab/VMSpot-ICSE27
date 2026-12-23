#!/usr/bin/env python3
"""
Automatic batch runner that reads CVE links and GitHub commit URLs from Google Sheets
and automatically runs agentic_sheet.py for each entry.

Basic usage (default uses Ollama)
PYTHONPATH=. python3 runners/auto_batch_runner.py

Use Gemini model
PYTHONPATH=. python3 runners/auto_batch_runner.py --model-type gemini

Use a specific Ollama model
PYTHONPATH=. python3 runners/auto_batch_runner.py --model-type ollama --model-name gpt-oss:120b

Enable Phoenix AI tracing
PYTHONPATH=. python3 runners/auto_batch_runner.py --enable-tracing

Don't skip processed rows (reprocess all rows)
PYTHONPATH=. python3 runners/auto_batch_runner.py --no-skip-processed

Process only a specific range of rows
PYTHONPATH=. python3 runners/auto_batch_runner.py --start-row 2 --end-row 10

Combined usage
PYTHONPATH=. python3 runners/auto_batch_runner.py --start-row 5 --end-row 20 --no-skip-processed --model-type ollama --model-name gpt-oss:120b --sheet-column "ablation_step1" --enable-tracing
PYTHONPATH=. python3 runners/auto_batch_runner.py --start-row 1 --end-row 187 --model-type claude --model-name claude-opus-4-5-20251101 --sheet-column "baseline" --enable-tracing
"""
import csv
import os
import subprocess
import sys
from os.path import exists
from typing import List, Dict, Tuple, Optional
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from config import CREDENTIALS_FILE, SCOPES, SPREADSHEET_ID, CVE_LINK_COLUMN, COMMIT_URL_COLUMN, DATASET_CSV

# Project root (the parent of runners/)
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_credentials():
    """Load Google Sheets API credentials"""
    if not os.path.exists(CREDENTIALS_FILE):
        raise FileNotFoundError(f"Credentials file '{CREDENTIALS_FILE}' not found")

    credentials = service_account.Credentials.from_service_account_file(
        CREDENTIALS_FILE, scopes=SCOPES
    )
    return credentials


def index_to_column_letter(index: int) -> str:
    """Convert 0-based column index to Excel-style column letter"""
    result = ""
    while index >= 0:
        result = chr(65 + (index % 26)) + result
        index = index // 26 - 1
    return result


def read_sheet_data(service, spreadsheet_id: str, sheet_name: str) -> List[Dict[str, str]]:
    """
    Read all data from the sheet and extract CVE links and GitHub commit URLs

    Returns:
        List of dictionaries with keys: 'row_number', 'cve_link', 'commit_url'
    """
    try:
        # Get all data from the sheet
        result = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range=f'{sheet_name}!A:Z'  # Read first 26 columns
        ).execute()

        values = result.get('values', [])

        if not values:
            print("No data found in sheet")
            return []

        # First row is headers
        headers = values[0]

        # Find column indices
        cve_link_index = None
        commit_url_index = None

        for i, header in enumerate(headers):
            if header.lower() == CVE_LINK_COLUMN.lower():
                cve_link_index = i
            elif header.lower() == COMMIT_URL_COLUMN.lower():
                commit_url_index = i

        if cve_link_index is None:
            raise ValueError(f"Column '{CVE_LINK_COLUMN}' not found in sheet")
        if commit_url_index is None:
            raise ValueError(f"Column '{COMMIT_URL_COLUMN}' not found in sheet")

        print(f"Found '{CVE_LINK_COLUMN}' at column {index_to_column_letter(cve_link_index)}")
        print(f"Found '{COMMIT_URL_COLUMN}' at column {index_to_column_letter(commit_url_index)}")

        # Extract data from each row (skip header)
        data_rows = []
        for row_idx, row in enumerate(values[1:], start=2):  # Start from row 2 (row 1 is header)
            # Check if row has data in both required columns
            cve_link = row[cve_link_index].strip() if len(row) > cve_link_index and row[cve_link_index] else None
            commit_url = row[commit_url_index].strip() if len(row) > commit_url_index and row[commit_url_index] else None
            snyk_id = row[0]
            if cve_link and commit_url:
                data_rows.append({
                    'row_number': row_idx,
                    'cve_link': cve_link,
                    'commit_url': commit_url,
                    'snyk_id': snyk_id,
                })

        return data_rows

    except HttpError as error:
        print(f"An error occurred: {error}")
        raise

def read_csv_data():
    with open(DATASET_CSV) as f:
        data_rows = []
        csv_reader = csv.DictReader(f)
        for idx, row in enumerate(csv_reader):
            data_rows.append({
                'row_number': idx + 2,
                'cve_link': row['cve_link'],
                'commit_url': row['github_commit_links'],
                'snyk_id': row['snyk_id'],
            })
        return data_rows

def check_if_already_processed(service, spreadsheet_id: str, sheet_name: str, row_number: int, column_name: str = 'Vulnerable APIs (Tool Result)') -> bool:
    """
    Check if a row has already been processed by looking at the specified column

    Args:
        service: Google Sheets API service instance
        spreadsheet_id: The ID of the spreadsheet
        sheet_name: The name of the sheet
        row_number: Row number to check
        column_name: Name of the column to check (for ablation experiments)

    Returns:
        True if already processed (has data), False otherwise
    """
    try:
        # Get headers to find the tool result column
        result = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range=f'{sheet_name}!1:1'
        ).execute()

        headers = result.get('values', [[]])[0] if result.get('values') else []

        # Find the tool result column
        tool_result_index = None
        for i, header in enumerate(headers):
            if header.lower() == column_name.lower():
                tool_result_index = i
                break

        if tool_result_index is None:
            # Column doesn't exist yet, so nothing is processed
            return False

        # Get the column letter
        column_letter = index_to_column_letter(tool_result_index)

        # Read the specific cell
        result = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range=f'{sheet_name}!{column_letter}{row_number}'
        ).execute()

        values = result.get('values', [])

        # If the cell has any content, consider it processed
        if values and len(values) > 0 and len(values[0]) > 0:
            cell_content = values[0][0].strip()
            if cell_content:
                return True

        return False

    except HttpError as error:
        print(f"Error checking if row is processed: {error}")
        return False


def run_analysis(pyname: str, sheet_name: str, cve_link: str, commit_url: str, row_number: int, sheet_column: Optional[str] = None,
                 model_type: str = 'ollama', model_name: Optional[str] = None, enable_tracing: bool = False, missing_step: Optional[str] = None,
                 think: Optional[str] = None) -> Tuple[bool, str]:
    """
    Run agentic_sheet.py for a single CVE/commit pair

    Args:
        cve_link: CVE link URL
        commit_url: GitHub commit URL
        row_number: Row number in the sheet
        sheet_column: Optional custom column name for ablation experiments
        model_type: LLM model type to use ('gemini', 'ollama', 'openai', or 'claude')
        model_name: Specific model name (e.g., 'gemini-2.5-pro' for Gemini, 'gpt-oss:120b' for Ollama, 'gpt-5.1' for OpenAI, 'claude-opus-4-5-20251101' for Claude)
        enable_tracing: Enable Phoenix AI tracing for observability

    Returns:
        Tuple of (success: bool, error_message: str)
    """
    project_output_dir = os.path.join(os.getenv('OUTPUTS_ROOT', 'outputs'), sheet_name)
    if not exists(project_output_dir):
        os.makedirs(project_output_dir)

    cmd = [
        sys.executable, os.path.join(PROJECT_ROOT, 'runners', f'{pyname}.py'),
        '--commit-url', commit_url,
        '--cve-link', cve_link,
        '--out', f'{project_output_dir}/{row_number}.json',
        '--model-type', model_type,
        '--sheet-name', sheet_name,
        '--upload-to-sheet'
    ]

    # Add model name if specified
    if model_name:
        cmd.extend(['--model-name', model_name])

    # Add custom column name if provided
    if sheet_column:
        cmd.extend(['--sheet-column', sheet_column])

    # Add tracing flag if enabled
    if enable_tracing:
        cmd.append('--enable-tracing')

    if missing_step:
        cmd.extend(['--missing-step', missing_step])

    if row_number:
        cmd.extend(['--row-number', str(row_number)])

    if think:
        cmd.extend(['--think', think])

    print(f"\n{'='*80}")
    print(f"Processing row {row_number}:")
    print(f"  CVE Link: {cve_link}")
    print(f"  Commit URL: {commit_url}")
    print(f"  Model: {model_type}" + (f" ({model_name})" if model_name else ""))
    print(f"{'='*80}")
    print(f"Running command: {' '.join(cmd)}\n")

    try:
        # Ensure environment variables are passed to subprocess
        env = os.environ.copy()
        # The runner scripts live in runners/ and import config, wrappers and tools from the project root
        env['PYTHONPATH'] = os.pathsep.join(p for p in (PROJECT_ROOT, env.get('PYTHONPATH')) if p)

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=600,  # 10 minute timeout
            env=env
        )

        # Print stdout
        if result.stdout:
            print(result.stdout)

        # Print stderr if there are errors
        if result.stderr:
            print("STDERR:", file=sys.stderr)
            print(result.stderr, file=sys.stderr)

        if result.returncode == 0:
            print(f"✓ Successfully processed row {row_number}")
            return True, ""
        else:
            error_msg = f"Command failed with return code {result.returncode}"
            print(f"✗ Failed to process row {row_number}: {error_msg}")
            return False, error_msg

    except subprocess.TimeoutExpired:
        error_msg = "Command timed out after 10 minutes"
        print(f"✗ Failed to process row {row_number}: {error_msg}")
        return False, error_msg
    except Exception as e:
        error_msg = str(e)
        print(f"✗ Failed to process row {row_number}: {error_msg}")
        return False, error_msg


def main(skip_processed: bool = True, start_row: Optional[int] = None, end_row: Optional[int] = None,
         sheet_column: Optional[str] = None, model_type: str = 'ollama', model_name: Optional[str] = None,
         enable_tracing: bool = False, sheet_name: Optional[str] = None, pyname: Optional[str] = None,
         missing_step: Optional[str] = None, think: Optional[str] = None):
    try:
        print("Loading Google Sheets credentials...")
        credentials = load_credentials()
        service = build('sheets', 'v4', credentials=credentials)

        print(f"Reading data from Google Sheet: {SPREADSHEET_ID}")
        print(f"Sheet name: {sheet_name}\n")

        # data_rows = read_sheet_data(service, SPREADSHEET_ID, sheet_name)
        data_rows = read_csv_data()

        if not data_rows:
            print("No data rows found with both CVE link and commit URL")
            return

        print(f"\nFound {len(data_rows)} rows with data\n")

        # Filter by start/end row if specified
        if start_row is not None:
            data_rows = [row for row in data_rows if row['row_number'] >= start_row]
            print(f"Filtered to rows >= {start_row}")
        if end_row is not None:
            data_rows = [row for row in data_rows if row['row_number'] <= end_row]
            print(f"Filtered to rows <= {end_row}")

        print(f"Processing {len(data_rows)} rows\n")

        # Display configuration
        column_name = sheet_column if sheet_column else 'Vulnerable methods (Tool Result)'
        print(f"Target column: {column_name}")
        print(f"Model type: {model_type}")
        if model_name:
            print(f"Model name: {model_name}")
        if sheet_column:
            print(f"Running ablation experiment with custom column: {sheet_column}")
        if enable_tracing:
            print(f"Phoenix AI tracing: ENABLED")
            print(f"  View traces at: http://localhost:6006")
        else:
            print(f"Phoenix AI tracing: disabled")
        print()

        # Process each row
        successful = 0
        failed = 0
        skipped = 0

        for i, row_data in enumerate(data_rows, 1):
            row_number = row_data['row_number']
            cve_link = row_data['cve_link']
            commit_url = row_data['commit_url']
            # Check if already processed
            # if skip_processed and check_if_already_processed(service, SPREADSHEET_ID, sheet_name, row_number, column_name):
            #     print(f"\n[{i}/{len(data_rows)}] Skipping row {row_number} (already processed)")
            #     skipped += 1
            #     continue

            print(f"\n[{i}/{len(data_rows)}] Processing row {row_number}...")

            success, error = run_analysis(pyname, sheet_name, cve_link, commit_url, row_number, sheet_column, model_type, model_name, enable_tracing, missing_step, think)

            if success:
                successful += 1
            else:
                failed += 1
                print(f"Error: {error}")

        # Print summary
        print("\n" + "="*80)
        print("BATCH PROCESSING SUMMARY")
        print("="*80)
        print(f"Total rows processed: {len(data_rows)}")
        print(f"Successful: {successful}")
        print(f"Failed: {failed}")
        print(f"Skipped: {skipped}")
        print("="*80)

        if failed > 0:
            print("\nSome rows failed to process. Check the output above for details.")
            sys.exit(1)
        else:
            print("\n✓ All rows processed successfully!")

    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(
        description="Automatically process CVE analyses from Google Sheet"
    )
    parser.add_argument(
        '--no-skip-processed',
        action='store_true',
        help="Process all rows, even if they already have results"
    )
    parser.add_argument(
        '--start-row',
        type=int,
        help="Start processing from this row number (inclusive)"
    )
    parser.add_argument(
        '--end-row',
        type=int,
        help="End processing at this row number (inclusive)"
    )
    parser.add_argument(
        '--sheet-column',
        help="Custom column name for ablation experiments (e.g., 'ablation_step1')"
    )
    parser.add_argument(
        '--model-type',
        default='ollama',
        choices=['gemini', 'ollama', 'openai', 'claude', 'ollama-vllm', 'infron'],
        help="LLM model type to use (default: ollama)"
    )
    parser.add_argument(
        '--model-name',
        help="Specific model name (e.g., 'gemini-2.5-pro' for Gemini, 'gpt-oss:120b' for Ollama, 'gpt-5.1' for OpenAI, 'claude-opus-4-5-20251101' for Claude). If not specified, uses default for the model type."
    )
    parser.add_argument(
        '--enable-tracing',
        action='store_true',
        help="Enable Phoenix AI tracing for LLM observability (view at http://localhost:6006)"
    )
    parser.add_argument(
        '--sheet-name',
        default='ollama',
        help="google sheet name"
    )
    parser.add_argument(
        "--py-name",
        default='',
        help="python module name"
    )
    parser.add_argument(
        "--missing-step",
        default='',
        help="ablation only to pick the system prompt"
    )
    parser.add_argument(
        "--think",
        default='',
        help="thinking level"
    )
    args = parser.parse_args()

    skip_processed = not args.no_skip_processed

    main(
        skip_processed=skip_processed,
        start_row=args.start_row,
        end_row=args.end_row,
        sheet_column=args.sheet_column,
        model_type=args.model_type,
        model_name=args.model_name,
        enable_tracing=args.enable_tracing,
        sheet_name=args.sheet_name,
        pyname=args.py_name,
        missing_step=args.missing_step,
        think=args.think,
    )
