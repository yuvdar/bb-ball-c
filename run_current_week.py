#!/usr/bin/env python3
"""
Load game schedules from CSV and run extract_games_for_week_range for this week.
Uses saved game_schedule_*.csv files (no scraping). Can be run via:
  uv run python run_current_week.py
Or use VS Code launch: "Python: run_current_week.py"
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scrape_tables import (
    load_tables_from_csv,
    get_current_week_range,
    extract_games_for_week_range,
)


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    game_schedules, _, _, _, failed = load_tables_from_csv(script_dir, quiet=False)
    if failed:
        print(f"Warning: {len(failed)} file(s) failed to load.")
    if not game_schedules:
        print("No game schedules loaded. Run the scraper and save CSVs first.")
        return

    sunday, wednesday = get_current_week_range()
    df = extract_games_for_week_range(
        game_schedules, sunday, wednesday, "current week"
    )
    if df is None or len(df) == 0:
        print("No games in current week range.")
        return

    print(f"\nCurrent week games: {len(df)} row(s)")
    print(df.to_string())

    out_path = os.path.join(script_dir, "current_week_all_games.csv")
    df.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"\nSaved to {out_path}")


if __name__ == "__main__":
    main()
