#!/usr/bin/env python3
"""
Run Mobileye C upcoming games (not yet played). Loads from CSV in script directory,
generates HTML and opens in browser. Can be run via: uv run python run_mobileye_c_upcoming.py
Or use VS Code launch: "Python: run_mobileye_c_upcoming.py"
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scrape_tables import get_team_upcoming_games, get_teams_in_dereg_b

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    teams = get_teams_in_dereg_b(script_dir, quiet=False)
    print(teams)
    df_out = get_team_upcoming_games(script_dir, "מובילאיי ג", quiet=False)
    if df_out is None or len(df_out) == 0:
        print("אין משחקים של מובילאיי ג שטרם שוחקו.")
        return
    print(len(df_out))
    print(df_out.iloc[0])
    print(df_out.iloc[1])

if __name__ == "__main__":
    main()
