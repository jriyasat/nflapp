#!/usr/bin/env python
"""
Scratch: sweep market_weight, run YPP vs EPA at each, same ypp/elo split
ratio as live config (so only market_weight moves). Shows where (if
anywhere) EPA's better standalone fit translates into better picks.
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

# live internal split between ypp/elo within the non-market portion
_internal_total = wf.YPP_WEIGHT + wf.ELO_WEIGHT
NM_YPP = wf.YPP_WEIGHT / _internal_total
NM_ELO = wf.ELO_WEIGHT / _internal_total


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


weights = [0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.85]
models = {"YPP": YPPModel(), "EPA": EPAModel()}

print(f"{'mw':>5} | {'model':>5} | {'n_picks':>7} | {'win%':>6} | {'roi%':>6} | {'avg_edge':>8}")
for mw in weights:
    nm = 1.0 - mw
    for name, model in models.items():
        res = wf.evaluate_config(games, model, market_line_fn,
                                  mw, nm, NM_YPP, NM_ELO, threshold=2.0)
        print(f"{mw:5.2f} | {name:>5} | {res['n_picks']:7d} | "
              f"{res['win_pct']:6.1f} | {res['roi']:6.1f} | {res['avg_edge']:8.2f}")
