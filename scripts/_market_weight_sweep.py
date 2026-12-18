"""One-off: sweep market_weight to check if the live 0.85 is justified.
Reuses walk_forward_sides.py's evaluate_config unchanged -- no model code touched.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import data as dl
import predictor as pr
from ypp_model import YPPModel
import scripts.walk_forward_sides as wf

games = dl.load_games()
ypp_model = YPPModel()

def market_line_fn(game_row):
    import pandas as pd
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

# current live ypp/elo split (normalized), held fixed -- only market_weight varies
_, _, ypp_w, elo_w = wf.load_weights()
print(f"live ypp_weight={ypp_w:.3f} elo_weight={elo_w:.3f} (within non-market blend)\n")

print(f"{'market_weight':>13} | {'n_picks':>7} | {'win%':>6} | {'roi%':>6} | {'avg_edge':>8}")
for mw in [0.0, 0.3, 0.5, 0.7, 0.85, 1.0]:
    res = wf.evaluate_config(games, ypp_model, market_line_fn,
                              market_weight=mw, nonmarket_weight=1.0 - mw,
                              ypp_weight=ypp_w, elo_weight=elo_w, threshold=2.0)
    print(f"{mw:>13.2f} | {res['n_picks']:>7} | {res['win_pct']:>6.1f} | {res['roi']:>6.1f} | {res['avg_edge']:>8.2f}")
