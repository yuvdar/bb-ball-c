#!/usr/bin/env python3
"""
Standalone test for wdtNonce extraction and get_wdtable AJAX.
Usage: python test_wdtable_nonce.py [page_id]
Default page_id=1199 (failing case). Try 1157 to compare working case.
"""
import re
import sys

import requests
from bs4 import BeautifulSoup

def main():
    page_id = sys.argv[1] if len(sys.argv) > 1 else "1199"
    page_url = f"https://amuta-sport.org.il/?page_id={page_id}"
    print(f"Fetching: {page_url}")
    print()

    try:
        r = requests.get(
            page_url,
            timeout=15,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0"},
        )
        r.raise_for_status()
        r.encoding = "utf-8"
        html = r.text
    except Exception as e:
        print(f"Request failed: {e}")
        return 1

    # 1) Where does "nonce" or "wdt" appear?
    print("--- Occurrences in HTML ---")
    for pattern, label in [
        (r"wdtNonce", "wdtNonce"),
        (r"get_wdtable", "get_wdtable"),
        (r"table_id=\d+", "table_id="),
        (r"nonce['\"]?\s*[:=]", "nonce :="),
        (r"data-nonce", "data-nonce"),
        (r"data-wdt", "data-wdt"),
    ]:
        matches = re.findall(pattern, html, re.IGNORECASE)
        print(f"  {label}: {len(matches)} match(es)")
        if matches and len(matches) <= 3:
            for m in matches:
                print(f"    -> {m[:80]!r}")

    # 2) Snippet around first "wdt" or "nonce" (for debugging)
    for needle in ["wdtNonce", "wdt_nonce", "get_wdtable", "table_id="]:
        idx = html.find(needle)
        if idx != -1:
            snippet = html[max(0, idx - 60) : idx + 120]
            snippet = snippet.replace("\n", " ").replace("\r", "")
            print(f"\n  Snippet around first {needle!r}:")
            print(f"    ...{snippet}...")
            break
    else:
        print("\n  No snippet: none of wdtNonce, wdt_nonce, get_wdtable, table_id= found in HTML")

    # 3) Discover table_id(s) first (we need them to get per-table nonce)
    table_ids = re.findall(r"get_wdtable[^&]*&[^&]*table_id=(\d+)", html)
    if not table_ids:
        table_ids = re.findall(r"table_id=(\d+)", html)
    table_ids = list(dict.fromkeys(int(x) for x in table_ids if str(x).isdigit()))[:4]
    if not table_ids:
        table_ids = [128]
    print(f"\n--- Table IDs on page: {table_ids}")

    # 4) Nonce: prefer per-table hidden input wdtNonceFrontendServerSide_{table_id}
    print("\n--- Nonce extraction ---")
    soup = BeautifulSoup(html, "lxml")
    nonce_by_table = {}
    for inp in soup.find_all("input", {"type": "hidden"}):
        name = inp.get("name") or ""
        if "wdtNonceFrontendServerSide" in name or name.startswith("wdtNonce"):
            val = (inp.get("value") or "").strip()
            if val:
                if "_" in name:
                    tid_str = name.split("_")[-1]
                    if tid_str.isdigit():
                        nonce_by_table[int(tid_str)] = val
                nonce_by_table.setdefault(0, val)  # fallback first found
    if nonce_by_table:
        print(f"  Per-table nonces (wdtNonceFrontendServerSide_*): {nonce_by_table}")
    nonce = nonce_by_table.get(table_ids[0]) if table_ids else None
    if not nonce:
        nonce = nonce_by_table.get(0)
    if not nonce:
        for script in soup.find_all("script"):
            if script.string and "wdtNonce" in script.string:
                m = re.search(r"wdtNonce['\"]?\s*[:=]\s*['\"]?([a-f0-9]+)", script.string)
                if m:
                    nonce = m.group(1)
                    print(f"  Found in <script> wdtNonce: {nonce!r}")
                    break
    if not nonce:
        inp = soup.find("input", {"name": re.compile(r"wdtNonce", re.I)})
        if inp and inp.get("value"):
            nonce = inp.get("value")
            print(f"  Found in input (name contains wdtNonce): {nonce!r}")
    if not nonce:
        m = re.search(r'name="wdtNonce[^"]*"\s+value="([a-f0-9]+)"', html)
        if m:
            nonce = m.group(1)
            print(f"  Found by regex (input value): {nonce!r}")

    if not nonce:
        print("  No nonce found.")
        return 0
    print(f"  Using nonce for table_id={table_ids[0]}: {nonce!r}")

    # 5) Try AJAX POST (use first table_id and its nonce)
    WDTABLE_PAYLOAD_TEMPLATE = (
        "draw=1&"
        "columns%5B0%5D%5Bdata%5D=0&columns%5B0%5D%5Bname%5D=%D7%A7%D7%91%D7%95%D7%A6%D7%941&columns%5B0%5D%5Bsearchable%5D=true&columns%5B0%5D%5Borderable%5D=true&columns%5B0%5D%5Bsearch%5D%5Bvalue%5D=&columns%5B0%5D%5Bsearch%5D%5Bregex%5D=false&"
        "columns%5B1%5D%5Bdata%5D=1&columns%5B1%5D%5Bname%5D=%D7%A7%D7%91%D7%95%D7%A6%D7%942&columns%5B1%5D%5Bsearchable%5D=true&columns%5B1%5D%5Borderable%5D=true&columns%5B1%5D%5Bsearch%5D%5Bvalue%5D=&columns%5B1%5D%5Bsearch%5D%5Bregex%5D=false&"
        "columns%5B2%5D%5Bdata%5D=2&columns%5B2%5D%5Bname%5D=%D7%AA%D7%90%D7%A8%D7%99%D7%9A&columns%5B2%5D%5Bsearchable%5D=true&columns%5B2%5D%5Borderable%5D=true&columns%5B2%5D%5Bsearch%5D%5Bvalue%5D=&columns%5B2%5D%5Bsearch%5D%5Bregex%5D=false&"
        "columns%5B3%5D%5Bdata%5D=3&columns%5B3%5D%5Bname%5D=%D7%99%D7%95%D7%9D&columns%5B3%5D%5Bsearchable%5D=true&columns%5B3%5D%5Borderable%5D=true&columns%5B3%5D%5Bsearch%5D%5Bvalue%5D=&columns%5B3%5D%5Bsearch%5D%5Bregex%5D=false&"
        "columns%5B4%5D%5Bdata%5D=4&columns%5B4%5D%5Bname%5D=%D7%A9%D7%A2%D7%94&columns%5B4%5D%5Bsearchable%5D=true&columns%5B4%5D%5Borderable%5D=true&columns%5B4%5D%5Bsearch%5D%5Bvalue%5D=&columns%5B4%5D%5Bsearch%5D%5Bregex%5D=false&"
        "columns%5B5%5D%5Bdata%5D=5&columns%5B5%5D%5Bname%5D=%D7%9E%D7%A7%D7%95%D7%9D&columns%5B5%5D%5Bsearchable%5D=true&columns%5B5%5D%5Borderable%5D=true&columns%5B5%5D%5Bsearch%5D%5Bvalue%5D=&columns%5B5%5D%5Bsearch%5D%5Bregex%5D=false&"
        "columns%5B6%5D%5Bdata%5D=6&columns%5B6%5D%5Bname%5D=%D7%AA%D7%95%D7%A6%D7%90%D7%941&columns%5B6%5D%5Bsearchable%5D=true&columns%5B6%5D%5Borderable%5D=true&columns%5B6%5D%5Bsearch%5D%5Bvalue%5D=&columns%5B6%5D%5Bsearch%5D%5Bregex%5D=false&"
        "columns%5B7%5D%5Bdata%5D=7&columns%5B7%5D%5Bname%5D=%D7%AA%D7%95%D7%A6%D7%90%D7%942&columns%5B7%5D%5Bsearchable%5D=true&columns%5B7%5D%5Borderable%5D=true&columns%5B7%5D%5Bsearch%5D%5Bvalue%5D=&columns%5B7%5D%5Bsearch%5D%5Bregex%5D=false&"
        "order%5B0%5D%5Bcolumn%5D=2&order%5B0%5D%5Bdir%5D=asc&"
        "start=0&length=-1&"
        "search%5Bvalue%5D=&search%5Bregex%5D=false&"
        "wdtNonce={nonce}"
    )
    ajax_url = "https://amuta-sport.org.il/wp-admin/admin-ajax.php"
    tid = table_ids[0]
    url = f"{ajax_url}?action=get_wdtable&table_id={tid}"
    payload = WDTABLE_PAYLOAD_TEMPLATE.format(nonce=nonce)
    headers = {
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Accept": "text/html, application/json, */*",
        "X-Requested-With": "XMLHttpRequest",
        "Referer": page_url,
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0",
    }
    print(f"\n--- POST get_wdtable table_id={tid} ---")
    try:
        r2 = requests.post(url, data=payload, headers=headers, timeout=30)
        r2.encoding = "utf-8"
        print(f"  Status: {r2.status_code}")
        print(f"  Response length: {len(r2.text)} chars")
        if r2.text.strip():
            print(f"  First 200 chars: {r2.text[:200]!r}")
    except Exception as e:
        print(f"  POST failed: {e}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
