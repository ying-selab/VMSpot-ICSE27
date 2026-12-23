#!/usr/bin/env python3
"""
Script to upload vulnerable method information from agent_output.json to Google Sheets.
Extracts method information in the format: ClassName.MethodName(Parameters)
Multiple methods are separated by newlines.
"""
import csv
import json
import os
from typing import List, Dict, Any
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from config import CREDENTIALS_FILE, SCOPES, SPREADSHEET_ID, DATASET_CSV


def is_rate_limit_error(exception):
    """Check if the exception is a rate limit error (HTTP 429)"""
    if isinstance(exception, HttpError):
        return exception.resp.status == 429
    return False


def load_credentials():
    """Load Google Sheets API credentials from credentials.json"""
    if not os.path.exists(CREDENTIALS_FILE):
        raise FileNotFoundError(f"Credentials file '{CREDENTIALS_FILE}' not found")

    credentials = service_account.Credentials.from_service_account_file(
        CREDENTIALS_FILE, scopes=SCOPES
    )
    return credentials


def load_agent_output(file_path: str = 'agent_output.json') -> Dict[str, Any]:
    """Load the agent output JSON file"""
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"Agent output file '{file_path}' not found")

    with open(file_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    return data


def extract_methods(agent_output: Dict[str, Any]) -> List[str]:
    """
    Extract method information from agent_output.json
    Returns a list of method strings in format: ClassName.MethodName(Parameters)
    """
    vulnerable_methods = agent_output.get('vulnerable_methods', [])
    method_list = []

    for item in vulnerable_methods:
        method = item.get('method', '')
        if method:
            method_list.append(method)

    return method_list


def format_methods_for_sheet(method_list: List[str]) -> str:
    """
    Format method list for Google Sheets cell
    Multiple methods are separated by newlines
    """
    return '\n'.join(method_list)


def index_to_column_letter(index: int) -> str:
    """
    Convert a 0-based column index to Excel-style column letter
    0 -> A, 1 -> B, ..., 25 -> Z, 26 -> AA, 27 -> AB, etc.
    """
    result = ""
    while index >= 0:
        result = chr(65 + (index % 26)) + result
        index = index // 26 - 1
    return result


@retry(
    retry=retry_if_exception_type(HttpError),
    wait=wait_exponential(multiplier=1, min=4, max=60),
    stop=stop_after_attempt(10),
    before_sleep=lambda retry_state: print(f"Rate limit hit (attempt {retry_state.attempt_number}), retrying in {retry_state.next_action.sleep:.1f} seconds...")
)
def expand_sheet_columns(service, spreadsheet_id: str, sheet_id: int, new_column_count: int):
    """
    Expand the number of columns in a sheet
    """
    try:
        request_body = {
            'requests': [{
                'appendDimension': {
                    'sheetId': sheet_id,
                    'dimension': 'COLUMNS',
                    'length': new_column_count
                }
            }]
        }

        service.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body=request_body
        ).execute()

        print(f"Expanded sheet to add {new_column_count} columns")
    except HttpError as error:
        print(f"Error expanding columns: {error}")
        raise


@retry(
    retry=retry_if_exception_type(HttpError),
    wait=wait_exponential(multiplier=1, min=4, max=60),
    stop=stop_after_attempt(10),
    before_sleep=lambda retry_state: print(f"Rate limit hit (attempt {retry_state.attempt_number}), retrying in {retry_state.next_action.sleep:.1f} seconds...")
)
def get_or_create_column(service, spreadsheet_id: str, sheet_name: str, column_name: str) -> str:
    """
    Check if column exists, if not create it
    Returns the column letter (e.g., 'A', 'B', 'C', 'AA', 'AB')
    """
    try:
        # Get the spreadsheet metadata
        spreadsheet = service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()

        # Find the sheet
        sheet = None
        for s in spreadsheet.get('sheets', []):
            if s['properties']['title'] == sheet_name:
                sheet = s
                break

        if not sheet:
            print(f"Sheet '{sheet_name}' not found, using first sheet")
            sheet = spreadsheet.get('sheets', [])[0]
            sheet_name = sheet['properties']['title']

        sheet_id = sheet['properties']['sheetId']
        current_column_count = sheet['properties']['gridProperties']['columnCount']

        # Read the first row to check existing headers
        result = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range=f'{sheet_name}!1:1'
        ).execute()

        values = result.get('values', [[]])
        headers = values[0] if values else []

        # Check if column already exists
        if column_name in headers:
            column_index = headers.index(column_name)
            column_letter = index_to_column_letter(column_index)
            print(f"Column '{column_name}' already exists at column {column_letter}")
            return column_letter

        # Add new column header
        next_column_index = len(headers)
        column_letter = index_to_column_letter(next_column_index)

        # Check if we need to expand the sheet
        if next_column_index >= current_column_count:
            columns_to_add = max(10, next_column_index - current_column_count + 1)
            expand_sheet_columns(service, spreadsheet_id, sheet_id, columns_to_add)

        service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f'{sheet_name}!{column_letter}1',
            valueInputOption='RAW',
            body={'values': [[column_name]]}
        ).execute()

        print(f"Created new column '{column_name}' at column {column_letter}")
        return column_letter

    except HttpError as error:
        print(f"An error occurred: {error}")
        raise


@retry(
    retry=retry_if_exception_type(HttpError),
    wait=wait_exponential(multiplier=1, min=4, max=60),
    stop=stop_after_attempt(10),
    before_sleep=lambda retry_state: print(f"Rate limit hit (attempt {retry_state.attempt_number}), retrying in {retry_state.next_action.sleep:.1f} seconds...")
)
def find_row_by_cve_link(service, spreadsheet_id: str, sheet_name: str, cve_link: str) -> int:
    try:
        # First, get all data to find the cve_link column
        result = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range=f'{sheet_name}!1:1'
        ).execute()

        headers = result.get('values', [[]])[0] if result.get('values') else []

        # Find the cve_link column
        cve_link_column_index = None
        for i, header in enumerate(headers):
            if header.lower() == 'cve_link':
                cve_link_column_index = i
                break

        if cve_link_column_index is None:
            print("Warning: 'cve_link' column not found in the sheet")
            return None

        # Get the column letter for cve_link
        cve_column_letter = index_to_column_letter(cve_link_column_index)

        # Read all values in the cve_link column
        result = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range=f'{sheet_name}!{cve_column_letter}:{cve_column_letter}'
        ).execute()

        values = result.get('values', [])

        # Search for the CVE link (case-insensitive)
        for row_idx, row in enumerate(values):
            if row and len(row) > 0:
                cell_value = row[0].strip()
                if cell_value.lower() == cve_link.lower():
                    row_number = row_idx + 1  # Convert to 1-indexed
                    print(f"Found CVE link '{cve_link}' at row {row_number}")
                    return row_number

        print(f"CVE link '{cve_link}' not found in the sheet")
        return None

    except HttpError as error:
        print(f"An error occurred while searching for CVE link: {error}")
        raise

def find_row_by_cve_link_csv(cve_link: str) -> int:
    with open(DATASET_CSV) as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader):
            if cve_link.lower() == row['cve_link'].lower():
                return idx + 2
    return None

@retry(
    retry=retry_if_exception_type(HttpError),
    wait=wait_exponential(multiplier=1, min=4, max=60),
    stop=stop_after_attempt(10),
    before_sleep=lambda retry_state: print(f"Rate limit hit (attempt {retry_state.attempt_number}), retrying in {retry_state.next_action.sleep:.1f} seconds...")
)
def _get_sheet_values(service, spreadsheet_id: str, range_name: str):
    """Helper function to read values from a range with retry logic"""
    result = service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id,
        range=range_name
    ).execute()
    return result


@retry(
    retry=retry_if_exception_type(HttpError),
    wait=wait_exponential(multiplier=1, min=4, max=60),
    stop=stop_after_attempt(10),
    before_sleep=lambda retry_state: print(f"Rate limit hit (attempt {retry_state.attempt_number}), retrying in {retry_state.next_action.sleep:.1f} seconds...")
)
def _update_sheet_value(service, spreadsheet_id: str, range_name: str, value: str):
    """Helper function to update a single cell value with retry logic"""
    service.spreadsheets().values().update(
        spreadsheetId=spreadsheet_id,
        range=range_name,
        valueInputOption='RAW',
        body={'values': [[value]]}
    ).execute()


def append_to_google_sheet(sheet_name: str, method_data: str, row_number: int = None, column_name: str = 'Vulnerable Methods (Tool Result)'):
    """
    Append the method data to Google Sheets

    Args:
        method_data: Formatted method string (with newlines for multiple methods)
        row_number: Optional specific row number. If None, appends to next empty row
        column_name: Name of the column to write to (default: 'Vulnerable Methods (Tool Result)')
    """
    credentials = load_credentials()
    service = build('sheets', 'v4', credentials=credentials)

    try:
        # Get or create the column for tool results
        column_letter = get_or_create_column(
            service, SPREADSHEET_ID, sheet_name, column_name
        )

        # Determine which row to write to
        if row_number is None:
            # Find the next empty row
            result = _get_sheet_values(
                service, SPREADSHEET_ID,
                f'{sheet_name}!{column_letter}:{column_letter}'
            )

            values = result.get('values', [])
            row_number = len(values) + 1

        # Write the data
        range_name = f'{sheet_name}!{column_letter}{row_number}'

        _update_sheet_value(service, SPREADSHEET_ID, range_name, method_data)

        print(f"Successfully uploaded method data to {range_name}")
        print(f"Number of methods uploaded: {len(method_data.split(chr(10)))}")

    except HttpError as error:
        print(f"An error occurred: {error}")
        raise


def save_token_count(service, spreadsheet_id: str, sheet_name: str,
                     row_number: int, token_count: int, token_column: str):
    """
    Save token count to the specified column

    Args:
        service: Google Sheets API service instance
        spreadsheet_id: The ID of the spreadsheet
        sheet_name: The name of the sheet
        row_number: The row number to write to
        token_count: The token count value
        token_column: Name of the token column (e.g., 'Input Tokens', 'Output Tokens')
    """
    try:
        # Get or create the token column
        column_letter = get_or_create_column(
            service, spreadsheet_id, sheet_name, token_column
        )

        # Write the token count
        range_name = f'{sheet_name}!{column_letter}{row_number}'

        _update_sheet_value(service, spreadsheet_id, range_name, str(token_count))

        print(f"Successfully saved {token_column}: {token_count} to {range_name}")

    except HttpError as error:
        print(f"Error saving token count: {error}")
        raise


def save_duration(service, spreadsheet_id: str, sheet_name: str,
                  row_number: int, duration_seconds: float, duration_column: str = 'Duration (seconds)'):
    """
    Save duration in seconds to the specified column

    Args:
        service: Google Sheets API service instance
        spreadsheet_id: The ID of the spreadsheet
        sheet_name: The name of the sheet
        row_number: The row number to write to
        duration_seconds: The duration value in seconds
        duration_column: Name of the duration column (default: 'Duration (seconds)')
    """
    try:
        # Get or create the duration column
        column_letter = get_or_create_column(
            service, spreadsheet_id, sheet_name, duration_column
        )

        # Write the duration (rounded to 2 decimal places)
        range_name = f'{sheet_name}!{column_letter}{row_number}'

        _update_sheet_value(service, spreadsheet_id, range_name, str(round(duration_seconds, 2)))

        print(f"Successfully saved {duration_column}: {duration_seconds:.2f}s to {range_name}")

    except HttpError as error:
        print(f"Error saving duration: {error}")
        raise


def save_result_to_sheet(sheet_name: str, output_file: str, cve_link: str, column_name: str = 'Vulnerable Methods (Tool Result)',
                         input_tokens: int = 0, output_tokens: int = 0, duration_seconds: float = 0.0, ) -> bool:
    """
    Save analysis results to Google Sheets by finding the matching CVE link row

    Args:
        output_file: Path to the agent output JSON file
        cve_link: The CVE link to search for in the sheet
        column_name: Name of the column to write to (default: 'Vulnerable Methods (Tool Result)')
        input_tokens: Number of input tokens used by the LLM
        output_tokens: Number of output tokens generated by the LLM
        duration_seconds: Duration of the LLM call in seconds
        sheet_name: google sheet name

    Returns:
        True if successful, False otherwise
    """
    try:
        print(f"Loading agent output from {output_file}...")
        agent_output = load_agent_output(output_file)

        print("Extracting vulnerable methods...")
        method_list = extract_methods(agent_output)

        if not method_list:
            print("No vulnerable methods found in agent_output.json")
            formatted_data = "No vulnerable methods found"
        else:
            print(f"Found {len(method_list)} vulnerable methods:")
            for i, method in enumerate(method_list, 1):
                print(f"  {i}. {method}")

            print("\nFormatting data for Google Sheets...")
            formatted_data = format_methods_for_sheet(method_list)

        print(f"Connecting to Google Sheets...")
        credentials = load_credentials()
        service = build('sheets', 'v4', credentials=credentials)

        print(f"Searching for CVE link: {cve_link}")
        # row_number = find_row_by_cve_link(service, SPREADSHEET_ID, sheet_name, cve_link)
        row_number = find_row_by_cve_link_csv(cve_link)
        if row_number is None:
            print(f"ERROR: CVE link '{cve_link}' not found in the sheet")
            print("Please ensure the CVE link exists in the 'cve_link' column")
            return False

        print(f"Uploading to Google Sheets at row {row_number}...")
        print(f"Target column: {column_name}")
        append_to_google_sheet(sheet_name, formatted_data, row_number, column_name)

        # Save token usage information
        if input_tokens > 0 or output_tokens > 0 or duration_seconds > 0:
            print(f"\nSaving metrics...")
            print(f"Input tokens: {input_tokens}")
            print(f"Output tokens: {output_tokens}")
            print(f"Duration: {duration_seconds:.2f} seconds")

            input_token_column = 'Input Tokens'
            output_token_column = 'Output Tokens'

            try:
                # Save input tokens
                if input_tokens > 0:
                    save_token_count(service, SPREADSHEET_ID, sheet_name, row_number,
                                    input_tokens, input_token_column)
                # Save output tokens
                if output_tokens > 0:
                    save_token_count(service, SPREADSHEET_ID, sheet_name, row_number,
                                    output_tokens, output_token_column)
                # Save duration
                if duration_seconds > 0:
                    save_duration(service, SPREADSHEET_ID, sheet_name, row_number,
                                 duration_seconds)
                print("✓ Metrics saved successfully")
            except Exception as e:
                print(f"Warning: Failed to save metrics: {e}")

        print("\n✓ Upload completed successfully!")
        print(f"View your sheet at: https://docs.google.com/spreadsheets/d/{SPREADSHEET_ID}")
        return True

    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        return False


def main():
    """Main function to orchestrate the upload process"""
    try:
        print("Loading agent output...")
        agent_output = load_agent_output()

        print("Extracting vulnerable methods...")
        method_list = extract_methods(agent_output)

        if not method_list:
            print("No vulnerable methods found in agent_output.json")
            return

        print(f"Found {len(method_list)} vulnerable methods:")
        for i, method in enumerate(method_list, 1):
            print(f"  {i}. {method}")

        print("\nFormatting data for Google Sheets...")
        formatted_data = format_methods_for_sheet(method_list)

        print("Uploading to Google Sheets...")
        append_to_google_sheet(formatted_data)

        print("\n✓ Upload completed successfully!")
        print(f"View your sheet at: https://docs.google.com/spreadsheets/d/{SPREADSHEET_ID}")

    except Exception as e:
        print(f"Error: {e}")
        raise


if __name__ == '__main__':
    main()
