#!/usr/bin/env python3
"""
Script to read and extract tables from https://amuta-sport.org.il/?page_id=1157
"""

import requests
import pandas as pd
from bs4 import BeautifulSoup
import sys
import time
import logging
from typing import List, Dict
from io import StringIO

# Suppress Selenium logging
logging.getLogger('selenium').setLevel(logging.WARNING)
logging.getLogger('urllib3').setLevel(logging.WARNING)

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC


def fetch_page(url: str, use_selenium: bool = False) -> str:
    """Fetch HTML content from the URL."""
    if use_selenium:
        return fetch_page_selenium(url)
    
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        response = requests.get(url, headers=headers, timeout=30)
        response.raise_for_status()
        response.encoding = 'utf-8'  # Ensure proper encoding for Hebrew text
        return response.text
    except requests.RequestException as e:
        print(f"Error fetching page: {e}", file=sys.stderr)
        sys.exit(1)


def extract_tables_with_selenium(url: str) -> List[pd.DataFrame]:
    """Extract all tables from all pages using Selenium to handle DataTables pagination."""
    options = Options()
    options.add_argument('--headless')
    options.add_argument('--no-sandbox')
    options.add_argument('--disable-dev-shm-usage')
    options.add_argument('--disable-gpu')
    options.add_argument('--window-size=1920,1080')
    options.add_argument('user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36')
    options.add_experimental_option('excludeSwitches', ['enable-logging'])
    options.add_experimental_option('useAutomationExtension', False)
    
    driver = None
    all_tables = []
    
    try:
        driver = webdriver.Chrome(options=options)
        print("Loading page with Selenium (this may take a moment)...")
        driver.get(url)
        
        # Wait for tables to load
        wait = WebDriverWait(driver, 15)
        wait.until(EC.presence_of_element_located((By.TAG_NAME, "table")))
        
        # Wait for DataTables to initialize
        print("Waiting for DataTables to initialize...")
        time.sleep(3)
        
        # Debug: Check what tables exist
        page_tables = driver.find_elements(By.TAG_NAME, "table")
        print(f"Found {len(page_tables)} table(s) on page")
        
        # Debug: Check page source for DataTables
        page_source = driver.page_source
        if 'dataTables_wrapper' in page_source or 'DataTable' in page_source:
            print("DataTables detected in page source")
        else:
            print("Warning: DataTables not found in page source")
        
        # Find all DataTables wrappers - be more specific
        table_wrappers = driver.find_elements(By.CSS_SELECTOR, "div.dataTables_wrapper")
        
        # Filter to only those that contain a table and have pagination
        valid_wrappers = []
        for wrapper in table_wrappers:
            try:
                table = wrapper.find_element(By.TAG_NAME, "table")
                # Also check if it has pagination (to ensure it's a real DataTable)
                pagination = wrapper.find_elements(By.CSS_SELECTOR, ".dataTables_paginate, .paginate_button")
                if table and pagination:
                    valid_wrappers.append(wrapper)
            except:
                pass
        
        table_wrappers = valid_wrappers
        
        if not table_wrappers:
            print("No DataTables wrappers found, trying to find tables and their parents...")
            # Find tables and use their parent divs as wrappers
            for table in page_tables:
                try:
                    parent = table.find_element(By.XPATH, "./..")
                    if parent and parent.tag_name == 'div':
                        # Check if parent has pagination
                        try:
                            pagination = parent.find_elements(By.CSS_SELECTOR, ".dataTables_paginate, .paginate_button")
                            if pagination:
                                table_wrappers.append(parent)
                        except:
                            pass
                except:
                    pass
        
        print(f"Found {len(table_wrappers)} valid DataTable wrapper(s) with pagination")
        
        # For each table, navigate through all pages and collect rows
        for table_idx, wrapper in enumerate(table_wrappers):
            print(f"\nProcessing table {table_idx + 1}...")
            all_rows = []
            header = None
            
            try:
                # Get the table element
                table = wrapper.find_element(By.TAG_NAME, "table")
                
                # Get header from first page
                try:
                    header_row = table.find_element(By.TAG_NAME, "thead")
                    if header_row:
                        header_cells = header_row.find_elements(By.TAG_NAME, "th")
                        if not header_cells:
                            header_cells = header_row.find_elements(By.TAG_NAME, "td")
                        header = [cell.text.strip() for cell in header_cells]
                        print(f"  Header: {len(header)} columns")
                except:
                    # Try to get header from first row
                    try:
                        first_row = table.find_element(By.TAG_NAME, "tr")
                        header_cells = first_row.find_elements(By.TAG_NAME, "th")
                        if not header_cells:
                            header_cells = first_row.find_elements(By.TAG_NAME, "td")
                        header = [cell.text.strip() for cell in header_cells]
                        print(f"  Header from first row: {len(header)} columns")
                    except:
                        pass
                
                # Navigate through all pages and collect rows
                page_num = 1
                max_pages = 11
                
                while page_num <= max_pages:
                    # Refresh table reference
                    table = wrapper.find_element(By.TAG_NAME, "table")
                    
                    # Get current page rows
                    try:
                        tbody = table.find_element(By.TAG_NAME, "tbody")
                        rows = tbody.find_elements(By.TAG_NAME, "tr")
                    except:
                        # Try without tbody
                        rows = table.find_elements(By.TAG_NAME, "tr")
                        # Skip header row if present
                        if header and len(rows) > 0:
                            rows = rows[1:]
                    
                    page_rows = []
                    for row in rows:
                        cells = row.find_elements(By.TAG_NAME, "td")
                        if cells:
                            row_data = [cell.text.strip() for cell in cells]
                            if row_data and any(cell.strip() for cell in row_data):  # Only add non-empty rows
                                page_rows.append(row_data)
                    
                    if page_rows:
                        all_rows.extend(page_rows)
                        print(f"  Page {page_num}: collected {len(page_rows)} rows (total: {len(all_rows)})")
                    else:
                        print(f"  Page {page_num}: no rows found")
                    
                    # Try to go to next page
                    if page_num < max_pages:
                        # Find pagination for this specific table
                        try:
                            # Try multiple selectors for the next button
                            next_button = None
                            
                            # Method 1: Find all pagination buttons and look for next
                            try:
                                all_pagination = wrapper.find_elements(By.CSS_SELECTOR, "a.paginate_button, button.paginate_button, a[class*='paginate'], button[class*='paginate']")
                                print(f"  Found {len(all_pagination)} pagination buttons")
                                
                                for btn in all_pagination:
                                    classes = btn.get_attribute('class') or ''
                                    btn_text = btn.text.strip().lower()
                                    # Look for next button (not disabled)
                                    if ('next' in classes.lower() or 'next' in btn_text or 'הבא' in btn.text) and 'disabled' not in classes.lower():
                                        if btn.is_displayed():
                                            next_button = btn
                                            print(f"  Found next button (class: {classes}, text: '{btn.text}')")
                                            break
                            except Exception as e:
                                print(f"  Error in Method 1: {e}")
                            
                            # Method 1b: Try CSS selectors
                            if not next_button:
                                next_selectors = [
                                    "a.paginate_button.next:not(.disabled)",
                                    "a.paginate_button.next",
                                    ".paginate_button.next:not(.disabled)",
                                    "a[class*='next'][class*='paginate']:not([class*='disabled'])",
                                ]
                                
                                for selector in next_selectors:
                                    try:
                                        next_buttons = wrapper.find_elements(By.CSS_SELECTOR, selector)
                                        for btn in next_buttons:
                                            # Check if button is visible and not disabled
                                            classes = btn.get_attribute('class') or ''
                                            if btn.is_displayed() and 'disabled' not in classes.lower():
                                                next_button = btn
                                                print(f"  Found next button using selector: {selector}")
                                                break
                                        if next_button:
                                            break
                                    except:
                                        continue
                            
                            # Method 2: If not found, try XPath
                            if not next_button:
                                try:
                                    xpath_selectors = [
                                        ".//a[contains(@class, 'next') and contains(@class, 'paginate') and not(contains(@class, 'disabled'))]",
                                        ".//a[contains(@class, 'next') and not(contains(@class, 'disabled'))]",
                                    ]
                                    for xpath in xpath_selectors:
                                        next_buttons = wrapper.find_elements(By.XPATH, xpath)
                                        for btn in next_buttons:
                                            if btn.is_displayed():
                                                classes = btn.get_attribute('class') or ''
                                                if 'disabled' not in classes.lower():
                                                    next_button = btn
                                                    print(f"  Found next button using XPath")
                                                    break
                                        if next_button:
                                            break
                                except:
                                    pass
                            
                            if next_button:
                                # Scroll button into view
                                driver.execute_script("arguments[0].scrollIntoView(true);", next_button)
                                time.sleep(0.5)
                                
                                # Get current page content to verify change
                                try:
                                    current_table = wrapper.find_element(By.TAG_NAME, "table")
                                    current_tbody = current_table.find_element(By.TAG_NAME, "tbody")
                                    current_rows = current_tbody.find_elements(By.TAG_NAME, "tr")
                                    if current_rows:
                                        # Store first row text to verify page changed
                                        first_row_before = current_rows[0].text
                                    else:
                                        first_row_before = None
                                except:
                                    first_row_before = None
                                
                                # Click next button using JavaScript (more reliable)
                                print(f"  Clicking next button to go to page {page_num + 1}...")
                                
                                # Check pagination info element to see current page
                                try:
                                    pagination_info = wrapper.find_elements(By.CSS_SELECTOR, ".dataTables_info, .paginate_info")
                                    if pagination_info:
                                        info_text = pagination_info[0].text
                                        print(f"  Pagination info before: {info_text}")
                                except:
                                    pass
                                
                                # Try multiple methods to go to next page
                                print(f"  Attempting to navigate to page {page_num + 1}...")
                                
                                # Method 1: Try using DataTables API directly
                                try:
                                    table_id = table.get_attribute('id')
                                    if not table_id:
                                        # Generate a selector for the table
                                        table_selector = f"table:nth-of-type({table_idx + 1})"
                                    else:
                                        table_selector = f"#{table_id}"
                                    
                                    # Try to use DataTables API
                                    result = driver.execute_script(f"""
                                    if (typeof $.fn.dataTable !== 'undefined') {{
                                        var tables = $('{table_selector}').DataTable();
                                        if (tables && tables.length > 0) {{
                                            var dt = tables[0];
                                            var info = dt.page.info();
                                            dt.page('next').draw(false);
                                            return {{success: true, currentPage: info.page}};
                                        }}
                                    }}
                                    return {{success: false}};
                                    """)
                                    
                                    if result and result.get('success'):
                                        print(f"  Used DataTables API to go to next page")
                                        time.sleep(2)
                                        page_changed = True
                                    else:
                                        raise Exception("DataTables API not available")
                                except Exception:
                                    # DataTables API not available, fall back to clicking button
                                    # Method 2: Click the button
                                    try:
                                        # Scroll into view first
                                        driver.execute_script("arguments[0].scrollIntoView({block: 'center', behavior: 'smooth'});", next_button)
                                        time.sleep(0.5)
                                        
                                        # Try JavaScript click
                                        driver.execute_script("arguments[0].click();", next_button)
                                        print(f"  Clicked next button via JavaScript")
                                        time.sleep(3)  # Wait for page to load
                                        page_changed = True  # Assume it worked
                                    except Exception as e2:
                                        # Fallback to regular click
                                        try:
                                            next_button.click()
                                            print(f"  Clicked next button via Selenium")
                                            time.sleep(3)
                                            page_changed = True
                                        except Exception as e3:
                                            print(f"  All click methods failed: {e1}, {e2}, {e3}")
                                            break
                                
                                # If we successfully clicked, proceed to next page
                                # We'll detect if we're stuck by checking for duplicate rows
                                
                                for wait_attempt in range(8):
                                    time.sleep(1)
                                    try:
                                        # Check pagination info to see if page changed
                                        try:
                                            pagination_info = wrapper.find_elements(By.CSS_SELECTOR, ".dataTables_info, .paginate_info")
                                            if pagination_info:
                                                info_text_after = pagination_info[0].text
                                                if wait_attempt == 0:
                                                    print(f"  Pagination info after click: {info_text_after}")
                                                # Check if the info text changed (indicating page change)
                                                if 'Showing' in info_text_after or 'מציג' in info_text_after:
                                                    # Extract page numbers from info text
                                                    import re
                                                    numbers = re.findall(r'\d+', info_text_after)
                                                    if len(numbers) >= 2:
                                                        # Usually format: "Showing X to Y of Z"
                                                        start_num = int(numbers[0])
                                                        if start_num > 10:  # If we're past the first 10 rows, page changed
                                                            page_changed = True
                                                            print(f"  Page {page_num + 1} loaded (pagination info shows row {start_num})")
                                                            break
                                        except:
                                            pass
                                        
                                        # Also check content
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
                                            new_table = wrapper.find_element(By.TAG_NAME, "table")
                                            new_tbody = new_table.find_element(By.TAG_NAME, "tbody")
                                            new_rows = new_tbody.find_elements(By.TAG_NAME, "tr")
                                            
                                            if new_rows and first_row_before:
                                                first_row_after = new_rows[0].text
                                                # Check if content actually changed
                                                if first_row_after != first_row_before:
                                                    if not page_changed:
                                                        page_changed = True
                                                        print(f"  Page {page_num + 1} loaded (content changed)")
                                                    break
                                            elif new_rows and wait_attempt >= 5:
                                                # After waiting longer, assume page loaded
                                                if not page_changed:
                                                    page_changed = True
                                                    print(f"  Page {page_num + 1} loaded (assumed after {wait_attempt+1} seconds)")
                                                    break
                                    except Exception as e:
                                        if wait_attempt == 7:
                                            print(f"  Error verifying page change: {e}")
                                
                                if page_changed:
                                    page_num += 1
                                    # Refresh wrapper reference for next iteration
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
                                    print(f"  Failed to navigate - stopping")
                                    break
                            else:
                                print(f"  No enabled next button found at page {page_num} - reached end")
                                # Debug: print what pagination elements exist
                                try:
                                    all_pagination = wrapper.find_elements(By.CSS_SELECTOR, ".paginate_button, a.paginate_button")
                                    print(f"  Found {len(all_pagination)} pagination buttons total")
                                    for p in all_pagination[:5]:
                                        print(f"    - Class: {p.get_attribute('class')}, Displayed: {p.is_displayed()}")
                                except:
                                    pass
                                break
                        except Exception as e:
                            print(f"  Error navigating to next page: {e}")
                            import traceback
                            traceback.print_exc()
                            break
                    else:
                        print(f"  Reached max pages ({max_pages})")
                        break
                
                print(f"  Collected {len(all_rows)} total rows from {page_num} page(s)")
                
                # Create DataFrame from collected rows
                if all_rows and header:
                    df = pd.DataFrame(all_rows, columns=header)
                    all_tables.append(df)
                    print(f"  Completed table {table_idx + 1}: {len(df)} total rows")
                elif all_rows:
                    # No header, use generic column names
                    max_cols = max(len(row) for row in all_rows) if all_rows else 0
                    df = pd.DataFrame(all_rows, columns=[f'Column_{i+1}' for i in range(max_cols)])
                    all_tables.append(df)
                    print(f"  Completed table {table_idx + 1}: {len(df)} total rows (no header)")
                else:
                    print(f"  No rows collected for table {table_idx + 1}")
                    
            except Exception as e:
                print(f"  Error processing table {table_idx + 1}: {e}")
                continue
        
        return all_tables
        
    except Exception as e:
        print(f"Error with Selenium: {e}", file=sys.stderr)
        return []
    finally:
        if driver:
            driver.quit()


def fetch_page_selenium(url: str) -> str:
    """Fetch HTML content using Selenium to handle JavaScript-rendered content and DataTables pagination."""
    options = Options()
    options.add_argument('--headless')
    options.add_argument('--no-sandbox')
    options.add_argument('--disable-dev-shm-usage')
    options.add_argument('--disable-gpu')
    options.add_argument('--window-size=1920,1080')
    options.add_argument('user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36')
    
    driver = None
    try:
        driver = webdriver.Chrome(options=options)
        print("Loading page with Selenium (this may take a moment)...")
        driver.get(url)
        
        # Wait for tables to load
        wait = WebDriverWait(driver, 15)
        wait.until(EC.presence_of_element_located((By.TAG_NAME, "table")))
        
        # Wait for DataTables to initialize
        print("Waiting for DataTables to initialize...")
        time.sleep(3)
        
        # Find all tables on the page
        tables = driver.find_elements(By.TAG_NAME, "table")
        print(f"Found {len(tables)} table(s)")
        
        # For each table, navigate through all pages and collect all rows
        for table_idx, table in enumerate(tables, 1):
            print(f"\nProcessing table {table_idx}...")
            
            try:
                # Try to find DataTables pagination for this table
                # DataTables pagination is usually in a wrapper div near the table
                # Look for pagination controls
                pagination_selectors = [
                    f"//table[{table_idx}]/following-sibling::*//a[contains(@class, 'paginate_button')]",
                    f"//table[{table_idx}]/ancestor::div[contains(@class, 'dataTables_wrapper')]//a[contains(@class, 'paginate_button')]",
                    "//a[contains(@class, 'paginate_button')]",
                    "//a[contains(@class, 'paginate')]",
                ]
                
                pagination_buttons = []
                for selector in pagination_selectors:
                    try:
                        buttons = driver.find_elements(By.XPATH, selector)
                        if buttons:
                            pagination_buttons = buttons
                            break
                    except:
                        continue
                
                if not pagination_buttons:
                    print(f"  No pagination found for table {table_idx}, using all visible rows")
                    continue
                
                # Find the "next" button specifically
                # DataTables uses class "paginate_button next" for the next button
                next_button = None
                for btn in pagination_buttons:
                    classes = btn.get_attribute('class') or ''
                    if 'next' in classes.lower() and 'disabled' not in classes.lower():
                        next_button = btn
                        break
                
                if not next_button:
                    print(f"  No next button found for table {table_idx}")
                    continue
                
                # Navigate through all pages (up to 11 pages as mentioned)
                page_num = 1
                max_pages = 11
                
                while page_num < max_pages:
                    # Check if next button is still enabled
                    classes = next_button.get_attribute('class') or ''
                    if 'disabled' in classes.lower():
                        print(f"  Reached end at page {page_num}")
                        break
                    
                    # Click next button
                    try:
                        driver.execute_script("arguments[0].click();", next_button)
                        print(f"  Loaded page {page_num + 1}...")
                        time.sleep(1.5)  # Wait for page to load
                        page_num += 1
                        
                        # Re-find the next button after page change
                        pagination_buttons = driver.find_elements(By.XPATH, 
                            f"//table[{table_idx}]/ancestor::div[contains(@class, 'dataTables_wrapper')]//a[contains(@class, 'paginate_button')]")
                        if not pagination_buttons:
                            pagination_buttons = driver.find_elements(By.XPATH, "//a[contains(@class, 'paginate_button')]")
                        
                        next_button = None
                        for btn in pagination_buttons:
                            classes = btn.get_attribute('class') or ''
                            if 'next' in classes.lower() and 'disabled' not in classes.lower():
                                next_button = btn
                                break
                        
                        if not next_button:
                            print(f"  No more pages available at page {page_num}")
                            break
                    except Exception as e:
                        print(f"  Error navigating pages: {e}")
                        break
                
                print(f"  Completed table {table_idx} - navigated through {page_num} page(s)")
                
            except Exception as e:
                print(f"  Error processing table {table_idx}: {e}")
                continue
        
        # Get the final HTML with all pages loaded
        html = driver.page_source
        return html
        
    except Exception as e:
        print(f"Error with Selenium: {e}", file=sys.stderr)
        if driver:
            driver.quit()
        # Fallback to requests
        return fetch_page(url, use_selenium=False)
    finally:
        if driver:
            driver.quit()


def extract_tables_pandas(html: str) -> List[pd.DataFrame]:
    """Extract all tables from HTML using pandas."""
    try:
        # Use StringIO to avoid deprecation warning
        tables = pd.read_html(StringIO(html), encoding='utf-8')
        return tables
    except Exception as e:
        print(f"Error extracting tables with pandas: {e}", file=sys.stderr)
        # Try with html5lib if available
        try:
            tables = pd.read_html(StringIO(html), flavor='html5lib', encoding='utf-8')
            return tables
        except:
            return []


def extract_tables_bs4(html: str) -> List[Dict]:
    """Extract tables using BeautifulSoup for more control."""
    soup = BeautifulSoup(html, 'html.parser')
    tables = soup.find_all('table')
    extracted_tables = []
    
    for idx, table in enumerate(tables):
        rows = []
        for tr in table.find_all('tr'):
            cells = []
            for td in tr.find_all(['td', 'th']):
                cells.append(td.get_text(strip=True))
            if cells:  # Only add non-empty rows
                rows.append(cells)
        
        if rows:
            extracted_tables.append({
                'index': idx,
                'data': rows
            })
    
    return extracted_tables


def display_tables_pandas(tables: List[pd.DataFrame]):
    """Display tables extracted with pandas."""
    print(f"\nFound {len(tables)} table(s) using pandas:\n")
    print("=" * 80)
    
    for idx, df in enumerate(tables, 1):
        print(f"\nTable {idx}:")
        print("-" * 80)
        print(df.to_string(index=False))
        print("-" * 80)


def display_tables_bs4(tables: List[Dict]):
    """Display tables extracted with BeautifulSoup."""
    print(f"\nFound {len(tables)} table(s) using BeautifulSoup:\n")
    print("=" * 80)
    
    for table_info in tables:
        idx = table_info['index']
        rows = table_info['data']
        print(f"\nTable {idx + 1}:")
        print("-" * 80)
        
        # Print header if first row looks like headers
        if rows:
            header = rows[0]
            print(" | ".join(f"{cell:20}" for cell in header))
            print("-" * 80)
            
            # Print data rows
            for row in rows[1:]:
                print(" | ".join(f"{cell:20}" for cell in row))
        
        print("-" * 80)


def save_tables_to_csv(tables: List[pd.DataFrame], prefix: str = "table"):
    """Save pandas DataFrames to CSV files."""
    for idx, df in enumerate(tables, 1):
        filename = f"{prefix}_{idx}.csv"
        df.to_csv(filename, index=False, encoding='utf-8-sig')
        print(f"Saved table {idx} to {filename}")


def main():
    url = "https://amuta-sport.org.il/?page_id=1157"
    tables_pandas = []
    
    print("Using Selenium to extract all pages from DataTables...")
    tables_pandas = extract_tables_with_selenium(url)
    
    if tables_pandas:
        print(f"\nExtracted {len(tables_pandas)} table(s) from all pages")
        for i, df in enumerate(tables_pandas, 1):
            print(f"  Table {i}: {len(df)} rows, {len(df.columns)} columns")
        
        display_tables_pandas(tables_pandas)
        
        # Optionally save to CSV
        try:
            save_choice = input("\nSave tables to CSV files? (y/n): ").strip().lower()
            if save_choice == 'y':
                save_tables_to_csv(tables_pandas)
        except EOFError:
            # Running non-interactively, skip CSV save prompt
            print("\n(Skipping CSV save prompt in non-interactive mode)")
        return
    
    
    print(f"\nFetching data from: {url}")
    html = fetch_page(url, use_selenium=False)
    
    # Try pandas first (better for structured tables)
    print("\nExtracting tables with pandas...")
    tables_pandas = extract_tables_pandas(html)
    
    if tables_pandas:
        print(f"\nExtracted {len(tables_pandas)} table(s)")
        for i, df in enumerate(tables_pandas, 1):
            print(f"  Table {i}: {len(df)} rows, {len(df.columns)} columns")
        
        display_tables_pandas(tables_pandas)
        
        # Optionally save to CSV
        try:
            save_choice = input("\nSave tables to CSV files? (y/n): ").strip().lower()
            if save_choice == 'y':
                save_tables_to_csv(tables_pandas)
        except EOFError:
            # Running non-interactively, skip CSV save prompt
            print("\n(Skipping CSV save prompt in non-interactive mode)")
    else:
        print("No tables found with pandas, trying BeautifulSoup...")
        tables_bs4 = extract_tables_bs4(html)
        if tables_bs4:
            for table_info in tables_bs4:
                print(f"  Table {table_info['index'] + 1}: {len(table_info['data'])} rows")
            display_tables_bs4(tables_bs4)
        else:
            print("No tables found on the page.")


if __name__ == "__main__":
    main()
