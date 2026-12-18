#!/usr/bin/env python
"""
Validate V2 integrity before deployment.
Checks:
1. Sentiment scores for current week exist in Turso.
2. tuning_history.csv has sides_win_pct column and non‑zero rows.
3. YPP coefficients file exists and age ≤30 days.
4. model_weights.json contains all expected keys.
5. Admin container can reach Turso (team_ypp_history).
"""

import os
import sys
import json
import csv
import pandas as pd
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import data as dl
import db

def check_sentiment():
    """Current‑week sentiment scores must exist in Turso."""
    try:
        games = dl.load_games()
        season, week = dl.current_season_week(games)
    except Exception as e:
        return False, f"Cannot load games: {e}"
    key = f"sentiment_{season}_{week}"
    raw, _ = db.cache_get(key)
    if raw is None:
        return False, f"No sentiment scores for {season}‑{week}"
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            return False, f"Sentiment data malformed (not dict)"
        # Check that it's not the fake neutral placeholder
        if data.get('confidence') == 0.0 and data.get('morale') == 0.0 and data.get('controversy') == 0.0:
            return False, "Sentiment data is fake neutral placeholder"
        return True, f"Sentiment scores found ({len(data)} teams)"
    except Exception as e:
        return False, f"Sentiment parse error: {e}"

def check_tuning_history():
    """tuning_history.csv must have sides_* columns and recent rows."""
    path = os.path.join(dl.BASE, "config", "tuning_history.csv")
    if not os.path.exists(path):
        return False, "tuning_history.csv missing"
    df = pd.read_csv(path)
    required = ["sides_win_pct", "sides_roi", "sides_clv", "sides_n_picks"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        return False, f"Missing columns: {missing}"
    if df.empty:
        return False, "tuning_history.csv empty"
    # At least one row with non‑zero sides_n_picks
    if (df["sides_n_picks"] == 0).all():
        return False, "All sides_n_picks are zero"
    return True, f"Tuning history ok ({len(df)} rows)"

def check_ypp_coefficients():
    """YPP coefficients must be ≤30 days old."""
    path = os.path.join(dl.CACHE, "model_fits", "ypp_coefficients.json")
    if not os.path.exists(path):
        return False, "ypp_coefficients.json missing"
    with open(path) as f:
        data = json.load(f)
    if "last_updated" not in data:
        return False, "last_updated field missing"
    try:
        ts = pd.Timestamp(data["last_updated"])
        age_days = (pd.Timestamp.now(tz=ts.tz) - ts).days
        if age_days > 30:
            return False, f"YPP coefficients stale ({age_days} days old)"
        return True, f"YPP coefficients fresh ({age_days} days)"
    except Exception as e:
        return False, f"Cannot parse timestamp: {e}"

def check_model_weights():
    """model_weights.json must contain expected keys."""
    path = os.path.join(dl.BASE, "config", "model_weights.json")
    if not os.path.exists(path):
        return False, "model_weights.json missing"
    with open(path) as f:
        data = json.load(f)
    required = ["market_weight", "ypp_weight", "elo_weight"]
    missing = [k for k in required if k not in data]
    if missing:
        return False, f"Missing keys: {missing}"
    # Ensure values are numeric
    for k in required:
        if not isinstance(data[k], (int, float)):
            return False, f"{k} is not numeric"
    return True, "Model weights ok"

def check_turso_connect():
    """Turso shared_cache must be reachable and have team_ypp_history."""
    raw, _ = db.cache_get("team_ypp_history")
    if raw is None:
        return False, "team_ypp_history missing from Turso"
    try:
        data = json.loads(raw)
        if not isinstance(data, list):
            return False, "team_ypp_history not a list"
        if len(data) == 0:
            return False, "team_ypp_history empty"
        return True, f"Turso connected ({len(data)} rows)"
    except Exception as e:
        return False, f"Turso parse error: {e}"

def main():
    print("🔍 NFL‑Edge V2 Integrity Check")
    print("=" * 50)
    checks = [
        ("Sentiment scores", check_sentiment),
        ("Tuning history", check_tuning_history),
        ("YPP coefficients", check_ypp_coefficients),
        ("Model weights", check_model_weights),
        ("Turso connectivity", check_turso_connect),
    ]
    all_ok = True
    for name, func in checks:
        ok, msg = func()
        status = "✅" if ok else "❌"
        print(f"{status} {name}: {msg}")
        if not ok:
            all_ok = False
    print("=" * 50)
    if all_ok:
        print("🎉 All checks passed. V2 is ready for deployment.")
        sys.exit(0)
    else:
        print("🚨 Integrity check failed. Do not deploy until fixed.")
        sys.exit(1)

if __name__ == "__main__":
    main()