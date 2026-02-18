#!/usr/bin/env python3
"""
Build and print/save דרג ב on-court standings (excludes 20-0 technical wins/losses).
Uses saved game_schedule_*.csv files (no scraping). Can be run via:
  uv run python run_dereg_b_standings.py
Or use VS Code launch: "Python: run_dereg_b_standings.py"
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scrape_tables import get_dereg_b_on_court_standings


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    df = get_dereg_b_on_court_standings(script_dir, quiet=False)
    if df is None or len(df) == 0:
        print("No דרג ב schedule or no on-court games found. Save CSV for דרג ב first.")
        return

    print("\nדרג ב – טבלת ניצחונות (משחקים במגרש בלבד, ללא 20-0)")
    print(df.to_string(index=False))

    out_path = os.path.join(script_dir, "dereg_b_on_court_standings.csv")
    df.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"\nSaved to {out_path}")


if __name__ == "__main__":
    main()
