#!/usr/bin/env python
"""
Scratch: isolate YPP/EPA's effect by sweeping the internal non-market split
(ypp_weight vs elo_weight) at fixed market_weight values, instead of moving
market_weight (which left elo_weight=0.75 dominating the non-market slice
every time -- see _epa_vs_ypp_sweep.py). 0.0 = pure ELO, 1.0 = pure YPP/EPA.
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import data as dl
import scripts.walk_forward_sides as wf
from ypp_model import YPPModel
from epa_model import EPAModel

games = dl.load_games()


def market_line_fn(game_row):
    import predictor as pr
    books = dl.cached_sgo_lines()
    if books:
        away_long = wf.ABBR_TO_LONG.get(game_row["away_team"].upper())
        home_long = wf.ABBR_TO_LONG.get(game_row["home_team"].upper())
        if away_long and home_long:
            key = (away_long, home_long)
            if key in books:
                market = pr.consensus(books[key])
                if market.get("home_spread") is not None:
                    return market["home_spread"], "books"
    if pd.notna(game_row.get("spread_line")):
        return -float(game_row["spread_line"]), "nflverse"
    return None, "none"


market_weights = [0.50, 0.60]
nm_ypp_splits = [0.0, 0.25, 0.5, 0.75, 1.0]
models = {"YPP": YPPModel(), "EPA": EPAModel()}

print(f"{'mw':>5} | {'nm_ypp':>6} | {'model':>5} | {'n_picks':>7} | {'win%':>6} | {'roi%':>6} | {'avg_edge':>8}")
for mw in market_weights:
    nm = 1.0 - mw
    for nm_ypp in nm_ypp_splits:
        nm_elo = 1.0 - nm_ypp
        for name, model in models.items():
            res = wf.evaluate_config(games, model, market_line_fn,
                                      mw, nm, nm_ypp, nm_elo, threshold=2.0)
            print(f"{mw:5.2f} | {nm_ypp:6.2f} | {name:>5} | {res['n_picks']:7d} | "
                  f"{res['win_pct']:6.1f} | {res['roi']:6.1f} | {res['avg_edge']:8.2f}")
