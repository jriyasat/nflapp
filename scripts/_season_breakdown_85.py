import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import data as dl
import predictor as pr
from ypp_model import YPPModel
import scripts.walk_forward_sides as wf
import pandas as pd

games = dl.load_games()
ypp_model = YPPModel()

def market_line_fn(game_row):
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

_, _, ypp_w, elo_w = wf.load_weights()
res = wf.evaluate_config(games, ypp_model, market_line_fn,
                          market_weight=0.85, nonmarket_weight=0.15,
                          ypp_weight=ypp_w, elo_weight=elo_w, threshold=2.0)
df = res["full_df"]
print(f"Total games evaluated (2021-2026): {len(df)}")
print(df.groupby("season").size().rename("n_games"))
print()
df["is_pick"] = df["edge"].abs() >= 2.0
by_season = df.groupby("season").agg(n_games=("edge", "size"), n_picks=("is_pick", "sum"),
                                      avg_abs_edge=("edge", lambda s: s.abs().mean()))
print(by_season)
print()
picks = df[df["is_pick"]]
print("All picks (any season) at threshold 2.0, market_weight=0.85:")
print(picks[["season", "week", "edge", "pick_home"]].to_string())
