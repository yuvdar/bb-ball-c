#!/usr/bin/env python3
"""
Script to read and extract tables from amuta-sport.org.il
Supports extracting tables from individual pages or discovering and processing multiple league pages
"""

import html as html_module
import os
import tempfile
import webbrowser
import pandas as pd
import sys
import time
import logging
import re
from datetime import datetime, timedelta
from typing import List, Dict, Tuple, Optional

# Suppress Selenium logging
logging.getLogger('selenium').setLevel(logging.WARNING)
logging.getLogger('urllib3').setLevel(logging.WARNING)

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC


# Translation mapping for common Hebrew terms to English
HEBREW_TO_ENGLISH = {
    'כדורסל': 'Basketball',
    'גברים': 'Men',
    'נשים': 'Women',
    'דרג': 'Division',
    'אלוף האלופים': 'Champions',
    'תכנית משחקים': 'Game Schedule',
    'דרוג': 'Standings',
}

# Hebrew day names mapping
HEBREW_DAYS = {
    'ראשון': 0,  # Sunday
    'שני': 1,    # Monday
    'שלישי': 2,  # Tuesday
    'רביעי': 3,  # Wednesday
    'חמישי': 4,  # Thursday
    'שישי': 5,   # Friday
    'שבת': 6,    # Saturday
}

# Hebrew column names for display (keep data in Hebrew)
COL_LIGA = 'ליגה'  # League


def translate_hebrew_to_english(text: str) -> str:
    """Translate Hebrew text to English using mapping."""
    result = text
    for hebrew, english in HEBREW_TO_ENGLISH.items():
        result = result.replace(hebrew, english)
    return result.strip()


def get_selenium_driver():
    """Create and return a configured Selenium WebDriver."""
    options = Options()
    options.add_argument('--headless')
    options.add_argument('--no-sandbox')
    options.add_argument('--disable-dev-shm-usage')
    options.add_argument('--disable-gpu')
    options.add_argument('--window-size=1920,1080')
    options.add_argument('user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36')
    options.add_experimental_option('excludeSwitches', ['enable-logging'])
    options.add_experimental_option('useAutomationExtension', False)
    return webdriver.Chrome(options=options)


def discover_league_links(index_url: str) -> Dict[str, str]:
    """
    Discover all league links from the index page.
    Returns a dictionary mapping link display text to URL.
    """
    driver = None
    links = {}
    
    try:
        driver = get_selenium_driver()
        print(f"Loading index page: {index_url}")
        driver.get(index_url)
        time.sleep(2)
        
        # Find all links that contain page_id (league pages)
        all_links = driver.find_elements(By.CSS_SELECTOR, "a[href*='page_id=']")
        
        for link in all_links:
            href = link.get_attribute('href')
            text = link.text.strip()
            
            # Filter out non-league links (like main navigation, "חוזרים", etc.)
            if text and 'page_id=' in href and text not in ['חוזרים', 'צרו קשר']:
                # Clean up the text
                text = re.sub(r'\s+', ' ', text)  # Normalize whitespace
                if text and text not in links:  # Avoid duplicates
                    links[text] = href
        
        print(f"Found {len(links)} league link(s)")
        return links
        
    except Exception as e:
        print(f"Error discovering links: {e}", file=sys.stderr)
        return {}
    finally:
        if driver:
            driver.quit()


def find_next_button(wrapper) -> Optional:
    """Find the next pagination button in a wrapper."""
    # Method 1: Find all pagination buttons and look for next
    all_pagination = wrapper.find_elements(By.CSS_SELECTOR, "a.paginate_button, button.paginate_button")
    
    for btn in all_pagination:
        classes = btn.get_attribute('class') or ''
        btn_text = btn.text.strip().lower()
        if ('next' in classes.lower() or 'next' in btn_text or 'הבא' in btn.text) and 'disabled' not in classes.lower():
            if btn.is_displayed():
                return btn
    
    # Method 2: Try CSS selectors
    next_selectors = [
        "a.paginate_button.next:not(.disabled)",
        "a.paginate_button.next",
    ]
    for selector in next_selectors:
        next_buttons = wrapper.find_elements(By.CSS_SELECTOR, selector)
        for btn in next_buttons:
            classes = btn.get_attribute('class') or ''
            if btn.is_displayed() and 'disabled' not in classes.lower():
                return btn
    
    # Method 3: Try XPath
    xpath = ".//a[contains(@class, 'next') and contains(@class, 'paginate') and not(contains(@class, 'disabled'))]"
    next_buttons = wrapper.find_elements(By.XPATH, xpath)
    for btn in next_buttons:
        if btn.is_displayed():
            return btn
    
    return None


def extract_table_from_wrapper(driver, wrapper, table_idx: int, table_name: str) -> Optional[pd.DataFrame]:
    """Extract a single table from a DataTables wrapper, handling pagination."""
    all_rows = []
    header = None
    
    try:
        table = wrapper.find_element(By.TAG_NAME, "table")
        
        # Get header from first page
        try:
            header_row = table.find_element(By.TAG_NAME, "thead")
            if header_row:
                header_cells = header_row.find_elements(By.TAG_NAME, "th")
                if not header_cells:
                    header_cells = header_row.find_elements(By.TAG_NAME, "td")
                header = [cell.text.strip() for cell in header_cells]
        except:
            try:
                first_row = table.find_element(By.TAG_NAME, "tr")
                header_cells = first_row.find_elements(By.TAG_NAME, "th")
                if not header_cells:
                    header_cells = first_row.find_elements(By.TAG_NAME, "td")
                header = [cell.text.strip() for cell in header_cells]
            except:
                pass
        
        # Detect total number of rows from pagination info
        max_pages = 50  # Default max, will be adjusted
        try:
            pagination_info = wrapper.find_elements(By.CSS_SELECTOR, ".dataTables_info, .paginate_info")
            if pagination_info:
                info_text = pagination_info[0].text
                # Extract total from "מתוך X רשומות" (out of X records)
                match = re.search(r'מתוך\s+(\d+)\s+רשומות', info_text)
                if match:
                    total_rows = int(match.group(1))
                    rows_per_page = 10  # Default, can be detected from first page
                    max_pages = (total_rows // rows_per_page) + 1
                    print(f"    {table_name}: detected {total_rows} total rows, will process up to {max_pages} pages")
        except:
            pass
        
        # Navigate through all pages and collect rows
        page_num = 1
        
        while page_num <= max_pages:
            table = wrapper.find_element(By.TAG_NAME, "table")
            
            # Get current page rows
            try:
                tbody = table.find_element(By.TAG_NAME, "tbody")
                rows = tbody.find_elements(By.TAG_NAME, "tr")
            except:
                rows = table.find_elements(By.TAG_NAME, "tr")
                if header and len(rows) > 0:
                    rows = rows[1:]
            
            page_rows = []
            for row in rows:
                cells = row.find_elements(By.TAG_NAME, "td")
                if cells:
                    row_data = [cell.text.strip() for cell in cells]
                    if row_data and any(cell.strip() for cell in row_data):
                        page_rows.append(row_data)
            
            if page_rows:
                all_rows.extend(page_rows)
                if page_num == 1 or page_num % 5 == 0 or page_num == max_pages:
                    print(f"      Page {page_num}: collected {len(page_rows)} rows (total: {len(all_rows)})")
            
            # Try to go to next page
            if page_num < max_pages:
                try:
                    next_button = find_next_button(wrapper)
                    
                    if next_button:
                        # Click next button
                        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", next_button)
                        time.sleep(0.5)
                        
                        # Try DataTables API first, then fall back to clicking
                        page_changed = False
                        try:
                            table_id = table.get_attribute('id')
                            if not table_id:
                                table_selector = f"table:nth-of-type({table_idx + 1})"
                            else:
                                table_selector = f"#{table_id}"
                            
                            result = driver.execute_script(f"""
                            if (typeof $.fn.dataTable !== 'undefined') {{
                                var tables = $('{table_selector}').DataTable();
                                if (tables && tables.length > 0) {{
                                    var dt = tables[0];
                                    dt.page('next').draw(false);
                                    return {{success: true}};
                                }}
                            }}
                            return {{success: false}};
                            """)
                            
                            if result and result.get('success'):
                                time.sleep(2)
                                page_changed = True
                            else:
                                raise Exception("DataTables API not available")
                        except Exception:
                            driver.execute_script("arguments[0].click();", next_button)
                            time.sleep(3)
                            page_changed = True
                        
                        if page_changed:
                            page_num += 1
                            # Refresh wrapper reference
                            table_wrappers = driver.find_elements(By.CSS_SELECTOR, "div.dataTables_wrapper")
                            valid_wrappers = []
                            for w in table_wrappers:
                                try:
                                    w.find_element(By.TAG_NAME, "table")
                                    pagination = w.find_elements(By.CSS_SELECTOR, ".dataTables_paginate, .paginate_button")
                                    if pagination:
                                        valid_wrappers.append(w)
                                except:
                                    pass
                            if table_idx < len(valid_wrappers):
                                wrapper = valid_wrappers[table_idx]
                        else:
                            break
                    else:
                        break
                except Exception as e:
                    print(f"      Error navigating to next page: {e}")
                    break
            else:
                break
        
        print(f"    {table_name}: collected {len(all_rows)} total rows from {page_num} page(s)")
        
        # Create DataFrame from collected rows
        if all_rows and header:
            df = pd.DataFrame(all_rows, columns=header)
            return df
        elif all_rows:
            max_cols = max(len(row) for row in all_rows) if all_rows else 0
            df = pd.DataFrame(all_rows, columns=[f'Column_{i+1}' for i in range(max_cols)])
            return df
        else:
            return None
            
    except Exception as e:
        print(f"    Error extracting {table_name}: {e}")
        return None


EXTRACT_TABLES_MAX_RETRIES = 3
EXTRACT_TABLES_RETRY_DELAY_SEC = 2


def extract_tables_from_url(url: str) -> Tuple[Optional[pd.DataFrame], Optional[pd.DataFrame]]:
    """
    Extract tables from a URL.
    Returns tuple of (game_schedule_df, league_table_df) or (None, None) if error.
    Retries up to EXTRACT_TABLES_MAX_RETRIES times on failure (e.g. stale element).
    """
    last_error = None
    for attempt in range(EXTRACT_TABLES_MAX_RETRIES):
        driver = None
        try:
            driver = get_selenium_driver()
            if attempt > 0:
                print(f"  Retry {attempt + 1}/{EXTRACT_TABLES_MAX_RETRIES}...")
            print(f"  Loading page: {url}")
            driver.get(url)

            wait = WebDriverWait(driver, 15)
            wait.until(EC.presence_of_element_located((By.TAG_NAME, "table")))

            time.sleep(3)

            table_wrappers = driver.find_elements(By.CSS_SELECTOR, "div.dataTables_wrapper")
            valid_wrappers = []
            for wrapper in table_wrappers:
                try:
                    table = wrapper.find_element(By.TAG_NAME, "table")
                    pagination = wrapper.find_elements(By.CSS_SELECTOR, ".dataTables_paginate, .paginate_button")
                    if table and pagination:
                        valid_wrappers.append(wrapper)
                except Exception:
                    pass

            table_wrappers = valid_wrappers

            if not table_wrappers:
                page_tables = driver.find_elements(By.TAG_NAME, "table")
                for table in page_tables:
                    try:
                        parent = table.find_element(By.XPATH, "./..")
                        if parent and parent.tag_name == "div":
                            try:
                                pagination = parent.find_elements(
                                    By.CSS_SELECTOR, ".dataTables_paginate, .paginate_button"
                                )
                                if pagination:
                                    table_wrappers.append(parent)
                            except Exception:
                                pass
                    except Exception:
                        pass

            if len(table_wrappers) < 2:
                print(f"    Warning: Found {len(table_wrappers)} table(s), expected 2")

            game_schedule_df = None
            league_table_df = None

            if len(table_wrappers) >= 1:
                game_schedule_df = extract_table_from_wrapper(driver, table_wrappers[0], 0, "game schedule")

            if len(table_wrappers) >= 2:
                league_table_df = extract_table_from_wrapper(driver, table_wrappers[1], 1, "league table")

            if driver:
                driver.quit()
            return (game_schedule_df, league_table_df)

        except Exception as e:
            last_error = e
            if driver:
                try:
                    driver.quit()
                except Exception:
                    pass
            if attempt < EXTRACT_TABLES_MAX_RETRIES - 1:
                print(f"  Error (will retry): {e}")
                time.sleep(EXTRACT_TABLES_RETRY_DELAY_SEC)
            else:
                print(f"  Error extracting tables after {EXTRACT_TABLES_MAX_RETRIES} attempts: {e}", file=sys.stderr)
                return (None, None)


def display_tables_pandas(tables: List[pd.DataFrame]):
    """Display tables extracted with pandas."""
    print(f"\nFound {len(tables)} table(s):\n")
    print("=" * 80)
    
    for idx, df in enumerate(tables, 1):
        print(f"\nTable {idx}:")
        print("-" * 80)
        
        # Calculate proper column widths for alignment
        col_widths = {}
        for col in df.columns:
            header_len = len(str(col))
            if len(df) > 0:
                data_max_len = df[col].astype(str).apply(lambda x: len(x.encode('utf-8'))).max()
                max_len = max(header_len, data_max_len)
            else:
                max_len = header_len
            col_widths[col] = max(max_len + 2, 8)
        
        # Format header
        header_parts = []
        for col in df.columns:
            width = col_widths[col]
            header_parts.append(str(col).ljust(width))
        print(' '.join(header_parts))
        print('-' * sum(col_widths.values()) + '-' * (len(df.columns) - 1))
        
        # Format rows
        for _, row in df.iterrows():
            row_parts = []
            for col in df.columns:
                width = col_widths[col]
                value = str(row[col])
                row_parts.append(value.ljust(width))
            print(' '.join(row_parts))
        
        print("-" * 80)


# Row highlight rules for HTML tables: (class_name, list of substrings to match in row text, case-insensitive for Latin)
HTML_ROW_HIGHLIGHTS = [
    ("highlight-yellow", ["mobileye c", "מובילאיי ג"]),
    ("highlight-pink", ["mobileye b", "mobileye a", "מובילאיי ב", "מובילאיי א", "מובילאיי"]),
    ("highlight-lightblue", ["biet halochem b", "bank leumi", "בית הלוחם ב", "בנק לאומי"]),
]


def _row_highlight_class(row_text: str) -> str:
    """Return CSS class for row based on content, or empty string."""
    lower = row_text.lower()
    for class_name, substrings in HTML_ROW_HIGHLIGHTS:
        if any(s.lower() in lower for s in substrings):
            return class_name
    return ""


def tables_to_html_fragment(
    tables: List[pd.DataFrame],
    titles: Optional[List[str]] = None,
) -> str:
    """Return HTML fragment for tables (with optional h2 titles). For use in web app."""
    if not tables:
        return ""
    if titles is None:
        titles = [""] * len(tables)
    parts = []
    for df, title in zip(tables, titles):
        if title:
            parts.append(f"<h3>{html_module.escape(title)}</h3>\n")
        parts.append(_dataframe_to_html_with_highlights(df))
        parts.append("\n")
    return "".join(parts)


def _dataframe_to_html_with_highlights(df: pd.DataFrame) -> str:
    """Build table HTML with row highlighting based on team/game names."""
    parts = ['<table border="0" class="dataframe">\n<thead>\n<tr>']
    for col in df.columns:
        parts.append(f"<th>{html_module.escape(str(col))}</th>")
    parts.append("</tr>\n</thead>\n<tbody>\n")
    for _, row in df.iterrows():
        row_text = " ".join(str(row[c]) for c in df.columns)
        cls = _row_highlight_class(row_text)
        if cls:
            parts.append(f'<tr class="{cls}">')
        else:
            parts.append("<tr>")
        for c in df.columns:
            val = row[c]
            cell = "" if pd.isna(val) else str(val)
            parts.append(f"<td>{html_module.escape(cell)}</td>")
        parts.append("</tr>\n")
    parts.append("</tbody>\n</table>")
    return "".join(parts)


def display_tables_html(
    tables: List[pd.DataFrame],
    titles: List[str],
    page_title: str,
    output_dir: str = ".",
    output_filename: Optional[str] = None,
) -> Optional[str]:
    """
    Render tables as HTML and open in browser. Uses RTL for Hebrew.
    Highlights rows: yellow (Mobileye C), pink (Mobileye B/A), light blue (Beit Halochem B, Bank Leumi).
    If output_filename is set, write to that path (overwrite); otherwise use a temp file.
    Returns path to the generated HTML file, or None on error.
    """
    if not tables or len(tables) != len(titles):
        return None
    html_parts = [
        """<!DOCTYPE html>
<html dir="rtl" lang="he">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{page_title}</title>
<style>
body {{ font-family: Arial, sans-serif; margin: 20px; background: #f5f5f5; }}
h1 {{ color: #333; border-bottom: 2px solid #333; padding-bottom: 8px; }}
h2 {{ color: #555; margin-top: 24px; }}
table {{ border-collapse: collapse; width: 100%; margin: 16px 0; background: white; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }}
th, td {{ border: 1px solid #ddd; padding: 10px 12px; text-align: right; }}
th {{ background: #333; color: white; font-weight: bold; }}
tr:nth-child(even) {{ background: #f9f9f9; }}
tr:hover {{ background: #f0f0f0; }}
tr.highlight-yellow {{ background: #ffff99 !important; }}
tr.highlight-yellow:hover {{ background: #ffff66 !important; }}
tr.highlight-pink {{ background: #ffb6c1 !important; }}
tr.highlight-pink:hover {{ background: #ff9aab !important; }}
tr.highlight-lightblue {{ background: #add8e6 !important; }}
tr.highlight-lightblue:hover {{ background: #87ceeb !important; }}
</style>
</head>
<body>
<h1>{page_title}</h1>
""".format(
            page_title=page_title
        )
    ]
    for df, title in zip(tables, titles):
        html_parts.append(f"<h2>{title}</h2>\n")
        html_parts.append(_dataframe_to_html_with_highlights(df))
        html_parts.append("\n")
    html_parts.append("</body>\n</html>")
    html_str = "".join(html_parts)
    try:
        if output_filename:
            path = os.path.join(output_dir, output_filename)
            with open(path, "w", encoding="utf-8") as f:
                f.write(html_str)
        else:
            fd, path = tempfile.mkstemp(suffix=".html", prefix="bb_tables_", dir=output_dir, text=True)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(html_str)
        webbrowser.open("file://" + os.path.abspath(path))
        print(f"  Opened table in browser: {path}")
        return path
    except Exception as e:
        print(f"  Error writing HTML: {e}", file=sys.stderr)
        return None


def parse_game_date(date_str: str) -> Optional[datetime]:
    """
    Parse date string from game schedule.
    Handles formats like: DD/MM/YYYY, Hebrew day names, etc.
    Returns datetime normalized to midnight for date comparison.
    """
    if not date_str or pd.isna(date_str):
        return None
    
    date_str = str(date_str).strip()
    
    # Try DD/MM/YYYY format
    date_patterns = [
        r'(\d{1,2})/(\d{1,2})/(\d{4})',  # DD/MM/YYYY
        r'(\d{1,2})-(\d{1,2})-(\d{4})',  # DD-MM-YYYY
        r'(\d{4})-(\d{1,2})-(\d{1,2})',  # YYYY-MM-DD
    ]
    
    for pattern in date_patterns:
        match = re.search(pattern, date_str)
        if match:
            try:
                if 'YYYY-MM-DD' in pattern:
                    year, month, day = match.groups()
                else:
                    day, month, year = match.groups()
                # Normalize to midnight for date comparison
                return datetime(int(year), int(month), int(day)).replace(hour=0, minute=0, second=0, microsecond=0)
            except:
                continue
    
    # Try to find Hebrew day name and calculate date
    for hebrew_day, day_offset in HEBREW_DAYS.items():
        if hebrew_day in date_str:
            # Calculate date based on current week
            today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            # Get this week's Sunday
            days_since_sunday = (today.weekday() + 1) % 7
            this_sunday = today - timedelta(days=days_since_sunday)
            target_date = this_sunday + timedelta(days=day_offset)
            # Normalize to midnight for date comparison
            return target_date.replace(hour=0, minute=0, second=0, microsecond=0)
    
    return None


def get_current_week_range() -> Tuple[datetime, datetime]:
    """Get the current week's Sunday and Wednesday dates."""
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    # weekday(): Monday=0, ..., Sunday=6
    days_since_sunday = (today.weekday() + 1) % 7
    this_sunday = today - timedelta(days=days_since_sunday)
    this_wednesday = this_sunday + timedelta(days=3)
    this_sunday = this_sunday.replace(hour=0, minute=0, second=0, microsecond=0)
    this_wednesday = this_wednesday.replace(hour=23, minute=59, second=59, microsecond=999999)
    return this_sunday, this_wednesday


def get_next_week_range() -> Tuple[datetime, datetime]:
    """Get next week's Sunday and Wednesday dates."""
    this_sunday, this_wednesday = get_current_week_range()
    next_sunday = this_sunday + timedelta(days=7)
    next_wednesday = this_wednesday + timedelta(days=7)
    return next_sunday, next_wednesday


def extract_time_from_string(time_str: str) -> Optional[datetime]:
    """Extract time from string (e.g., '20:00', '8:00 PM')."""
    if not time_str or pd.isna(time_str):
        return None
    
    time_str = str(time_str).strip()
    
    # Try HH:MM format
    time_pattern = r'(\d{1,2}):(\d{2})'
    match = re.search(time_pattern, time_str)
    if match:
        try:
            hour = int(match.group(1))
            minute = int(match.group(2))
            return datetime(1900, 1, 1, hour, minute)
        except:
            pass
    
    return None


def extract_games_for_week_range(
    game_schedules: Dict[str, pd.DataFrame],
    sunday: datetime,
    wednesday: datetime,
    week_label: str,
) -> Optional[pd.DataFrame]:
    """
    Extract games from a given week (Sunday to Wednesday) from all game schedules.
    Returns a single combined DataFrame with all games from all leagues, sorted by day, venue, time.
    week_label is used in log messages (e.g. "current week", "next week").
    """
    all_filtered_rows = []
    date_col = "תאריך"
    time_col = "שעה"
    venue_col = "מקום"

    print(f"\nExtracting games from {week_label}: {sunday.strftime('%Y-%m-%d')} (Sunday) to {wednesday.strftime('%Y-%m-%d')} (Wednesday)")

    for league_name, df in game_schedules.items():
        if df is None or len(df) == 0:
            continue
        if date_col not in df.columns:
            print(f"  Warning: Date column '{date_col}' not found for '{league_name}', skipping")
            continue
        for idx, row in df.iterrows():
            date_val = row[date_col]
            game_date = parse_game_date(str(date_val) if date_val is not None else "")
            if game_date is not None:
                game_date_normalized = game_date.replace(hour=0, minute=0, second=0, microsecond=0)
                if sunday <= game_date_normalized <= wednesday:
                    row_dict = row.to_dict()
                    row_dict[COL_LIGA] = league_name
                    all_filtered_rows.append(row_dict)
        league_count = len([r for r in all_filtered_rows if r.get(COL_LIGA) == league_name])
        if league_count > 0:
            print(f"  {league_name}: {league_count} game(s) in {week_label}")
        else:
            print(f"  {league_name}: No games in {week_label}")

    if not all_filtered_rows:
        return None

    combined_df = pd.DataFrame(all_filtered_rows)
    if date_col not in combined_df.columns:
        print(f"  Warning: Date column '{date_col}' not found in combined DataFrame")
        return combined_df

    combined_df["_parsed_date"] = combined_df[date_col].apply(
        lambda x: parse_game_date(str(x) if x is not None else "")
    )
    if time_col in combined_df.columns:
        combined_df["_parsed_time"] = combined_df[time_col].apply(
            lambda x: extract_time_from_string(str(x) if x is not None else "")
        )
    else:
        combined_df["_parsed_time"] = None
    combined_df = combined_df[combined_df["_parsed_date"].notna()]
    combined_df = combined_df[
        (combined_df["_parsed_date"] >= sunday) & (combined_df["_parsed_date"] <= wednesday)
    ]
    sort_columns = ["_parsed_date"]
    if venue_col in combined_df.columns:
        sort_columns.append(venue_col)
    if time_col in combined_df.columns:
        sort_columns.append("_parsed_time")
    combined_df = combined_df.sort_values(by=sort_columns, na_position="last")
    combined_df = combined_df.drop(columns=["_parsed_date", "_parsed_time"], errors="ignore")
    return combined_df


def extract_current_week_games(game_schedules: Dict[str, pd.DataFrame]) -> Optional[pd.DataFrame]:
    """Extract games from current week (Sunday to Wednesday)."""
    sunday, wednesday = get_current_week_range()
    return extract_games_for_week_range(game_schedules, sunday, wednesday, "current week")


def extract_next_week_games(game_schedules: Dict[str, pd.DataFrame]) -> Optional[pd.DataFrame]:
    """Extract games from next week (Sunday to Wednesday)."""
    sunday, wednesday = get_next_week_range()
    return extract_games_for_week_range(game_schedules, sunday, wednesday, "next week")


def save_tables_to_csv(
    game_schedules: Dict[str, pd.DataFrame],
    league_tables: Dict[str, pd.DataFrame],
    current_week_games: Optional[pd.DataFrame] = None,
    next_week_games: Optional[pd.DataFrame] = None,
    output_dir: str = ".",
):
    """Save tables to CSV files."""
    def sanitize_filename(name: str) -> str:
        name = re.sub(r'[<>:"/\\|?*]', '_', name)
        name = re.sub(r'\s+', '_', name)
        return name[:100]

    for name, df in game_schedules.items():
        if df is not None:
            safe_name = sanitize_filename(name)
            filename = os.path.join(output_dir, f"game_schedule_{safe_name}.csv")
            df.to_csv(filename, index=False, encoding='utf-8-sig')
            print(f"  Saved game schedule for '{name}' to {filename}")
    for name, df in league_tables.items():
        if df is not None:
            safe_name = sanitize_filename(name)
            filename = os.path.join(output_dir, f"league_table_{safe_name}.csv")
            df.to_csv(filename, index=False, encoding='utf-8-sig')
            print(f"  Saved league table for '{name}' to {filename}")
    if current_week_games is not None and len(current_week_games) > 0:
        filename = os.path.join(output_dir, "current_week_all_games.csv")
        current_week_games.to_csv(filename, index=False, encoding='utf-8-sig')
        print(f"  Saved current week games (all leagues combined) to {filename}")
    if next_week_games is not None and len(next_week_games) > 0:
        filename = os.path.join(output_dir, "next_week_all_games.csv")
        next_week_games.to_csv(filename, index=False, encoding='utf-8-sig')
        print(f"  Saved next week games (all leagues combined) to {filename}")


def load_tables_from_csv(
    input_dir: str = ".",
    quiet: bool = False,
) -> Tuple[Dict[str, pd.DataFrame], Dict[str, pd.DataFrame], Optional[pd.DataFrame], Optional[pd.DataFrame], List[Tuple[str, str]]]:
    """Load tables from CSV files in the specified directory.
    Returns (game_schedules, league_tables, current_week_games, next_week_games, failed_loads).
    failed_loads is a list of (filename, error_message) for files that failed to load.
    If quiet=True, do not print load messages.
    """
    import glob

    game_schedules = {}
    league_tables = {}
    current_week_games = None
    next_week_games = None
    failed_loads: List[Tuple[str, str]] = []
    
    def log(msg: str) -> None:
        if not quiet:
            print(msg)
    
    game_schedule_files = glob.glob(os.path.join(input_dir, "game_schedule_*.csv"))
    for filename in game_schedule_files:
        try:
            df = pd.read_csv(filename, encoding='utf-8-sig')
            basename = os.path.basename(filename)
            league_name = basename.replace("game_schedule_", "").replace(".csv", "")
            game_schedules[league_name] = df
            log(f"  Loaded game schedule: {league_name} ({len(df)} rows)")
        except Exception as e:
            failed_loads.append((filename, str(e)))
            log(f"  Error loading {filename}: {e}")
    
    league_table_files = glob.glob(os.path.join(input_dir, "league_table_*.csv"))
    for filename in league_table_files:
        try:
            df = pd.read_csv(filename, encoding='utf-8-sig')
            basename = os.path.basename(filename)
            league_name = basename.replace("league_table_", "").replace(".csv", "")
            league_tables[league_name] = df
            log(f"  Loaded league table: {league_name} ({len(df)} rows)")
        except Exception as e:
            failed_loads.append((filename, str(e)))
            log(f"  Error loading {filename}: {e}")
    
    current_week_file = os.path.join(input_dir, "current_week_all_games.csv")
    if os.path.exists(current_week_file):
        try:
            current_week_games = pd.read_csv(current_week_file, encoding='utf-8-sig')
            if 'League' in current_week_games.columns:
                current_week_games = current_week_games.rename(columns={'League': COL_LIGA})
            log(f"  Loaded current week games: {len(current_week_games)} rows")
        except Exception as e:
            failed_loads.append((current_week_file, str(e)))
            log(f"  Error loading {current_week_file}: {e}")

    next_week_file = os.path.join(input_dir, "next_week_all_games.csv")
    if os.path.exists(next_week_file):
        try:
            next_week_games = pd.read_csv(next_week_file, encoding='utf-8-sig')
            if 'League' in next_week_games.columns:
                next_week_games = next_week_games.rename(columns={'League': COL_LIGA})
            log(f"  Loaded next week games: {len(next_week_games)} rows")
        except Exception as e:
            failed_loads.append((next_week_file, str(e)))
            log(f"  Error loading {next_week_file}: {e}")

    return game_schedules, league_tables, current_week_games, next_week_games, failed_loads


def reload_failed_leagues(
    links: Dict[str, str],
    failed_names: List[str],
    game_schedules: Dict[str, pd.DataFrame],
    league_tables: Dict[str, pd.DataFrame],
) -> Tuple[Dict[str, pd.DataFrame], Dict[str, pd.DataFrame]]:
    """Re-scrape leagues that failed to load. Returns updated game_schedules and league_tables."""
    for name in failed_names:
        if name not in links:
            continue
        url = links[name]
        print(f"\nReloading: {name}")
        schedule_df, standings_df = extract_tables_from_url(url)
        if schedule_df is not None:
            game_schedules[name] = schedule_df
            print(f"  Loaded game schedule: {name}")
        if standings_df is not None:
            league_tables[name] = standings_df
            print(f"  Loaded league table: {name}")
    return game_schedules, league_tables


def _normalize_cell_for_diff_key(val) -> str:
    """Normalize a cell value for row-key comparison so 0 and 0.0, 20 and 20.0, numpy.int64 match."""
    if pd.isna(val) or val == "":
        return ""
    # Try numeric path first (handles int, float, numpy.int64, numpy.float64, and numeric strings)
    try:
        f = float(val)
        if f == int(f):
            return str(int(f))
        return str(f)
    except (ValueError, TypeError):
        pass
    return str(val).strip()


def _diff_two_dfs(new_df: pd.DataFrame, old_df: Optional[pd.DataFrame]) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Return (rows only in new, rows only in old) using all columns for matching.
    Normalizes numeric cells so 0 vs 0.0 and 20 vs 20.0 compare equal."""
    if old_df is None or len(old_df) == 0:
        return (new_df.copy() if new_df is not None else pd.DataFrame(), pd.DataFrame())
    if new_df is None or len(new_df) == 0:
        return (pd.DataFrame(), old_df.copy())
    common = [c for c in new_df.columns if c in old_df.columns]
    if not common:
        return (new_df.copy(), old_df.copy())

    def row_to_key(ser):
        return tuple(_normalize_cell_for_diff_key(ser[c]) for c in common)

    new_keys = new_df[common].apply(row_to_key, axis=1)
    old_keys = old_df[common].apply(row_to_key, axis=1)
    old_keys_set = set(old_keys)
    new_keys_set = set(new_keys)
    added_mask = ~new_keys.isin(old_keys_set)
    removed_mask = ~old_keys.isin(new_keys_set)
    return (new_df[added_mask].copy(), old_df[removed_mask].copy())


def _normalize_league_key_for_match(key: str) -> str:
    """Normalize league key so scraped names (spaces) match CSV-loaded names (underscores)."""
    return key.replace(" ", "_").replace("׳", "").strip()


def compute_table_diffs(
    new_schedules: Dict[str, pd.DataFrame],
    new_league_tables: Dict[str, pd.DataFrame],
    output_dir: str = ".",
) -> Tuple[List[Tuple[str, pd.DataFrame, pd.DataFrame]], List[Tuple[str, pd.DataFrame, pd.DataFrame]]]:
    """
    Compare in-memory tables with saved CSV. Returns (schedule_diffs, league_diffs).
    Each diff is (league_name, added_rows_df, removed_rows_df).
    Matches leagues by normalized key so "כדורסל דרג ג'" (scraped) matches "כדורסל_דרג_ג'" (from CSV filename).
    """
    saved_schedules, saved_tables, _, _, _ = load_tables_from_csv(output_dir, quiet=True)
    saved_schedules_by_norm = {_normalize_league_key_for_match(k): (k, v) for k, v in saved_schedules.items()}
    saved_tables_by_norm = {_normalize_league_key_for_match(k): (k, v) for k, v in saved_tables.items()}

    schedule_diffs: List[Tuple[str, pd.DataFrame, pd.DataFrame]] = []
    league_diffs: List[Tuple[str, pd.DataFrame, pd.DataFrame]] = []
    for name, new_df in new_schedules.items():
        norm = _normalize_league_key_for_match(name)
        saved_key, saved_df = saved_schedules_by_norm.get(norm, (None, None))
        add, rem = _diff_two_dfs(new_df, saved_df)
        if len(add) > 0 or len(rem) > 0:
            schedule_diffs.append((name, add, rem))
    for name, new_df in new_league_tables.items():
        norm = _normalize_league_key_for_match(name)
        saved_key, saved_df = saved_tables_by_norm.get(norm, (None, None))
        add, rem = _diff_two_dfs(new_df, saved_df)
        if len(add) > 0 or len(rem) > 0:
            league_diffs.append((name, add, rem))
    return schedule_diffs, league_diffs


def display_diffs(
    schedule_diffs: List[Tuple[str, pd.DataFrame, pd.DataFrame]],
    league_diffs: List[Tuple[str, pd.DataFrame, pd.DataFrame]],
    display_html: bool = True,
    output_dir: str = ".",
) -> None:
    """Print and optionally open HTML for table diffs."""
    if not schedule_diffs and not league_diffs:
        print("No differences between new and saved tables.")
        return
    all_tables: List[pd.DataFrame] = []
    all_titles: List[str] = []
    for name, added, removed in schedule_diffs:
        if len(added) > 0:
            t = added.copy()
            t["הבדל"] = "נוסף"
            all_tables.append(t)
            all_titles.append(f"{name} – שורות חדשות")
        if len(removed) > 0:
            t = removed.copy()
            t["הבדל"] = "הוסר"
            all_tables.append(t)
            all_titles.append(f"{name} – שורות שהוסרו")
    for name, added, removed in league_diffs:
        if len(added) > 0:
            t = added.copy()
            t["הבדל"] = "נוסף"
            all_tables.append(t)
            all_titles.append(f"{name} (דרוג) – שורות חדשות")
        if len(removed) > 0:
            t = removed.copy()
            t["הבדל"] = "הוסר"
            all_tables.append(t)
            all_titles.append(f"{name} (דרוג) – שורות שהוסרו")
    print("\n--- הבדלים בין טבלאות חדשות לשמורות ---")
    for name, added, removed in schedule_diffs:
        print(f"\n{name} (תכנית): +{len(added)} שורות חדשות, -{len(removed)} שורות שהוסרו")
    for name, added, removed in league_diffs:
        print(f"\n{name} (דרוג): +{len(added)} שורות חדשות, -{len(removed)} שורות שהוסרו")
    if display_html and all_tables:
        display_tables_html(all_tables, all_titles, "הבדלים בין טבלאות חדשות לשמורות", output_dir)


def process_league_links(
    links: Dict[str, str],
    selected_links: Optional[List[Tuple[str, str]]] = None,
) -> Tuple[Dict[str, pd.DataFrame], Dict[str, pd.DataFrame]]:
    """
    Scrape tables for the given league links.
    If selected_links is None, process all links; otherwise process only selected_links.
    Returns (game_schedules, league_tables).
    """
    to_process = selected_links if selected_links is not None else list(links.items())
    game_schedules: Dict[str, pd.DataFrame] = {}
    league_tables: Dict[str, pd.DataFrame] = {}
    for link_text, link_url in to_process:
        print(f"\nProcessing: {link_text}")
        schedule_df, standings_df = extract_tables_from_url(link_url)
        if schedule_df is not None:
            game_schedules[link_text] = schedule_df
        if standings_df is not None:
            league_tables[link_text] = standings_df
    return game_schedules, league_tables


def process_single_url(url: str, label: str) -> Tuple[Dict[str, pd.DataFrame], Dict[str, pd.DataFrame]]:
    """Scrape a single URL and return (game_schedules, league_tables) with one entry each, keyed by label."""
    print(f"\nProcessing URL: {url}")
    schedule_df, standings_df = extract_tables_from_url(url)
    game_schedules: Dict[str, pd.DataFrame] = {}
    league_tables: Dict[str, pd.DataFrame] = {}
    if schedule_df is not None:
        game_schedules[label] = schedule_df
    if standings_df is not None:
        league_tables[label] = standings_df
    return game_schedules, league_tables


def print_extraction_summary(
    game_schedules: Dict[str, pd.DataFrame],
    league_tables: Dict[str, pd.DataFrame],
) -> None:
    """Print the extraction summary block."""
    print("\n" + "=" * 80)
    print("EXTRACTION SUMMARY")
    print("=" * 80)
    if game_schedules:
        print(f"\nGame Schedules: {len(game_schedules)} table(s)")
        for name, df in game_schedules.items():
            if df is not None:
                print(f"  - {name}: {len(df)} rows, {len(df.columns)} columns")
    if league_tables:
        print(f"\nLeague Tables: {len(league_tables)} table(s)")
        for name, df in league_tables.items():
            if df is not None:
                print(f"  - {name}: {len(df)} rows, {len(df.columns)} columns")


def interact_display_and_save(
    game_schedules: Dict[str, pd.DataFrame],
    league_tables: Dict[str, pd.DataFrame],
    current_week_games: Optional[pd.DataFrame],
    next_week_games: Optional[pd.DataFrame],
    last_links: Dict[str, str],
    last_failed: List[str],
) -> Tuple[Optional[pd.DataFrame], Optional[pd.DataFrame]]:
    """Handle reload prompt, display current/next week, display all tables, save prompt. Returns (current_week_games, next_week_games) possibly updated after reload."""
    if current_week_games is not None and len(current_week_games) > 0:
        print(f"\nCurrent Week Games: {len(current_week_games)} total game(s) from all leagues")
    if next_week_games is not None and len(next_week_games) > 0:
        print(f"Next Week Games: {len(next_week_games)} total game(s) from all leagues")

    if last_failed and last_links:
        try:
            reload_choice = input("\nReload leagues that failed to load? (y/n): ").strip().lower()
            if reload_choice == "y":
                reload_failed_leagues(last_links, last_failed, game_schedules, league_tables)
                last_failed[:] = [n for n in last_failed if n not in game_schedules or n not in league_tables]
                if not last_failed:
                    print("All leagues loaded successfully.")
                if game_schedules:
                    if current_week_games is None:
                        current_week_games = extract_current_week_games(game_schedules)
                    if next_week_games is None:
                        next_week_games = extract_next_week_games(game_schedules)
        except EOFError:
            pass

    if current_week_games is not None and len(current_week_games) > 0:
        try:
            current_week_choice = input("\nDisplay current week games? (y/n): ").strip().lower()
            if current_week_choice == "y":
                display_mode = input(
                    "Display as: (1) Terminal  (2) HTML in browser  (3) Both [default: 3]: "
                ).strip() or "3"
                if display_mode in ("1", "3"):
                    print("\n" + "=" * 80)
                    print("CURRENT WEEK GAMES (Sunday - Wednesday) - All Leagues Combined")
                    print("=" * 80)
                    display_tables_pandas([current_week_games])
                if display_mode in ("2", "3"):
                    display_tables_html(
                        [current_week_games],
                        ["משחקי השבוע"],
                        "משחקי השבוע הנוכחי",
                        ".",
                        output_filename="current_week_games.html",
                    )
        except EOFError:
            pass

    if next_week_games is not None and len(next_week_games) > 0:
        try:
            next_week_choice = input("\nDisplay next week games? (y/n): ").strip().lower()
            if next_week_choice == "y":
                display_mode = input(
                    "Display as: (1) Terminal  (2) HTML in browser  (3) Both [default: 3]: "
                ).strip() or "3"
                if display_mode in ("1", "3"):
                    print("\n" + "=" * 80)
                    print("NEXT WEEK GAMES (Sunday - Wednesday) - All Leagues Combined")
                    print("=" * 80)
                    display_tables_pandas([next_week_games])
                if display_mode in ("2", "3"):
                    display_tables_html(
                        [next_week_games],
                        ["משחקי השבוע הבא"],
                        "משחקי השבוע הבא",
                        ".",
                        output_filename="next_week_games.html",
                    )
        except EOFError:
            pass

    try:
        display_choice = input("\nDisplay all game schedules and league tables? (y/n): ").strip().lower()
        if display_choice == "y":
            display_mode = input(
                "Display as: (1) Terminal  (2) HTML in browser  (3) Both [default: 3]: "
            ).strip() or "3"
            if game_schedules:
                sched_dfs = [df for _, df in game_schedules.items() if df is not None]
                sched_titles = [name for name, df in game_schedules.items() if df is not None]
                if display_mode in ("1", "3"):
                    print("\n" + "=" * 80)
                    print("GAME SCHEDULES (All Games)")
                    print("=" * 80)
                    for name, df in game_schedules.items():
                        if df is not None:
                            print(f"\n{name}:")
                            display_tables_pandas([df])
                if display_mode in ("2", "3") and sched_dfs:
                    display_tables_html(sched_dfs, sched_titles, "תכנית משחקים", ".")
            if league_tables:
                table_dfs = [df for _, df in league_tables.items() if df is not None]
                table_titles = [name for name, df in league_tables.items() if df is not None]
                if display_mode in ("1", "3"):
                    print("\n" + "=" * 80)
                    print("LEAGUE TABLES")
                    print("=" * 80)
                    for name, df in league_tables.items():
                        if df is not None:
                            print(f"\n{name}:")
                            display_tables_pandas([df])
                if display_mode in ("2", "3") and table_dfs:
                    display_tables_html(table_dfs, table_titles, "דרוג ליגות", ".")
    except EOFError:
        pass

    try:
        save_choice = input("\nSave tables to CSV files? (y/n): ").strip().lower()
        if save_choice == "y":
            save_tables_to_csv(game_schedules, league_tables, current_week_games, next_week_games)
    except EOFError:
        print("\n(Skipping CSV save prompt in non-interactive mode)")
    return current_week_games, next_week_games


def main():
    index_url = "https://amuta-sport.org.il/?page_id=625"
    
    print("=" * 80)
    print("Amuta Sport Table Scraper")
    print("=" * 80)
    
    # Ask user what they want to do (or take from command line)
    print("\nOptions:")
    print("1. Discover and process all leagues from index page")
    print("2. Process specific league(s) from index page")
    print("3. Process a specific URL")
    print("4. Process the original URL (page_id=1157)")
    print("5. Load tables from saved CSV files")

    if len(sys.argv) >= 2 and sys.argv[1].strip() in ("1", "2", "3", "4", "5"):
        choice = sys.argv[1].strip()
        print(f"\nUsing choice from command line: {choice}")
    else:
        try:
            choice = input("\nEnter your choice (1-5): ").strip()
        except EOFError:
            choice = "1"
            print("(Using default: discover all leagues)")
    
    game_schedules: Dict[str, pd.DataFrame] = {}
    league_tables: Dict[str, pd.DataFrame] = {}
    current_week_games: Optional[pd.DataFrame] = None
    next_week_games: Optional[pd.DataFrame] = None
    last_links: Dict[str, str] = {}
    last_failed: List[str] = []
    
    if choice == "1":
        links = discover_league_links(index_url)
        if not links:
            print("No links found.")
            return
        last_links = links
        print(f"\nProcessing {len(links)} league(s)...")
        game_schedules, league_tables = process_league_links(links)
        last_failed = [name for name in links if name not in game_schedules or name not in league_tables]
        if last_failed:
            print(f"\nLeagues that failed or partially failed: {', '.join(last_failed)}.")

    elif choice == "2":
        links = discover_league_links(index_url)
        if not links:
            print("No links found.")
            return
        print("\nAvailable leagues:")
        link_list = list(links.items())
        for i, (link_text, link_url) in enumerate(link_list, 1):
            print(f"  {i}. {link_text} ({translate_hebrew_to_english(link_text)})")
        try:
            selection = input("\nEnter league numbers (comma-separated) or 'all': ").strip().lower()
        except EOFError:
            selection = "all"
            print("(Using default: all)")
        if selection == "all":
            selected_links = link_list
        else:
            try:
                indices = [int(x.strip()) - 1 for x in selection.split(",")]
                selected_links = [link_list[i] for i in indices if 0 <= i < len(link_list)]
            except (ValueError, IndexError):
                print("Invalid selection.")
                return
        last_links = links
        print(f"\nProcessing {len(selected_links)} league(s)...")
        game_schedules, league_tables = process_league_links(links, selected_links)
        last_failed = [name for name, _ in selected_links if name not in game_schedules or name not in league_tables]
        if last_failed:
            print(f"\nLeagues that failed or partially failed: {', '.join(last_failed)}.")

    elif choice == "3":
        try:
            url = input("Enter URL: ").strip()
        except EOFError:
            print("No URL provided.")
            return
        sched, league = process_single_url(url, "Custom URL")
        game_schedules.update(sched)
        league_tables.update(league)

    elif choice == "4":
        sched, league = process_single_url("https://amuta-sport.org.il/?page_id=1157", "כדורסל_דרג_ג")
        game_schedules.update(sched)
        league_tables.update(league)
    
    elif choice == "5":
        # Load from CSV files
        print("\nLoading tables from CSV files...")
        game_schedules, league_tables, current_week_games, next_week_games, failed_loads = load_tables_from_csv()
        if not game_schedules and not league_tables and current_week_games is None:
            print("No CSV files found in current directory.")
            return
        if failed_loads:
            print(f"\n{len(failed_loads)} file(s) failed to load. Re-run option 1 or 2; you will be prompted to reload failed leagues.")
    
    else:
        print("Invalid choice.")
        return
    
    if game_schedules or league_tables:
        print_extraction_summary(game_schedules, league_tables)
        if choice in ("1", "2", "3", "4"):
            try:
                diff_choice = input("\nDisplay diffs vs saved tables? (y/n): ").strip().lower()
                if diff_choice == "y":
                    sched_diffs, league_diffs = compute_table_diffs(game_schedules, league_tables, ".")
                    display_diffs(sched_diffs, league_diffs, display_html=True, output_dir=".")
            except EOFError:
                pass
        if current_week_games is None and game_schedules:
            current_week_games = extract_current_week_games(game_schedules)
        if next_week_games is None and game_schedules:
            next_week_games = extract_next_week_games(game_schedules)
        updated_current, updated_next = interact_display_and_save(
            game_schedules, league_tables, current_week_games, next_week_games, last_links, last_failed
        )
        if updated_current is not None:
            current_week_games = updated_current
        if updated_next is not None:
            next_week_games = updated_next
    else:
        print("No tables extracted.")


if __name__ == "__main__":
    main()
