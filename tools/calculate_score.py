#!/usr/bin/env python3

import os
import argparse
from typing import Dict, List, Tuple
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from config import SCOPES, CREDENTIALS_FILE, SPREADSHEET_ID

def load_credentials():
    """Load Google Sheets API credentials"""
    if not os.path.exists(CREDENTIALS_FILE):
        raise FileNotFoundError(f"Credentials file '{CREDENTIALS_FILE}' not found")

    credentials = service_account.Credentials.from_service_account_file(
        CREDENTIALS_FILE, scopes=SCOPES
    )
    return credentials


def get_column_data(service, spreadsheet_id: str, sheet_name: str, column_name: str) -> List[str]:
    """
    Get all data from a specific column by column name

    Returns:
        List of cell values (excluding header)
    """
    try:
        # Get all headers
        result = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range=f'{sheet_name}!1:1'
        ).execute()

        headers = result.get('values', [[]])[0] if result.get('values') else []

        # Find column index
        column_index = None
        for i, header in enumerate(headers):
            if header.lower() == column_name.lower():
                column_index = i
                break

        if column_index is None:
            return []

        # Convert index to column letter
        column_letter = chr(65 + column_index) if column_index < 26 else \
                       chr(65 + column_index // 26 - 1) + chr(65 + column_index % 26)

        # Get all data from that column
        result = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range=f'{sheet_name}!{column_letter}2:{column_letter}'  # Skip header
        ).execute()

        values = result.get('values', [])
        return [row[0] if row else '' for row in values]

    except HttpError as error:
        print(f"Error reading column '{column_name}': {error}")
        return []




def parse_api_list(api_string: str) -> List[str]:
    """
    Parse API string into a list of APIs

    Args:
        api_string: String containing APIs, separated by newlines or semicolons

    Returns:
        List of API strings
    """
    if not api_string or not api_string.strip():
        return []

    # Split by newline or semicolon, and filter out empty strings
    apis = []
    for delimiter in ['\n', ';']:
        if delimiter in api_string:
            apis = [api.strip() for api in api_string.split(delimiter) if api.strip()]
            break

    # If no delimiter found, treat the whole string as a single API
    if not apis:
        apis = [api_string.strip()]

    return apis


def normalize_api_name(api: str) -> str:
    """
    Normalize API name for comparison

    Since AST diff now returns symbol in format like 'ClassName$InnerClass.method()',
    we can normalize by simply removing parameters and package prefix.

    Args:
        api: API string to normalize (e.g., 'org.apache.AprEndpoint$AprSocketWrapper.populateLocalAddr()')

    Returns:
        Normalized API name (e.g., 'AprEndpoint$AprSocketWrapper.populateLocalAddr')
    """
    api = api.strip()

    # Remove parameters if present
    if '(' in api:
        api = api.split('(')[0]

    # Remove package prefix, keep only class name (with inner class if present) and method name
    # e.g., 'org.apache.AprEndpoint$AprSocketWrapper.populateLocalAddr' -> 'AprEndpoint$AprSocketWrapper.populateLocalAddr'
    parts = api.split('.')
    if len(parts) >= 2:
        # The second-to-last part contains the class name (potentially with $InnerClass)
        # The last part is the method name
        return f"{parts[-2]}.{parts[-1]}"

    return api


def extract_method_name(api: str) -> str:
    """
    Extract just the method name from an API string

    Args:
        api: API string (e.g., "ClassName.methodName()" or "pkg.ClassName.methodName")

    Returns:
        Just the method name (e.g., "methodName")
    """
    # Remove parameters if present
    if '(' in api:
        api = api.split('(')[0]

    # Get the last part (method name)
    parts = api.split('.')
    return parts[-1] if parts else api


def extract_all_class_names(api: str) -> list:
    """
    Extract all potential class names from an API string, including inner classes

    Args:
        api: API string (e.g., "org.apache.tomcat.util.net.AprEndpoint$AprSocketWrapper.populateRemoteAddr()")

    Returns:
        List of class names including outer classes from inner class notation
        e.g., ["AprSocketWrapper", "AprEndpoint", "net", "util", "tomcat", "apache", "org"]
    """
    # Remove parameters if present
    if '(' in api:
        api = api.split('(')[0]

    parts = api.split('.')
    if len(parts) <= 1:
        return []

    # Remove the method name (last part)
    class_parts = parts[:-1]

    # Extract all class names including inner classes (split by $)
    all_classes = []
    for part in class_parts:
        if '$' in part:
            # Split inner class notation: AprEndpoint$AprSocketWrapper -> [AprEndpoint, AprSocketWrapper]
            inner_parts = part.split('$')
            all_classes.extend(inner_parts)
        else:
            all_classes.append(part)

    return all_classes


def api_matches(gt_api: str, retrieved_api: str) -> bool:
    """
    Check if a retrieved API matches a ground truth API

    Since AST diff now returns symbols in consistent format (e.g., 'ClassName$InnerClass.method()'),
    we can simply normalize both APIs and compare them directly.

    Args:
        gt_api: Ground truth API (e.g., 'AprEndpoint.populateRemoteAddr()')
        retrieved_api: Retrieved API (e.g., 'org.apache.AprEndpoint$AprSocketWrapper.populateRemoteAddr()')

    Returns:
        True if APIs match, False otherwise
    """
    gt_api = gt_api.strip()
    retrieved_api = retrieved_api.strip()

    # Exact match
    if gt_api == retrieved_api:
        return True

    # Normalized match - this is the primary matching method
    # Both will be normalized to format: 'ClassName$InnerClass.method' (without params or package)
    gt_normalized = normalize_api_name(gt_api)
    retrieved_normalized = normalize_api_name(retrieved_api)

    return gt_normalized == retrieved_normalized


def calculate_ap_rr(ground_truth_apis: List[str], retrieved_apis: List[str]) -> Tuple[float, float]:
    """
    Calculate Average Precision (AP) and Reciprocal Rank (RR) for a single query

    For a single query, AP = RR when there's only one relevant document.

    Args:
        ground_truth_apis: List of correct APIs (ground truth)
        retrieved_apis: List of APIs returned by the tool (ranked by position)

    Returns:
        (AP, RR) tuple

    Example:
        ground_truth = ['api1', 'api2']
        retrieved = ['wrong1', 'wrong2', 'wrong3', 'api1', 'api2']
        Position 4: P(4) = 1/4
        Position 5: P(5) = 2/5
        AP = (1/4 + 2/5) / 2 = 0.325
        RR = 1/4 = 0.25 (first relevant at position 4)
    """
    if not ground_truth_apis or not retrieved_apis:
        return 0.0, 0.0

    # Normalize ground truth APIs
    gt_list = [api.strip() for api in ground_truth_apis if api.strip()]

    if not gt_list:
        return 0.0, 0.0

    num_relevant = len(gt_list)

    # Track which GT APIs have been matched to avoid double-counting
    matched_gt_indices = set()

    # Calculate AP and RR
    sum_precisions = 0.0
    num_relevant_found = 0
    rr = 0.0

    for rank, retrieved_api in enumerate(retrieved_apis, start=1):
        retrieved_api = retrieved_api.strip()

        # Check if this retrieved API matches any GT API (that hasn't been matched yet)
        for gt_idx, gt_api in enumerate(gt_list):
            if gt_idx not in matched_gt_indices and api_matches(gt_api, retrieved_api):
                matched_gt_indices.add(gt_idx)
                num_relevant_found += 1

                # Calculate precision at this rank
                precision_at_k = num_relevant_found / rank
                sum_precisions += precision_at_k

                # Set RR if this is the first relevant document
                if rr == 0.0:
                    rr = 1.0 / rank

                break  # Move to next retrieved API

    # Calculate AP
    ap = sum_precisions / num_relevant if num_relevant > 0 else 0.0

    return ap, rr


def calculate_recall_at_k(ground_truth_apis: List[str], retrieved_apis: List[str], k: int) -> Tuple[int, int]:
    """
    Calculate recall at top-k for a single query

    Args:
        ground_truth_apis: List of correct APIs (ground truth)
        retrieved_apis: List of APIs returned by the tool (ranked by position)
        k: Number of top results to consider

    Returns:
        (recalled_count, expected_count) tuple
        - recalled_count: Number of GT APIs found in top-k
        - expected_count: len(GT)- the expected number to recall
    """
    if not ground_truth_apis or not retrieved_apis:
        return 0, 0

    # Normalize ground truth APIs
    gt_list = [api.strip() for api in ground_truth_apis if api.strip()]

    if not gt_list:
        return 0, 0

    # Expected count is the minimum of GT size and k
    expected_count = len(gt_list)

    # Consider only top-k retrieved APIs
    top_k_apis = retrieved_apis[:k]

    # Track which GT APIs have been matched
    matched_gt_indices = set()

    for retrieved_api in top_k_apis:
        retrieved_api = retrieved_api.strip()

        # Check if this retrieved API matches any GT API (that hasn't been matched yet)
        for gt_idx, gt_api in enumerate(gt_list):
            if gt_idx not in matched_gt_indices and api_matches(gt_api, retrieved_api):
                matched_gt_indices.add(gt_idx)
                break  # Move to next retrieved API

    recalled_count = len(matched_gt_indices)

    return recalled_count, expected_count


def write_map_mrr_to_sheet(service, spreadsheet_id: str, sheet_name: str, map_mrr_result: Dict):
    """
    Write AP, RR, and Recall@K scores to new columns in the sheet, and add summary rows right after the data

    Args:
        service: Google Sheets API service
        spreadsheet_id: The spreadsheet ID
        sheet_name: The sheet name
        map_mrr_result: Result from calculate_map_mrr containing metrics and row_scores
    """
    try:
        metrics = map_mrr_result['metrics']
        row_scores = map_mrr_result['row_scores']

        # Get the spreadsheet metadata to find sheet ID and current dimensions
        spreadsheet = service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()

        # Find the sheet by name
        sheet_id = None
        current_columns = 0
        for sheet in spreadsheet.get('sheets', []):
            if sheet['properties']['title'] == sheet_name:
                sheet_id = sheet['properties']['sheetId']
                current_columns = sheet['properties']['gridProperties']['columnCount']
                break

        if sheet_id is None:
            raise ValueError(f"Sheet '{sheet_name}' not found")

        # Get the spreadsheet to find the next available columns
        result = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range=f'{sheet_name}!1:1'
        ).execute()

        headers = result.get('values', [[]])[0] if result.get('values') else []
        next_col_index = len(headers)

        # Check if we need to expand columns
        required_columns = next_col_index + 6  # Need 6 more columns: AP, RR, Recall@1, Recall@5, Recall@10, Recall@50
        if required_columns > current_columns:
            # Expand the sheet to accommodate new columns
            requests = [{
                'appendDimension': {
                    'sheetId': sheet_id,
                    'dimension': 'COLUMNS',
                    'length': required_columns - current_columns
                }
            }]

            service.spreadsheets().batchUpdate(
                spreadsheetId=spreadsheet_id,
                body={'requests': requests}
            ).execute()

            print(f"  Expanded sheet from {current_columns} to {required_columns} columns")

        # Column letters
        def col_letter(index):
            """Convert column index to letter (0->A, 1->B, etc.)"""
            result = ""
            while index >= 0:
                result = chr(65 + index % 26) + result
                index = index // 26 - 1
            return result

        ap_col = col_letter(next_col_index)
        rr_col = col_letter(next_col_index + 1)
        recall_1_col = col_letter(next_col_index + 2)
        recall_5_col = col_letter(next_col_index + 3)
        recall_10_col = col_letter(next_col_index + 4)
        recall_50_col = col_letter(next_col_index + 5)

        # Prepare data for all columns
        all_data = [['Score AP', 'Score RR', 'Recall at top1', 'Recall at top5', 'Recall at top10', 'Recall at top50']]  # Headers

        # Calculate number of data rows (header + data rows)
        num_data_rows = len(row_scores)

        for ap, rr, recall_top1_tuple, recall_top5_tuple, recall_top10_tuple, recall_top50_tuple, is_single in row_scores:
            if ap is None:
                all_data.append(['', '', '', '', '', ''])
            else:
                recall_1, expected_1 = recall_top1_tuple
                recall_5, expected_5 = recall_top5_tuple
                recall_10, expected_10 = recall_top10_tuple
                recall_50, expected_50 = recall_top50_tuple
                all_data.append([
                    round(ap, 4),
                    round(rr, 4),
                    recall_1,
                    recall_5,
                    recall_10,
                    recall_50
                ])

        # Now we're at row (1 + num_data_rows + 1) = row after all data
        # Add summary rows right after the data
        single = metrics['single']
        multi = metrics['multi']

        # Single API summary
        all_data.append([
            f"Single API MAP: {single['sum_ap']:.3f} / {single['count']} = {single['map']:.4f}",
            f"Single API MRR: {single['sum_rr']:.3f} / {single['count']} = {single['mrr']:.4f}",
            f"Single Recall@1: {single['sum_recall_top1']} / {single['sum_expected_top1']} = {single['recall_top1']:.4f}",
            f"Single Recall@5: {single['sum_recall_top5']} / {single['sum_expected_top5']} = {single['recall_top5']:.4f}",
            f"Single Recall@10: {single['sum_recall_top10']} / {single['sum_expected_top10']} = {single['recall_top10']:.4f}",
            f"Single Recall@50: {single['sum_recall_top50']} / {single['sum_expected_top50']} = {single['recall_top50']:.4f}"
        ])

        # Multi API summary
        all_data.append([
            f"Multi API MAP: {multi['sum_ap']:.3f} / {multi['count']} = {multi['map']:.4f}",
            f"Multi API MRR: {multi['sum_rr']:.3f} / {multi['count']} = {multi['mrr']:.4f}",
            f"Multi Recall@1: {multi['sum_recall_top1']} / {multi['sum_expected_top1']} = {multi['recall_top1']:.4f}",
            f"Multi Recall@5: {multi['sum_recall_top5']} / {multi['sum_expected_top5']} = {multi['recall_top5']:.4f}",
            f"Multi Recall@10: {multi['sum_recall_top10']} / {multi['sum_expected_top10']} = {multi['recall_top10']:.4f}",
            f"Multi Recall@50: {multi['sum_recall_top50']} / {multi['sum_expected_top50']} = {multi['recall_top50']:.4f}"
        ])

        # Overall/Total summary
        overall = metrics['overall']
        all_data.append([
            f"Total MAP: {overall['sum_ap']:.3f} / {overall['count']} = {overall['map']:.4f}",
            f"Total MRR: {overall['sum_rr']:.3f} / {overall['count']} = {overall['mrr']:.4f}",
            f"Total Recall@1: {overall['sum_recall_top1']} / {overall['sum_expected_top1']} = {overall['recall_top1']:.4f}",
            f"Total Recall@5: {overall['sum_recall_top5']} / {overall['sum_expected_top5']} = {overall['recall_top5']:.4f}",
            f"Total Recall@10: {overall['sum_recall_top10']} / {overall['sum_expected_top10']} = {overall['recall_top10']:.4f}",
            f"Total Recall@50: {overall['sum_recall_top50']} / {overall['sum_expected_top50']} = {overall['recall_top50']:.4f}"
        ])

        # Write all columns
        range_name = f'{sheet_name}!{ap_col}1'
        body = {
            'values': all_data
        }

        service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=range_name,
            valueInputOption='RAW',
            body=body
        ).execute()

        summary_start_row = 1 + num_data_rows + 1  # header + data rows + 1
        print(f"\n✓ AP, RR, and Recall@K scores written to columns {ap_col} through {recall_50_col}")
        print(f"  Data rows: {ap_col}2:{recall_50_col}{1 + num_data_rows}")
        print(f"  Summary starts at row: {summary_start_row}")
        print(f"  View at: https://docs.google.com/spreadsheets/d/{spreadsheet_id}")

    except HttpError as error:
        print(f"Error writing MAP/MRR/Recall scores to sheet: {error}")


def calculate_map_mrr(service, spreadsheet_id: str, sheet_name: str,
                      ground_truth_column: str = 'Root cause description',
                      result_column: str = 'Vulnerable APIs (Tool Result)') -> Dict:
    """
    Calculate MAP (Mean Average Precision), MRR (Mean Reciprocal Rank), and Recall@K
    Separately for single-API and multi-API queries

    Args:
        service: Google Sheets API service
        spreadsheet_id: The spreadsheet ID
        sheet_name: The sheet name
        ground_truth_column: Column name containing ground truth APIs
        result_column: Column name containing tool result APIs

    Returns:
        Dictionary with:
        - 'metrics': overall, single-API, and multi-API metrics
        - 'row_scores': list of (ap, rr, recall_top1, recall_top5, recall_top10, recall_top50, is_single_api) for each row
    """
    print(f"\nCalculating MAP, MRR, and Recall@K...")
    print(f"  Ground truth column: '{ground_truth_column}'")
    print(f"  Result column: '{result_column}'")

    # Get ground truth and result data
    gt_data = get_column_data(service, spreadsheet_id, sheet_name, ground_truth_column)
    result_data = get_column_data(service, spreadsheet_id, sheet_name, result_column)

    if not gt_data or not result_data:
        print("  Warning: No data found in one or both columns")
        return {
            'metrics': {
                'overall': {'map': 0.0, 'mrr': 0.0, 'count': 0, 'sum_ap': 0.0, 'sum_rr': 0.0,
                           'recall_top1': 0.0, 'recall_top5': 0.0, 'recall_top10': 0.0, 'recall_top50': 0.0,
                           'sum_recall_top1': 0, 'sum_recall_top5': 0, 'sum_recall_top10': 0, 'sum_recall_top50': 0,
                           'sum_expected_top1': 0, 'sum_expected_top5': 0, 'sum_expected_top10': 0, 'sum_expected_top50': 0},
                'single': {'map': 0.0, 'mrr': 0.0, 'count': 0, 'sum_ap': 0.0, 'sum_rr': 0.0,
                          'recall_top1': 0.0, 'recall_top5': 0.0, 'recall_top10': 0.0, 'recall_top50': 0.0,
                          'sum_recall_top1': 0, 'sum_recall_top5': 0, 'sum_recall_top10': 0, 'sum_recall_top50': 0,
                          'sum_expected_top1': 0, 'sum_expected_top5': 0, 'sum_expected_top10': 0, 'sum_expected_top50': 0},
                'multi': {'map': 0.0, 'mrr': 0.0, 'count': 0, 'sum_ap': 0.0, 'sum_rr': 0.0,
                         'recall_top1': 0.0, 'recall_top5': 0.0, 'recall_top10': 0.0, 'recall_top50': 0.0,
                         'sum_recall_top1': 0, 'sum_recall_top5': 0, 'sum_recall_top10': 0, 'sum_recall_top50': 0,
                         'sum_expected_top1': 0, 'sum_expected_top5': 0, 'sum_expected_top10': 0, 'sum_expected_top50': 0}
            },
            'row_scores': []
        }

    # Ensure both lists have the same length
    max_len = max(len(gt_data), len(result_data))
    gt_data.extend([''] * (max_len - len(gt_data)))
    result_data.extend([''] * (max_len - len(result_data)))

    # Calculate AP, RR, and Recall@K for each query, categorized by single/multi API
    overall_ap_scores = []
    overall_rr_scores = []
    overall_recall_top1 = []
    overall_recall_top5 = []
    overall_recall_top10 = []
    overall_recall_top50 = []
    overall_expected_top1 = []
    overall_expected_top5 = []
    overall_expected_top10 = []
    overall_expected_top50 = []

    single_ap_scores = []
    single_rr_scores = []
    single_recall_top1 = []
    single_recall_top5 = []
    single_recall_top10 = []
    single_recall_top50 = []
    single_expected_top1 = []
    single_expected_top5 = []
    single_expected_top10 = []
    single_expected_top50 = []

    multi_ap_scores = []
    multi_rr_scores = []
    multi_recall_top1 = []
    multi_recall_top5 = []
    multi_recall_top10 = []
    multi_recall_top50 = []
    multi_expected_top1 = []
    multi_expected_top5 = []
    multi_expected_top10 = []
    multi_expected_top50 = []

    row_scores = []  # Store (ap, rr, recall_top1_tuple, recall_top5_tuple, recall_top10_tuple, recall_top50_tuple, is_single_api) for each row

    for idx, (gt_str, result_str) in enumerate(zip(gt_data, result_data)):
        # For rows without data, add empty scores
        if not gt_str.strip() or not result_str.strip():
            row_scores.append((None, None, (None, None), (None, None), (None, None), (None, None), None))
            continue

        # Parse API lists
        gt_apis = parse_api_list(gt_str)
        result_apis = parse_api_list(result_str)

        if not gt_apis or not result_apis:
            row_scores.append((None, None, (None, None), (None, None), (None, None), (None, None), None))
            continue

        # Calculate AP and RR
        ap, rr = calculate_ap_rr(gt_apis, result_apis)

        # Calculate Recall@K
        recall_1, expected_1 = calculate_recall_at_k(gt_apis, result_apis, 1)
        recall_5, expected_5 = calculate_recall_at_k(gt_apis, result_apis, 5)
        recall_10, expected_10 = calculate_recall_at_k(gt_apis, result_apis, 10)
        recall_50, expected_50 = calculate_recall_at_k(gt_apis, result_apis, 50)

        is_single_api = len(gt_apis) == 1

        row_scores.append((ap, rr, (recall_1, expected_1), (recall_5, expected_5), (recall_10, expected_10), (recall_50, expected_50), is_single_api))

        # Add to overall scores
        overall_ap_scores.append(ap)
        overall_rr_scores.append(rr)
        overall_recall_top1.append(recall_1)
        overall_recall_top5.append(recall_5)
        overall_recall_top10.append(recall_10)
        overall_recall_top50.append(recall_50)
        overall_expected_top1.append(expected_1)
        overall_expected_top5.append(expected_5)
        overall_expected_top10.append(expected_10)
        overall_expected_top50.append(expected_50)

        # Categorize by single or multi API
        if is_single_api:
            single_ap_scores.append(ap)
            single_rr_scores.append(rr)
            single_recall_top1.append(recall_1)
            single_recall_top5.append(recall_5)
            single_recall_top10.append(recall_10)
            single_recall_top50.append(recall_50)
            single_expected_top1.append(expected_1)
            single_expected_top5.append(expected_5)
            single_expected_top10.append(expected_10)
            single_expected_top50.append(expected_50)
        else:
            multi_ap_scores.append(ap)
            multi_rr_scores.append(rr)
            multi_recall_top1.append(recall_1)
            multi_recall_top5.append(recall_5)
            multi_recall_top10.append(recall_10)
            multi_recall_top50.append(recall_50)
            multi_expected_top1.append(expected_1)
            multi_expected_top5.append(expected_5)
            multi_expected_top10.append(expected_10)
            multi_expected_top50.append(expected_50)

    # Calculate metrics
    def calc_metrics(ap_scores, rr_scores, recall_top1, recall_top5, recall_top10, recall_top50,
                     expected_top1, expected_top5, expected_top10, expected_top50):
        if not ap_scores:
            return {'map': 0.0, 'mrr': 0.0, 'count': 0, 'sum_ap': 0.0, 'sum_rr': 0.0,
                   'recall_top1': 0.0, 'recall_top5': 0.0, 'recall_top10': 0.0, 'recall_top50': 0.0,
                   'sum_recall_top1': 0, 'sum_recall_top5': 0, 'sum_recall_top10': 0, 'sum_recall_top50': 0,
                   'sum_expected_top1': 0, 'sum_expected_top5': 0, 'sum_expected_top10': 0, 'sum_expected_top50': 0}

        sum_recall_1 = sum(recall_top1)
        sum_recall_5 = sum(recall_top5)
        sum_recall_10 = sum(recall_top10)
        sum_recall_50 = sum(recall_top50)
        sum_exp_1 = sum(expected_top1)
        sum_exp_5 = sum(expected_top5)
        sum_exp_10 = sum(expected_top10)
        sum_exp_50 = sum(expected_top50)

        return {
            'map': sum(ap_scores) / len(ap_scores),
            'mrr': sum(rr_scores) / len(rr_scores),
            'count': len(ap_scores),
            'sum_ap': sum(ap_scores),
            'sum_rr': sum(rr_scores),
            'recall_top1': sum_recall_1 / sum_exp_1 if sum_exp_1 > 0 else 0.0,
            'recall_top5': sum_recall_5 / sum_exp_5 if sum_exp_5 > 0 else 0.0,
            'recall_top10': sum_recall_10 / sum_exp_10 if sum_exp_10 > 0 else 0.0,
            'recall_top50': sum_recall_50 / sum_exp_50 if sum_exp_50 > 0 else 0.0,
            'sum_recall_top1': sum_recall_1,
            'sum_recall_top5': sum_recall_5,
            'sum_recall_top10': sum_recall_10,
            'sum_recall_top50': sum_recall_50,
            'sum_expected_top1': sum_exp_1,
            'sum_expected_top5': sum_exp_5,
            'sum_expected_top10': sum_exp_10,
            'sum_expected_top50': sum_exp_50
        }

    return {
        'metrics': {
            'overall': calc_metrics(overall_ap_scores, overall_rr_scores,
                                   overall_recall_top1, overall_recall_top5, overall_recall_top10, overall_recall_top50,
                                   overall_expected_top1, overall_expected_top5, overall_expected_top10, overall_expected_top50),
            'single': calc_metrics(single_ap_scores, single_rr_scores,
                                  single_recall_top1, single_recall_top5, single_recall_top10, single_recall_top50,
                                  single_expected_top1, single_expected_top5, single_expected_top10, single_expected_top50),
            'multi': calc_metrics(multi_ap_scores, multi_rr_scores,
                                 multi_recall_top1, multi_recall_top5, multi_recall_top10, multi_recall_top50,
                                 multi_expected_top1, multi_expected_top5, multi_expected_top10, multi_expected_top50)
        },
        'row_scores': row_scores
    }


def main(sheet_name: str, write_to_sheet: bool = False, result_column: str = 'Vulnerable APIs (Tool Result)'):
    """
    Main function to calculate and display MAP, MRR, and Recall metrics
    """
    try:
        print("Loading Google Sheets credentials...")
        credentials = load_credentials()
        service = build('sheets', 'v4', credentials=credentials)

        print(f"Reading data from: {SPREADSHEET_ID}")
        print(f"Sheet: {sheet_name}\n")

        # Calculate MAP, MRR, and Recall
        map_mrr_result = calculate_map_mrr(
            service, SPREADSHEET_ID, sheet_name,
            ground_truth_column='Root cause description',
            result_column=result_column
        )

        metrics = map_mrr_result['metrics']

        # Print MAP, MRR, and Recall results
        print("\n" + "="*80)
        print("RANKING METRICS (MAP, MRR & RECALL)")
        print("="*80)

        # Overall metrics
        overall = metrics['overall']
        print(f"\nOVERALL (All queries)")
        print(f"  Valid queries: {overall['count']}")
        print(f"  MAP (Mean Average Precision): {overall['map']:.4f}")
        print(f"  MRR (Mean Reciprocal Rank):   {overall['mrr']:.4f}")
        print(f"  Recall@1:  {overall['sum_recall_top1']:>3} / {overall['sum_expected_top1']:<3} = {overall['recall_top1']:.4f}")
        print(f"  Recall@5:  {overall['sum_recall_top5']:>3} / {overall['sum_expected_top5']:<3} = {overall['recall_top5']:.4f}")
        print(f"  Recall@10: {overall['sum_recall_top10']:>3} / {overall['sum_expected_top10']:<3} = {overall['recall_top10']:.4f}")
        print(f"  Recall@50: {overall['sum_recall_top50']:>3} / {overall['sum_expected_top50']:<3} = {overall['recall_top50']:.4f}")

        # Single API metrics
        single = metrics['single']
        print(f"\nSINGLE API (Ground truth has 1 API)")
        print(f"  Valid queries: {single['count']}")
        print(f"  MAP (Mean Average Precision): {single['sum_ap']:.3f} / {single['count']} = {single['map']:.4f}")
        print(f"  MRR (Mean Reciprocal Rank):   {single['sum_rr']:.3f} / {single['count']} = {single['mrr']:.4f}")
        print(f"  Recall@1:  {single['sum_recall_top1']:>3} / {single['sum_expected_top1']:<3} = {single['recall_top1']:.4f}")
        print(f"  Recall@5:  {single['sum_recall_top5']:>3} / {single['sum_expected_top5']:<3} = {single['recall_top5']:.4f}")
        print(f"  Recall@10: {single['sum_recall_top10']:>3} / {single['sum_expected_top10']:<3} = {single['recall_top10']:.4f}")
        print(f"  Recall@50: {single['sum_recall_top50']:>3} / {single['sum_expected_top50']:<3} = {single['recall_top50']:.4f}")

        # Multi API metrics
        multi = metrics['multi']
        print(f"\nMULTI API (Ground truth has multiple APIs)")
        print(f"  Valid queries: {multi['count']}")
        print(f"  MAP (Mean Average Precision): {multi['sum_ap']:.3f} / {multi['count']} = {multi['map']:.4f}")
        print(f"  MRR (Mean Reciprocal Rank):   {multi['sum_rr']:.3f} / {multi['count']} = {multi['mrr']:.4f}")
        print(f"  Recall@1:  {multi['sum_recall_top1']:>3} / {multi['sum_expected_top1']:<3} = {multi['recall_top1']:.4f}")
        print(f"  Recall@5:  {multi['sum_recall_top5']:>3} / {multi['sum_expected_top5']:<3} = {multi['recall_top5']:.4f}")
        print(f"  Recall@10: {multi['sum_recall_top10']:>3} / {multi['sum_expected_top10']:<3} = {multi['recall_top10']:.4f}")
        print(f"  Recall@50: {multi['sum_recall_top50']:>3} / {multi['sum_expected_top50']:<3} = {multi['recall_top50']:.4f}")

        print("="*80)

        # Write to sheet if requested
        if write_to_sheet:
            print("\nWriting AP, RR, and Recall@K scores to Google Sheets...")
            write_map_mrr_to_sheet(service, SPREADSHEET_ID, sheet_name, map_mrr_result)

    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description="Calculate MAP, MRR, and Recall metrics from Google Sheets"
    )
    parser.add_argument(
        '--write-to-sheet',
        action='store_true',
        help="Write AP, RR, and Recall@K scores to the sheet"
    )
    parser.add_argument(
        '--result-column',
        type=str,
        default='Vulnerable APIs (Tool Result)',
        help="Name of the column containing tool results (default: 'Vulnerable APIs (Tool Result)')"
    )
    parser.add_argument(
        '--sheet-name',
        type=str,
        default='',
    )

    args = parser.parse_args()

    main(sheet_name=args.sheet_name, write_to_sheet=args.write_to_sheet, result_column=args.result_column)
