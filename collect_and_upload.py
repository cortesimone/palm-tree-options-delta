#!/usr/bin/env python3
"""
Unified data collection and upload for option contracts.

Collects:
  - Put options with delta ~-0.18 (4 contracts per expiration, 2 expirations)
  - ATM straddle prices (3+ expiration dates)
  - CET timestamp appended at the end

Usage:
    python3 collect_and_upload.py [SYMBOL] [--tab NAME] [--spreadsheet-id ID]

    python3 collect_and_upload.py SPCX
    python3 collect_and_upload.py TSLA --tab STRADDLES
    python3 collect_and_upload.py AAPL --spreadsheet-id "1ABC...xyz"
"""

import argparse
import subprocess
import sys
from pathlib import Path

from google.oauth2 import service_account
from googleapiclient.discovery import build

from config import config
from upload_to_sheet import (
    get_service_credentials,
    upload_sections_to_sheet,
    parse_table_output,
    parse_straddle_output,
)

SCRIPT_DIR = Path(__file__).resolve().parent
FIND_SCRIPT = SCRIPT_DIR / 'find_near_delta_puts.py'
STRADDLE_SCRIPT = SCRIPT_DIR / 'atm_straddle.py'


def run_find_script(symbol, target_delta, count, skip_weeks=0, exp_date=None):
    """Run find_near_delta_puts.py and return its stdout output."""
    cmd = [
        sys.executable, str(FIND_SCRIPT),
        symbol, str(target_delta), str(count),
    ]
    if skip_weeks > 0:
        cmd.extend(['--skip', str(skip_weeks)])
    if exp_date:
        cmd.extend(['--date', exp_date])

    result = subprocess.run(cmd, capture_output=True, text=True, cwd=str(SCRIPT_DIR))
    if result.returncode != 0:
        print('Error running find_near_delta_puts.py:')
        print(f'  stderr: {result.stderr.strip() or "(none)"}')
        print(f'  stdout: {result.stdout.strip() or "(none)"}')
        return None
    return result.stdout


def run_straddle_script(symbol):
    """Run atm_straddle.py --json and return its stdout output."""
    cmd = [
        sys.executable, str(STRADDLE_SCRIPT),
        symbol, '--json',
    ]

    result = subprocess.run(cmd, capture_output=True, text=True, cwd=str(SCRIPT_DIR))
    if result.returncode != 0:
        print(f'Error running atm_straddle.py:')
        print(f'  stderr: {result.stderr.strip() or "(none)"}')
        print(f'  stdout: {result.stdout.strip() or "(none)"}')
        sys.exit(1)
    
    # Debug: show captured output
    stdout_text = result.stdout.strip()
    print(f'  straddle stdout ({len(stdout_text)} bytes): {stdout_text[:200]}')
    print(f'  straddle stderr ({len(result.stderr.strip())} bytes): {result.stderr.strip()[:200]}')
    
    return stdout_text


def main():
    config.require_api_credentials()
    config.require_gsheet_id()

    parser = argparse.ArgumentParser(
        description='Collect and upload option data to Google Sheets.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  %(prog)s SPCX                    use default symbol from config
  %(prog)s TSLA                    upload TSLA data
  %(prog)s AAPL --tab STRADDLES    upload to specific tab
  %(prog)s TSLA --spreadsheet-id "1ABC..."  upload to specific spreadsheet
        """,
    )
    parser.add_argument('symbol', nargs='?', default=None,
                        help=f'Stock ticker (default: {config.cron_symbol})')
    parser.add_argument('--tab', type=str, default=None,
                        help=f'Target tab name (default: {config.gsheet_tab_name})')
    parser.add_argument('--spreadsheet-id', type=str, default=None,
                        help='Google Spreadsheet ID (overrides GOOGLE_SHEET_ID / GSHEET_ID env var)')

    args = parser.parse_args()

    symbol = (args.symbol or config.cron_symbol).upper()
    target_delta = float(config.cron_target_delta)
    count = int(config.cron_count)
    spreadsheet_id = args.spreadsheet_id or config.gsheet_id
    tab_name = args.tab or config.gsheet_tab_name

    print(f'Symbol: {symbol}')
    print(f'Target delta: {target_delta}')
    print(f'Count: {count}')
    print(f'Spreadsheet ID: {spreadsheet_id}')
    print(f'Target tab: {tab_name}\n')

    print('Authenticating with Google Sheets API...')
    creds = get_service_credentials()
    sheets_service = build('sheets', 'v4', credentials=creds)

    sections = []
    for skip_weeks, label in ((0, 'Next Friday'), (1, 'Following Friday')):
        print(f'--- Collecting delta puts: {label} ---')
        puts_output = run_find_script(symbol, target_delta, count, skip_weeks=skip_weeks)
        if puts_output is None:
            print(f'  No data for {label}. Skipping.\n')
            continue
        columns, rows, metadata = parse_table_output(puts_output)
        if not rows:
            print(f'  No data rows found for {label}. Skipping.\n')
            continue
        expiration = metadata.get('expiration', '')
        print(f'  Found {len(rows)} options for {label} ({expiration})')
        sections.append({
            'label': label,
            'columns': columns,
            'rows': rows,
            'metadata': metadata,
        })
        print()

    # Collect ATM straddles even when one put expiration is missing,
    # so a holiday Friday does not leave the tab stale.
    print('--- Collecting ATM straddles ---')
    straddle_output = run_straddle_script(symbol)
    straddle_columns, straddle_rows, straddle_metadata = parse_straddle_output(straddle_output)

    if not straddle_rows:
        print('  No straddle data found.')
    else:
        print(f'  Found {len(straddle_rows)} straddle rows')

    straddle_section = None
    if straddle_rows:
        straddle_section = {
            'columns': straddle_columns,
            'rows': straddle_rows,
            'metadata': straddle_metadata,
        }

    if not sections and not straddle_section:
        print('No data to upload.')
        sys.exit(1)

    # Upload
    print('\n--- Uploading to Google Sheets ---')
    upload_sections_to_sheet(sheets_service, spreadsheet_id, tab_name, sections, straddle_section)
    print('\nUpload complete.')


if __name__ == '__main__':
    main()