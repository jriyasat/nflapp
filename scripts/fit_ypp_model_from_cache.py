#!/usr/bin/env python
"""
Fit linear model: yards-per-play differential vs. closing spread.
Numpy-only (no sklearn/matplotlib -- not in requirements.txt or the
container; see fit_epa_model.py, which this mirrors in output shape
(alpha/beta/mae/rmse/r2) so epa_model.py and ypp_model.py stay drop-in
comparable).
"""
import os
import sys
import json
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import data as dl
import db


def load_team_ypp_history():
    raw, _ = db.cache_get('team_ypp_history')
    if raw is None:
        backup_path = os.path.join(dl.CACHE, 'team_ypp_history.json')
        if os.path.exists(backup_path):
            with open(backup_path) as f:
                raw = f.read()
        else:
            raise ValueError('team_ypp_history not found in cache or local backup')
    df = pd.DataFrame(json.loads(raw))
    if 'date' in df.columns:
        df['date'] = pd.to_datetime(df['date']).dt.date
    for col in ['season', 'week', 'off_yards', 'off_plays', 'def_yards_allowed', 'def_plays', 'off_ypp', 'def_ypp', 'net_ypp']:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')
    return df


def merge_ypp_games(ypp_df, games_df):
    team_map = ypp_df.set_index(['season', 'week', 'team'])['net_ypp'].to_dict()
    def _get(row, col):
        t = str(row[col]).upper()
        t = 'LAR' if t == 'LA' else t
        return team_map.get((row['season'], row['week'], t), np.nan)
    games_df = games_df.copy()
    games_df['home_net_ypp'] = games_df.apply(lambda r: _get(r, 'home_team'), axis=1)
    games_df['away_net_ypp'] = games_df.apply(lambda r: _get(r, 'away_team'), axis=1)
    return games_df.dropna(subset=['home_net_ypp', 'away_net_ypp', 'spread_line'])


def fit_ols(x, y):
    """Closed-form simple OLS: y = alpha + beta*x. No sklearn needed."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    beta, alpha = np.polyfit(x, y, 1)
    y_pred = alpha + beta * x
    resid = y - y_pred
    ss_res = np.sum(resid ** 2)
    ss_tot = np.sum((y - y.mean()) ** 2)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
    mae = np.mean(np.abs(resid))
    rmse = np.sqrt(np.mean(resid ** 2))
    return alpha, beta, mae, rmse, r2, len(x)


if __name__ == "__main__":
    out_dir = os.path.join(dl.CACHE, "model_fits")
    os.makedirs(out_dir, exist_ok=True)

    print("[10%] Loading team_ypp_history from cache...", flush=True)
    ypp_df = load_team_ypp_history()
    print(f"[25%] Loaded {len(ypp_df)} team-week rows", flush=True)

    print("[30%] Loading games.csv (fetches fresh data if cache is stale, can be slow)...", flush=True)
    games = dl.load_games()
    games = games[games['game_type'].isin(['REG', 'POST'])][
        ['season', 'week', 'home_team', 'away_team', 'spread_line']]
    print(f"[60%] Games loaded: {len(games)} rows", flush=True)

    print("[70%] Merging YPP stats onto games...", flush=True)
    merged = merge_ypp_games(ypp_df, games)
    print(f"[80%] Merged dataset: {len(merged)} games", flush=True)
    if merged.empty:
        print("No overlapping games. Exiting.", flush=True)
        sys.exit(1)

    print("[90%] Fitting OLS regression...", flush=True)
    merged['strength_diff'] = merged['home_net_ypp'] - merged['away_net_ypp']
    alpha, beta, mae, rmse, r2, n = fit_ols(merged['strength_diff'], merged['spread_line'])

    print("[95%] Done fitting. Writing coefficients...", flush=True)
    print("\n--- Regression results (net YPP diff vs closing spread) ---")
    print(f"Alpha (intercept): {alpha:.4f}")
    print(f"Beta (coefficient): {beta:.4f}")
    print(f"MAE: {mae:.3f}")
    print(f"RMSE: {rmse:.3f}")
    print(f"R2: {r2:.4f}")
    print(f"Sample size: {n}")

    coeffs = {'alpha': alpha, 'beta': beta, 'mae': mae, 'rmse': rmse, 'r2': r2,
             'n_samples': n, 'last_updated': pd.Timestamp.now().isoformat()}
    json_path = os.path.join(out_dir, "ypp_coefficients.json")
    with open(json_path, 'w') as f:
        json.dump(coeffs, f, indent=2)
    print(f"Coefficients saved to {json_path}")
