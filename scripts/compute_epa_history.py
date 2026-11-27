#!/usr/bin/env python
"""
Compute EPA (expected points added) per team-week from nflverse play-by-play.
Mirrors compute_ypp_history.py's structure/output shape, but on EPA instead of
raw yards -- EPA accounts for down/distance/field position, which YPP ignores
(a 5-yard gain on 3rd-and-20 counts the same as 3rd-and-3 in YPP; not in EPA).

Output stored in Turso shared_cache as 'team_epa_history' (JSON array), same
convention as 'team_ypp_history', for epa_model.py to consume.
"""

import os
import sys
import json
import pandas as pd
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import data as dl
import db

PBP_URL = "https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_%d.csv.gz"
PBP_CACHE_H = 24 * 7  # historical seasons don't change; current season refreshes weekly


def compute_epa_for_season(year):
    """Aggregate offensive/defensive EPA-per-play per team-week for one season."""
    raw_path = os.path.join(dl.CACHE, f"raw_pbp_epa_{year}.csv.gz")
    if not dl._fresh(raw_path, PBP_CACHE_H * 3600):
        print(f"Downloading PBP {year}...")
        try:
            import requests
            r = requests.get(PBP_URL % year, timeout=120)
            r.raise_for_status()
            tmp = raw_path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(r.content)
            os.replace(tmp, raw_path)
        except Exception as e:
            print(f"Download failed for {year}: {e}")
            if not os.path.exists(raw_path):
                return pd.DataFrame()
    else:
        print(f"Using cached PBP {year}")

    try:
        raw = pd.read_csv(raw_path, compression="gzip", low_memory=False,
                          usecols=lambda c: c in ("season", "week", "season_type", "posteam",
                                                   "defteam", "play_type", "epa", "success"))
    except Exception as e:
        print(f"Failed to read PBP {year}: {e}")
        return pd.DataFrame()

    # scrimmage plays only -- same scope as YPP's filter (excludes kickoffs/punts/
    # kneels/spikes, which are EPA-noisy and not what "offense is good" means)
    reg = raw[(raw.season_type == "REG") & raw.epa.notna() &
              raw.play_type.isin(["pass", "run"])].copy()
    if reg.empty:
        print(f"No regular season scrimmage plays for {year}")
        return pd.DataFrame()

    reg["posteam"] = reg["posteam"].astype(str)
    reg["defteam"] = reg["defteam"].astype(str)

    off = reg.groupby(["season", "week", "posteam"]).agg(
        off_epa_sum=("epa", "sum"), off_plays=("epa", "count"),
        off_success=("success", "mean")
    ).reset_index().rename(columns={"posteam": "team"})
    off["off_epa"] = off["off_epa_sum"] / off["off_plays"].replace(0, np.nan)

    def_ = reg.groupby(["season", "week", "defteam"]).agg(
        def_epa_sum=("epa", "sum"), def_plays=("epa", "count"),
        def_success_allowed=("success", "mean")
    ).reset_index().rename(columns={"defteam": "team"})
    def_["def_epa"] = def_["def_epa_sum"] / def_["def_plays"].replace(0, np.nan)

    merged = pd.merge(off, def_, on=["season", "week", "team"], how="outer")
    merged["net_epa"] = merged["off_epa"] - merged["def_epa"]  # def_epa: + = defense lets up value
    merged["team"] = merged["team"].str.upper().replace({"LA": "LAR"})

    games = dl.load_games()
    games["game_date"] = pd.to_datetime(games["gameday"])
    home = games[["season", "week", "home_team", "game_date"]].rename(columns={"home_team": "team"})
    away = games[["season", "week", "away_team", "game_date"]].rename(columns={"away_team": "team"})
    date_map = pd.concat([home, away], ignore_index=True).drop_duplicates(
        subset=["season", "week", "team"], keep="first")
    date_map["team"] = date_map["team"].str.upper().replace({"LA": "LAR"})

    merged = merged.merge(date_map, on=["season", "week", "team"], how="left")
    merged["date"] = merged["game_date"].dt.date

    merged = merged[["season", "week", "team", "off_epa", "def_epa", "net_epa",
                     "off_success", "def_success_allowed", "off_plays", "def_plays", "date"]]
    print(f"Computed EPA for {year}: {len(merged)} team-game rows")
    return merged


def main(years=(2021, 2022, 2023, 2024, 2025, 2026)):
    all_rows = []
    for yr in years:
        df = compute_epa_for_season(yr)
        if not df.empty:
            all_rows.append(df)
    if not all_rows:
        print("No data computed.")
        return

    full = pd.concat(all_rows, ignore_index=True)
    records = full.replace({np.nan: None}).to_dict(orient="records")
    for r in records:
        if r.get("date"):
            r["date"] = r["date"].isoformat()

    raw = json.dumps(records)
    db.cache_set("team_epa_history", raw)
    print(f"Uploaded {len(records)} team-game rows to shared_cache 'team_epa_history'")

    backup_path = os.path.join(dl.CACHE, "team_epa_history.json")
    with open(backup_path, "w") as f:
        json.dump(records, f, indent=2)
    print(f"Local backup saved to {backup_path}")
    print("\nSample row:")
    print(json.dumps(records[0], indent=2))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--years", nargs="+", type=int, default=[2021, 2022, 2023, 2024, 2025, 2026])
    args = parser.parse_args()
    main(tuple(args.years))
