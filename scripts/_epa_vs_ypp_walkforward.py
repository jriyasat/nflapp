#!/usr/bin/env python
"""
Scratch: walk-forward backtest YPP vs EPA at live blend weights, same
threshold/scoring as walk_forward_sides.py. EPAModel.predict_spread has
the same signature as YPPModel's, so it drops into evaluate_config() unchanged.
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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
    import pandas as pd
    if pd.notna(game_row.get("spread_line")):
        return -float(game_row["spread_line"]), "nflverse"
    return None, "none"


for name, model in [("YPP", YPPModel()), ("EPA", EPAModel())]:
    res = wf.evaluate_config(games, model, market_line_fn,
                              wf.MARKET_WEIGHT, wf.NONMARKET_WEIGHT,
                              wf.YPP_WEIGHT, wf.ELO_WEIGHT, threshold=2.0)
    print(f"\n--- {name} (market_weight={wf.MARKET_WEIGHT}) ---")
    print(f"Games: {res['n_games']}  Picks: {res['n_picks']}")
    if res['n_picks']:
        print(f"Win%: {res['win_pct']:.1f}  ROI: {res['roi']:.1f}%  Avg edge: {res['avg_edge']:.2f}")
