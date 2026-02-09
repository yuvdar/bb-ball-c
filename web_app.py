#!/usr/bin/env python3
"""
Local web app: 3 tables (diffs for כדורסל_דרג_ב, this week games, next week games)
with refresh buttons. Saves tables in the same directory as the script (or cwd).
Run: uv run python web_app.py
Then open http://127.0.0.1:5000
"""

import glob
import os
import sys
from datetime import datetime

# Ensure we can import scrape_tables (same package)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import html as html_module
import json
from flask import Flask, jsonify, Response, request
import pandas as pd

from scrape_tables import (
    discover_league_links,
    extract_current_week_games,
    extract_next_week_games,
    extract_tables_from_url,
    get_team_upcoming_games,
    get_teams_in_dereg_b,
    load_tables_from_csv,
    process_league_links,
    save_tables_to_csv,
    compute_table_diffs,
    tables_to_html_fragment,
)

app = Flask(__name__)

INDEX_URL = "https://amuta-sport.org.il/?page_id=625"
URL_1157 = "https://amuta-sport.org.il/?page_id=1157"
LEAGUE_DIFF_KEY = "כדורסל_דרג_ב"
LAST_SAVE_METADATA = "last_save.txt"  # When user last clicked "Save as default"
DIFFS_STATE_FILE = "diffs_state.json"  # Last check time + saved diff HTML


def get_output_dir():
    """Directory for CSV/HTML output (same as before)."""
    return os.path.dirname(os.path.abspath(__file__))


def get_last_saved_timestamp() -> str | None:
    """Return the time we last recorded changes (Save as default), or None if never saved."""
    out = get_output_dir()
    path = os.path.abspath(os.path.join(out, LAST_SAVE_METADATA))
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                s = f.read().strip()
                if s:
                    return s
        except Exception:
            pass
    # Fallback: when metadata file is missing, use latest mtime of baseline CSVs (diff league)
    files = glob.glob(os.path.join(out, "game_schedule_*.csv")) + glob.glob(
        os.path.join(out, "league_table_*.csv")
    )
    if not files:
        return None
    latest = max(files, key=lambda f: os.path.getmtime(f))
    return datetime.fromtimestamp(os.path.getmtime(latest)).strftime("%Y-%m-%d %H:%M")


def get_diffs_state() -> dict:
    """Return saved state for diffs section: last_saved, last_checked, html (from last refresh). No scraping."""
    out = get_output_dir()
    last_saved = get_last_saved_timestamp()
    last_checked = None
    html = "<p>לחץ על רענן כדי לראות הבדלים</p>"
    path = os.path.abspath(os.path.join(out, DIFFS_STATE_FILE))
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            last_checked = data.get("last_checked")
            if data.get("html"):
                html = data["html"]
        except Exception:
            pass
    return {"last_saved": last_saved, "last_checked": last_checked, "html": html}


def write_diffs_state(last_checked: str, html: str) -> None:
    """Persist last-check time and diff HTML so page load can show them without scraping."""
    path = os.path.abspath(os.path.join(get_output_dir(), DIFFS_STATE_FILE))
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"last_checked": last_checked, "html": html}, f, ensure_ascii=False)


def get_diffs_html():
    """Load saved, scrape כדורסל_דרג_ב, compute diff, return HTML fragment."""
    out = get_output_dir()
    saved_schedules, saved_tables, _, _, _ = load_tables_from_csv(out, quiet=True)
    schedule_df, league_df = extract_tables_from_url(URL_1157)
    if schedule_df is None and league_df is None:
        return "<p>לא הצלחנו לטעון נתונים מהאתר.</p>"
    new_schedules = {LEAGUE_DIFF_KEY: schedule_df} if schedule_df is not None else {}
    new_league_tables = {LEAGUE_DIFF_KEY: league_df} if league_df is not None else {}
    sched_diffs, league_diffs = compute_table_diffs(new_schedules, new_league_tables, out)
    tables = []
    titles = []
    for name, added, removed in sched_diffs:
        if len(added) > 0:
            tables.append(added)
            titles.append(f"{name} – תכנית: שורות חדשות")
        if len(removed) > 0:
            tables.append(removed)
            titles.append(f"{name} – תכנית: שורות שהוסרו")
    for name, added, removed in league_diffs:
        if len(added) > 0:
            tables.append(added)
            titles.append(f"{name} – דרוג: שורות חדשות")
        if len(removed) > 0:
            tables.append(removed)
            titles.append(f"{name} – דרוג: שורות שהוסרו")
    if not tables:
        return "<p>אין הבדלים בין הנתונים החדשים לשמורים.</p>"
    return tables_to_html_fragment(tables, titles)


def get_current_week_html():
    """Load or compute current week games, return HTML fragment."""
    out = get_output_dir()
    game_schedules, _, current_week_games, _, _ = load_tables_from_csv(out, quiet=True)
    if current_week_games is None and game_schedules:
        current_week_games = extract_current_week_games(game_schedules)
    if current_week_games is None or len(current_week_games) == 0:
        return "<p>אין משחקים השבוע.</p>"
    return tables_to_html_fragment([current_week_games], ["משחקי השבוע"])


def get_next_week_html():
    """Load or compute next week games, return HTML fragment."""
    out = get_output_dir()
    game_schedules, _, _, next_week_games, _ = load_tables_from_csv(out, quiet=True)
    if next_week_games is None and game_schedules:
        next_week_games = extract_next_week_games(game_schedules)
    if next_week_games is None or len(next_week_games) == 0:
        return "<p>אין משחקים בשבוע הבא.</p>"
    return tables_to_html_fragment([next_week_games], ["משחקי השבוע הבא"])


def _canonical_league_key_for_dedup(name: str) -> str:
    """Key for grouping duplicate leagues: ב/ב׳ and ג/ג' map to same canonical."""
    s = name.replace("ב׳", "ב").replace("ג'", "ג")
    return s


def _deduplicate_league_items(items: list) -> list:
    """
    Keep one entry per logical league. Remove כדורסל_דרג_ג when כדורסל_דרג_ג' exists.
    Remove one of כדורסל_דרג_ב / כדורסל_דרג_ב׳ (prefer ב׳).
    """
    by_canonical: dict = {}
    for name, df in items:
        canon = _canonical_league_key_for_dedup(name)
        if canon not in by_canonical:
            by_canonical[canon] = (name, df)
            continue
        existing_name, existing_df = by_canonical[canon]
        # דרג ג: keep only the one with geresh (ג')
        if "דרג_ג" in canon or "דרג ג" in canon:
            if "ג'" in name and "ג'" not in existing_name:
                by_canonical[canon] = (name, df)
            # else keep existing (or both have geresh, keep first)
            continue
        # דרג ב: prefer the one with ב׳
        if "דרג_ב" in canon or "דרג ב" in canon:
            if "ב׳" in name and "ב׳" not in existing_name:
                by_canonical[canon] = (name, df)
            # else keep existing
    return list(by_canonical.values())


def _league_sort_key(name: str) -> int:
    """Return sort order for league name: Aluf, A, B, C, D, Women Aluf, Women B."""
    n = name.replace("_", " ")
    if "נשים" in n:
        if "אלוף" in n:
            return 5   # Women Aluf
        if "ב" in n and "דרג" in n:
            return 6   # Women B
        return 99
    if "אלוף" in n:
        return 0   # Aluf Halufim
    if "דרג א" in n or "דרג_א" in n:
        return 1
    if "דרג ב" in n or "דרג_ב" in n:
        return 2
    if "דרג ג" in n or "דרג_ג" in n:
        return 3
    if "דרג ד" in n or "דרג_ד" in n:
        return 4
    return 99


def get_game_schedules_html():
    """Load all game schedules from CSV, return HTML fragment (ordered: Aluf, A, B, C, D, Women Aluf, Women B)."""
    out = get_output_dir()
    game_schedules, _, _, _, _ = load_tables_from_csv(out, quiet=True)
    items = [(name, df) for name, df in game_schedules.items() if df is not None and len(df) > 0]
    items = _deduplicate_league_items(items)
    items.sort(key=lambda x: (_league_sort_key(x[0]), x[0]))
    if not items:
        return "<p>אין תכניות משחקים שמורות. הרץ את הסקריפט ושמור קבצים.</p>"
    tables = [df for _, df in items]
    titles = [name for name, _ in items]
    return tables_to_html_fragment(tables, titles)


def _prepare_league_table_for_display(df: pd.DataFrame) -> pd.DataFrame:
    """Sort by column 9 (points) descending; convert columns 7,8,9 values to Hebrew numerals."""
    df = df.copy()
    if len(df.columns) > 8:
        col9 = df.columns[8]
        try:
            numeric = pd.to_numeric(df[col9], errors="coerce")
            df = df.assign(_sort_=numeric).sort_values(by="_sort_", ascending=False).drop(columns="_sort_").reset_index(drop=True)
        except Exception:
            pass
    return df


def get_league_tables_html():
    """Load all league tables from CSV, return HTML fragment (same order). Sorted by column 9 (points), cols 7–9 in Hebrew."""
    out = get_output_dir()
    _, league_tables, _, _, _ = load_tables_from_csv(out, quiet=True)
    items = [(name, df) for name, df in league_tables.items() if df is not None and len(df) > 0]
    items = _deduplicate_league_items(items)
    items.sort(key=lambda x: (_league_sort_key(x[0]), x[0]))
    if not items:
        return "<p>אין טבלאות דרוג שמורות. הרץ את הסקריפט ושמור קבצים.</p>"
    tables = [_prepare_league_table_for_display(df) for _, df in items]
    titles = [name for name, _ in items]
    return tables_to_html_fragment(tables, titles)


def get_mobileye_c_upcoming_html():
    """Load game schedules, return HTML for Mobileye C games that have no score yet (not played)."""
    out = get_output_dir()
    df_out = get_team_upcoming_games(out, "מובילאיי ג", quiet=True)
    if df_out is None or len(df_out) == 0:
        return "<p>אין משחקים של מובילאיי ג שטרם שוחקו.</p>"
    return tables_to_html_fragment([df_out], ["מובילאיי ג – משחקים שטרם שוחקו"])


def get_team_upcoming_page_content(selected_team: str | None) -> str:
    """Build HTML for team-upcoming page: dropdown of דרג ב teams and table of remaining games for selected team."""
    out = get_output_dir()
    teams = get_teams_in_dereg_b(out, quiet=True)
    if not teams:
        return "<p>לא נמצאה תכנית דרג ב. שמור קבצי CSV מליגת דרג ב.</p>"
    options_html = "".join(
        f'<option value="{html_module.escape(t)}"{" selected" if t == selected_team else ""}>{html_module.escape(t)}</option>'
        for t in teams
    )
    form = (
        '<form method="get" action="/team-upcoming" class="team-select-form">'
        '<label for="team">בחר קבוצה (דרג ב׳):</label> '
        '<select id="team" name="team" onchange="this.form.submit()">'
        '<option value="">-- בחר קבוצה --</option>'
        + options_html
        + "</select></form>"
    )
    if not selected_team:
        return form + "<p>בחר קבוצה מהרשימה כדי לראות משחקים שטרם שוחקו.</p>"
    df = get_team_upcoming_games(out, selected_team, quiet=True)
    if df is None or len(df) == 0:
        return form + f"<p>אין משחקים שטרם שוחקו עבור {html_module.escape(selected_team)}.</p>"
    table_html = tables_to_html_fragment([df], [f"{selected_team} – משחקים שטרם שוחקו"])
    return form + table_html


def refresh_diffs():
    """Scrape כדורסל_דרג_ב, compute diff vs saved baseline (no save). Return diff HTML."""
    out = get_output_dir()
    schedule_df, league_df = extract_tables_from_url(URL_1157)
    if schedule_df is None and league_df is None:
        return "<p>לא הצלחנו לטעון נתונים מהאתר.</p>"
    new_schedules = {LEAGUE_DIFF_KEY: schedule_df} if schedule_df is not None else {}
    new_league_tables = {LEAGUE_DIFF_KEY: league_df} if league_df is not None else {}
    sched_diffs, league_diffs = compute_table_diffs(new_schedules, new_league_tables, out)
    tables = []
    titles = []
    for name, added, removed in sched_diffs:
        if len(added) > 0:
            tables.append(added)
            titles.append(f"{name} – תכנית: שורות חדשות")
        if len(removed) > 0:
            tables.append(removed)
            titles.append(f"{name} – תכנית: שורות שהוסרו")
    for name, added, removed in league_diffs:
        if len(added) > 0:
            tables.append(added)
            titles.append(f"{name} – דרוג: שורות חדשות")
        if len(removed) > 0:
            tables.append(removed)
            titles.append(f"{name} – דרוג: שורות שהוסרו")
    if not tables:
        return "<p>אין הבדלים בין הנתונים החדשים לשמורים.</p>"
    return tables_to_html_fragment(tables, titles)


def refresh_current_week_and_save():
    """Scrape all leagues, extract current week, save CSVs, return current week HTML."""
    out = get_output_dir()
    links = discover_league_links(INDEX_URL)
    if not links:
        return "<p>לא נמצאו ליגות.</p>"
    game_schedules, league_tables = process_league_links(links)
    current_week_games = extract_current_week_games(game_schedules)
    save_tables_to_csv(
        game_schedules, league_tables,
        current_week_games=current_week_games,
        output_dir=out,
    )
    if current_week_games is None or len(current_week_games) == 0:
        return "<p>אין משחקים השבוע.</p>"
    return tables_to_html_fragment([current_week_games], ["משחקי השבוע"])


def refresh_next_week_and_save():
    """Scrape all leagues, extract next week, save CSVs, return next week HTML."""
    out = get_output_dir()
    links = discover_league_links(INDEX_URL)
    if not links:
        return "<p>לא נמצאו ליגות.</p>"
    game_schedules, league_tables = process_league_links(links)
    next_week_games = extract_next_week_games(game_schedules)
    _, _, current_week_games, _, _ = load_tables_from_csv(out, quiet=True)
    save_tables_to_csv(
        game_schedules, league_tables,
        current_week_games=current_week_games,
        next_week_games=next_week_games,
        output_dir=out,
    )
    if next_week_games is None or len(next_week_games) == 0:
        return "<p>אין משחקים בשבוע הבא.</p>"
    return tables_to_html_fragment([next_week_games], ["משחקי השבוע הבא"])


TABLE_CSS = """
table { border-collapse: collapse; width: 100%; margin: 16px 0; background: white; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }
th, td { border: 1px solid #ddd; padding: 10px 12px; text-align: right; }
th { background: #333; color: white; font-weight: bold; }
tr:nth-child(even) { background: #f9f9f9; }
tr:hover { background: #f0f0f0; }
tr.highlight-yellow { background: #ffff99 !important; }
tr.highlight-yellow:hover { background: #ffff66 !important; }
tr.highlight-pink { background: #ffb6c1 !important; }
tr.highlight-pink:hover { background: #ff9aab !important; }
tr.highlight-lightblue { background: #add8e6 !important; }
tr.highlight-lightblue:hover { background: #87ceeb !important; }
.section { margin: 24px 0; padding: 16px; background: #fff; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }
.section h2 { color: #333; margin-top: 0; }
.table-container { min-height: 80px; }
.status-box { margin: 8px 0; padding: 10px 14px; background: #e8f4fc; border-right: 4px solid #2196F3; border-radius: 4px; font-size: 0.95em; }
.status-box:empty { display: none; }
.btn { padding: 8px 16px; margin-top: 8px; cursor: pointer; background: #333; color: white; border: none; border-radius: 4px; }
.btn:hover { background: #555; }
.btn:disabled { opacity: 0.6; cursor: not-allowed; }
.nav-link { display: inline-block; margin-bottom: 16px; color: #2196F3; text-decoration: none; font-size: 1.05em; }
.nav-link:hover { text-decoration: underline; }
"""


@app.route("/")
def index():
    html = f"""<!DOCTYPE html>
<html dir="rtl" lang="he">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>משחקי כדורסל – ליגות</title>
<style>
body {{ font-family: Arial, sans-serif; margin: 20px; background: #f5f5f5; }}
h1 {{ color: #333; border-bottom: 2px solid #333; padding-bottom: 8px; }}
{TABLE_CSS}
</style>
</head>
<body>
<h1>משחקי כדורסל – ליגות</h1>
<p>
  <a href="/game-schedules" class="nav-link">תכנית משחקים (כל הליגות)</a> &nbsp;|&nbsp;
  <a href="/league-tables" class="nav-link">דרוג ליגות</a> &nbsp;|&nbsp;
  <a href="/mobileye-c-upcoming" class="nav-link">מובילאיי ג – משחקים שטרם שוחקו</a> &nbsp;|&nbsp;
  <a href="/team-upcoming" class="nav-link">משחקים שטרם שוחקו לפי קבוצה (דרג ב׳)</a>
</p>

<div class="section">
  <h2>1. הבדלים (תכנית ודרוג) – כדורסל דרג ב</h2>
  <p class="status-box">שמירה אחרונה: <span id="last-saved">—</span> &nbsp;|&nbsp; נבדק לאחרונה: <span id="last-checked">—</span></p>
  <div id="table-diffs" class="table-container">טוען...</div>
  <button class="btn" onclick="refresh('diffs')">רענן</button>
  <button class="btn" id="btn-save-default" onclick="saveAsDefault()">שמור כמצב ברירת מחדל</button>
</div>

<div class="section">
  <h2>2. משחקי השבוע (כל הליגות)</h2>
  <div id="status-weeks" class="status-box" aria-live="polite"></div>
  <div id="table-current-week" class="table-container">טוען...</div>
</div>

<div class="section">
  <h2>3. משחקי השבוע הבא (כל הליגות)</h2>
  <div id="table-next-week" class="table-container">טוען...</div>
  <button class="btn" id="btn-refresh-weeks" onclick="refreshBothWeeks()">רענן משחקים (השבוע והשבוע הבא)</button>
</div>

<script>
function loadDiffsState() {{
  fetch('/api/diffs-state')
    .then(r => r.json())
    .then(d => {{
      document.getElementById('table-diffs').innerHTML = d.html || '';
      if (d.last_saved != null) {{
        const el = document.getElementById('last-saved');
        if (el) el.textContent = d.last_saved;
      }}
      if (d.last_checked != null) {{
        const el = document.getElementById('last-checked');
        if (el) el.textContent = d.last_checked;
      }}
    }})
    .catch(e => {{
      document.getElementById('table-diffs').innerHTML = '<p>שגיאה: ' + e + '</p>';
    }});
}}

function loadTable(kind) {{
  fetch('/api/table/' + kind)
    .then(r => r.json())
    .then(d => {{
      const id = 'table-' + (kind === 'diffs' ? 'diffs' : kind === 'current_week' ? 'current-week' : 'next-week');
      document.getElementById(id).innerHTML = d.html || d.error || '';
      if (kind === 'diffs' && d.last_saved != null) {{
        const el = document.getElementById('last-saved');
        if (el) el.textContent = d.last_saved;
      }}
    }})
    .catch(e => {{
      const id = 'table-' + (kind === 'diffs' ? 'diffs' : kind === 'current_week' ? 'current-week' : 'next-week');
      document.getElementById(id).innerHTML = '<p>שגיאה: ' + e + '</p>';
    }});
}}

function setTable(kind, html) {{
  const id = 'table-' + (kind === 'diffs' ? 'diffs' : kind === 'current_week' ? 'current-week' : 'next-week');
  document.getElementById(id).innerHTML = html || '';
}}

function refreshBothWeeks() {{
  const btn = document.getElementById('btn-refresh-weeks');
  const statusEl = document.getElementById('status-weeks');
  if (btn) btn.disabled = true;
  if (statusEl) statusEl.textContent = 'מתחיל רענון...';
  document.getElementById('table-current-week').innerHTML = '';
  document.getElementById('table-next-week').innerHTML = '';
  const evtSource = new EventSource('/api/refresh/both_weeks/stream');
  evtSource.addEventListener('status', function(e) {{
    if (statusEl) statusEl.textContent = e.data || '';
  }});
  evtSource.addEventListener('done', function(e) {{
    evtSource.close();
    if (btn) btn.disabled = false;
    if (statusEl) statusEl.textContent = '';
    try {{
      const d = JSON.parse(e.data);
      document.getElementById('table-current-week').innerHTML = (d.current_week && d.current_week.html) ? d.current_week.html : '<p>שגיאה בנתונים.</p>';
      document.getElementById('table-next-week').innerHTML = (d.next_week && d.next_week.html) ? d.next_week.html : '<p>שגיאה בנתונים.</p>';
    }} catch (err) {{
      document.getElementById('table-current-week').innerHTML = '<p>שגיאה בנתונים.</p>';
      document.getElementById('table-next-week').innerHTML = '<p>שגיאה בנתונים.</p>';
    }}
  }});
  evtSource.onerror = function() {{
    evtSource.close();
    if (btn) btn.disabled = false;
    if (statusEl) statusEl.textContent = '';
    document.getElementById('table-current-week').innerHTML = '<p>שגיאה בחיבור.</p>';
    document.getElementById('table-next-week').innerHTML = '<p>שגיאה בחיבור.</p>';
  }};
}}

function refresh(kind) {{
  setTable(kind, 'מרענן...');
  fetch('/api/refresh/' + kind, {{ method: 'POST' }})
    .then(r => r.json())
    .then(d => {{
      setTable(kind, d.html || d.error || '');
      if (kind === 'diffs') {{
        if (d.last_saved != null) {{
          const el = document.getElementById('last-saved');
          if (el) el.textContent = d.last_saved;
        }}
        if (d.last_checked != null) {{
          const el = document.getElementById('last-checked');
          if (el) el.textContent = d.last_checked;
        }}
      }}
    }})
    .catch(e => {{
      setTable(kind, '<p>שגיאה: ' + e + '</p>');
    }});
}}

function saveAsDefault() {{
  const btn = document.getElementById('btn-save-default');
  if (btn) btn.disabled = true;
  fetch('/api/save-as-default', {{ method: 'POST' }})
    .then(r => r.json())
    .then(d => {{
      if (d.error) {{
        document.getElementById('table-diffs').innerHTML = '<p>שגיאה: ' + d.error + '</p>';
      }} else {{
        document.getElementById('table-diffs').innerHTML = d.html || '<p>אין הבדלים.</p>';
        if (d.last_saved != null) {{
          const el = document.getElementById('last-saved');
          if (el) el.textContent = d.last_saved;
        }}
      }}
      if (btn) btn.disabled = false;
    }})
    .catch(e => {{
      document.getElementById('table-diffs').innerHTML = '<p>שגיאה: ' + e + '</p>';
      if (btn) btn.disabled = false;
    }});
}}

loadDiffsState();
loadTable('current_week');
loadTable('next_week');
</script>
</body>
</html>"""
    return html


def _tables_page(title: str, content: str) -> str:
    """Render a full page with back link, title, and table content."""
    return f"""<!DOCTYPE html>
<html dir="rtl" lang="he">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} – משחקי כדורסל</title>
<style>
body {{ font-family: Arial, sans-serif; margin: 20px; background: #f5f5f5; }}
h1 {{ color: #333; border-bottom: 2px solid #333; padding-bottom: 8px; }}
{TABLE_CSS}
.nav {{ margin-bottom: 16px; }}
.nav a {{ color: #2196F3; text-decoration: none; }}
.nav a:hover {{ text-decoration: underline; }}
</style>
</head>
<body>
<div class="nav"><a href="/">← חזרה לדף הבית</a></div>
<h1>{title}</h1>
{content}
</body>
</html>"""


@app.route("/game-schedules")
def game_schedules_page():
    """Page showing all game schedules (from saved CSV), ordered: Aluf, A, B, C, D, Women Aluf, Women B."""
    try:
        content = get_game_schedules_html()
    except Exception as e:
        content = f"<p>שגיאה: {e}</p>"
    return _tables_page("תכנית משחקים – כל הליגות", content)


@app.route("/league-tables")
def league_tables_page():
    """Page showing all league tables (from saved CSV), same order."""
    try:
        content = get_league_tables_html()
    except Exception as e:
        content = f"<p>שגיאה: {e}</p>"
    return _tables_page("דרוג ליגות", content)


@app.route("/mobileye-c-upcoming")
def mobileye_c_upcoming_page():
    """Page showing Mobileye C games that have not been played yet (score empty)."""
    try:
        content = get_mobileye_c_upcoming_html()
    except Exception as e:
        content = f"<p>שגיאה: {e}</p>"
    return _tables_page("מובילאיי ג – משחקים שטרם שוחקו", content)


@app.route("/team-upcoming")
def team_upcoming_page():
    """Page with dropdown of דרג ב teams; shows remaining (unplayed) games for selected team."""
    try:
        selected_team = request.args.get("team") or None
        if selected_team is not None:
            selected_team = selected_team.strip() or None
        content = get_team_upcoming_page_content(selected_team)
    except Exception as e:
        content = f"<p>שגיאה: {e}</p>"
    return _tables_page("משחקים שטרם שוחקו לפי קבוצה (דרג ב׳)", content)


@app.route("/api/diffs-state")
def api_diffs_state():
    """Return saved diffs state for page load (no scraping): last_saved, last_checked, html."""
    try:
        return jsonify(get_diffs_state())
    except Exception as e:
        return jsonify({"last_saved": None, "last_checked": None, "html": f"<p>שגיאה: {e}</p>"})


@app.route("/api/table/<kind>")
def api_table(kind):
    out = get_output_dir()
    try:
        if kind == "diffs":
            # Don't scrape; return saved state only (use GET /api/diffs-state for that)
            payload = get_diffs_state()
            return jsonify(payload)
        elif kind == "current_week":
            html = get_current_week_html()
        elif kind == "next_week":
            html = get_next_week_html()
        else:
            return jsonify({"error": "Unknown table"}), 400
        if kind != "diffs":
            return jsonify({"html": html})
    except Exception as e:
        return jsonify({"html": f"<p>שגיאה: {e}</p>", "error": str(e)})


def _sse_message(event: str, data: str) -> str:
    """Format a single Server-Sent Event (UTF-8, newline-safe)."""
    return f"event: {event}\ndata: {data}\n\n"


@app.route("/api/refresh/<kind>", methods=["POST"])
def api_refresh(kind):
    try:
        if kind == "diffs":
            html = refresh_diffs()
            now = datetime.now().strftime("%Y-%m-%d %H:%M")
            write_diffs_state(now, html)
            return jsonify({
                "html": html,
                "last_saved": get_last_saved_timestamp(),
                "last_checked": now,
            })
        elif kind == "current_week":
            html = refresh_current_week_and_save()
        elif kind == "next_week":
            html = refresh_next_week_and_save()
        else:
            return jsonify({"error": "Unknown table"}), 400
        return jsonify({"html": html})
    except Exception as e:
        return jsonify({"html": f"<p>שגיאה: {e}</p>", "error": str(e)})


@app.route("/api/save-as-default", methods=["POST"])
def api_save_as_default():
    """Scrape כדורסל_דרג_ב, save to CSV (new baseline), write last_save metadata, return diffs + last_saved."""
    try:
        out = get_output_dir()
        schedule_df, league_df = extract_tables_from_url(URL_1157)
        if schedule_df is None and league_df is None:
            return jsonify({"error": "לא הצלחנו לטעון נתונים מהאתר.", "html": ""})
        new_schedules = {LEAGUE_DIFF_KEY: schedule_df} if schedule_df is not None else {}
        new_league_tables = {LEAGUE_DIFF_KEY: league_df} if league_df is not None else {}
        save_tables_to_csv(new_schedules, new_league_tables, output_dir=out)
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        metadata_path = os.path.abspath(os.path.join(out, LAST_SAVE_METADATA))
        with open(metadata_path, "w", encoding="utf-8") as f:
            f.write(now + "\n")
        html = get_diffs_html()
        return jsonify({"html": html, "last_saved": now})
    except Exception as e:
        return jsonify({"error": str(e), "html": f"<p>שגיאה: {e}</p>"})


@app.route("/api/refresh/current_week/stream")
def stream_refresh_current_week():
    """Stream status updates while refreshing current week table."""
    out = get_output_dir()

    def generate():
        try:
            yield _sse_message("status", "מגלה ליגות...")
            links = discover_league_links(INDEX_URL)
            if not links:
                yield _sse_message("done", json.dumps({"html": "<p>לא נמצאו ליגות.</p>"}))
                return
            n = len(links)
            yield _sse_message("status", f"טוען טבלאות מ-{n} ליגות...")
            game_schedules, league_tables = process_league_links(links)
            yield _sse_message("status", "מחלץ משחקי השבוע...")
            current_week_games = extract_current_week_games(game_schedules)
            yield _sse_message("status", "שומר קבצים...")
            save_tables_to_csv(
                game_schedules, league_tables,
                current_week_games=current_week_games,
                output_dir=out,
            )
            if current_week_games is None or len(current_week_games) == 0:
                html = "<p>אין משחקים השבוע.</p>"
            else:
                html = tables_to_html_fragment([current_week_games], ["משחקי השבוע"])
            yield _sse_message("done", json.dumps({"html": html}))
        except Exception as e:
            yield _sse_message("done", json.dumps({"html": f"<p>שגיאה: {e}</p>"}))

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/refresh/next_week/stream")
def stream_refresh_next_week():
    """Stream status updates while refreshing next week table."""
    out = get_output_dir()

    def generate():
        try:
            yield _sse_message("status", "מגלה ליגות...")
            links = discover_league_links(INDEX_URL)
            if not links:
                yield _sse_message("done", json.dumps({"html": "<p>לא נמצאו ליגות.</p>"}))
                return
            n = len(links)
            yield _sse_message("status", f"טוען טבלאות מ-{n} ליגות...")
            game_schedules, league_tables = process_league_links(links)
            yield _sse_message("status", "מחלץ משחקי השבוע הבא...")
            next_week_games = extract_next_week_games(game_schedules)
            yield _sse_message("status", "שומר קבצים...")
            _, _, current_week_games, _, _ = load_tables_from_csv(out, quiet=True)
            save_tables_to_csv(
                game_schedules, league_tables,
                current_week_games=current_week_games,
                next_week_games=next_week_games,
                output_dir=out,
            )
            if next_week_games is None or len(next_week_games) == 0:
                html = "<p>אין משחקים בשבוע הבא.</p>"
            else:
                html = tables_to_html_fragment([next_week_games], ["משחקי השבוע הבא"])
            yield _sse_message("done", json.dumps({"html": html}))
        except Exception as e:
            yield _sse_message("done", json.dumps({"html": f"<p>שגיאה: {e}</p>"}))

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/refresh/both_weeks/stream")
def stream_refresh_both_weeks():
    """Scrape once, extract current and next week, save both, stream status and return both HTMLs in done."""
    out = get_output_dir()

    def generate():
        try:
            yield _sse_message("status", "מגלה ליגות...")
            links = discover_league_links(INDEX_URL)
            if not links:
                yield _sse_message("done", json.dumps({
                    "current_week": {"html": "<p>לא נמצאו ליגות.</p>"},
                    "next_week": {"html": "<p>לא נמצאו ליגות.</p>"},
                }))
                return
            n = len(links)
            yield _sse_message("status", f"טוען טבלאות מ-{n} ליגות...")
            game_schedules, league_tables = process_league_links(links)
            yield _sse_message("status", "מחלץ משחקי השבוע והשבוע הבא...")
            current_week_games = extract_current_week_games(game_schedules)
            next_week_games = extract_next_week_games(game_schedules)
            yield _sse_message("status", "שומר קבצים...")
            save_tables_to_csv(
                game_schedules,
                league_tables,
                current_week_games=current_week_games,
                next_week_games=next_week_games,
                output_dir=out,
            )
            html_current = (
                tables_to_html_fragment([current_week_games], ["משחקי השבוע"])
                if current_week_games is not None and len(current_week_games) > 0
                else "<p>אין משחקים השבוע.</p>"
            )
            html_next = (
                tables_to_html_fragment([next_week_games], ["משחקי השבוע הבא"])
                if next_week_games is not None and len(next_week_games) > 0
                else "<p>אין משחקים בשבוע הבא.</p>"
            )
            yield _sse_message("done", json.dumps({
                "current_week": {"html": html_current},
                "next_week": {"html": html_next},
            }))
        except Exception as e:
            err = f"<p>שגיאה: {e}</p>"
            yield _sse_message("done", json.dumps({
                "current_week": {"html": err},
                "next_week": {"html": err},
            }))

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


if __name__ == "__main__":
    import socket
    print("Tables saved in:", get_output_dir())
    print("On this computer:  http://127.0.0.1:5000")
    try:
        # Show LAN IP so other devices can connect
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            lan_ip = s.getsockname()[0]
        print("From other computers: http://{}:5000".format(lan_ip))
    except Exception:
        print("From other computers: http://<this-machine-IP>:5000")
    app.run(host="0.0.0.0", port=5000, debug=False)
