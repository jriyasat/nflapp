#!/usr/bin/env python
"""
Fit linear model: net EPA/play differential vs. closing spread.
Numpy-only (no sklearn/matplotlib -- those aren't in requirements.txt or the
container; fit_ypp_model_from_cache.py needs both and can't currently run here,
don't repeat that mistake). Mirrors its output shape (alpha/beta/mae/rmse/r2)
so epa_model.py and ypp_model.py stay drop-in comparable.
"""
import os
import sys
import json
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import data as dl
import db


def load_team_epa_history():
    raw, _ = db.cache_get('team_epa_history')
    if raw is None:
        backup_path = os.path.join(dl.CACHE, 'team_epa_history.json')
        if os.path.exists(backup_path):
            with open(backup_path) as f:
                raw = f.read()
        else:
            raise ValueError('team_epa_history not found in cache or local backup')
    df = pd.DataFrame(json.loads(raw))
    if 'date' in df.columns:
        df['date'] = pd.to_datetime(df['date']).dt.date
    for col in ['season', 'week', 'off_epa', 'def_epa', 'net_epa']:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')
    return df


def merge_epa_games(epa_df, games_df):
    team_map = epa_df.set_index(['season', 'week', 'team'])['net_epa'].to_dict()
    def _get(row, col):
        t = str(row[col]).upper()
        t = 'LAR' if t == 'LA' else t
        return team_map.get((row['season'], row['week'], t), np.nan)
    games_df = games_df.copy()
    games_df['home_net_epa'] = games_df.apply(lambda r: _get(r, 'home_team'), axis=1)
    games_df['away_net_epa'] = games_df.apply(lambda r: _get(r, 'away_team'), axis=1)
    return games_df.dropna(subset=['home_net_epa', 'away_net_epa', 'spread_line'])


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

    print("Loading team_epa_history...")
    epa_df = load_team_epa_history()
    print(f"Loaded {len(epa_df)} team-week rows")

    games = dl.load_games()
    games = games[games['game_type'].isin(['REG', 'POST'])][
        ['season', 'week', 'home_team', 'away_team', 'spread_line']]

    merged = merge_epa_games(epa_df, games)
    print(f"Merged dataset: {len(merged)} games")
    if merged.empty:
        print("No overlapping games. Exiting.")
        sys.exit(1)

    merged['strength_diff'] = merged['home_net_epa'] - merged['away_net_epa']
    alpha, beta, mae, rmse, r2, n = fit_ols(merged['strength_diff'], merged['spread_line'])

    print("\n--- Regression results (net EPA/play diff vs closing spread) ---")
    print(f"Alpha (intercept): {alpha:.4f}")
    print(f"Beta (coefficient): {beta:.4f}")
    print(f"MAE: {mae:.3f}")
    print(f"RMSE: {rmse:.3f}")
    print(f"R2: {r2:.4f}")
    print(f"Sample size: {n}")

    coeffs = {'alpha': alpha, 'beta': beta, 'mae': mae, 'rmse': rmse, 'r2': r2,
             'n_samples': n, 'last_updated': pd.Timestamp.now().isoformat()}
    json_path = os.path.join(out_dir, "epa_coefficients.json")
    with open(json_path, 'w') as f:
        json.dump(coeffs, f, indent=2)
    print(f"Coefficients saved to {json_path}")
