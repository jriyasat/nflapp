"""
EPA (expected points added) differential model for NFL spread prediction.
Same architecture as ypp_model.py's YPPModel -- rolling last-4-game net EPA/play
differential, fitted via linear regression against historical closing spreads.
EPA accounts for down/distance/field position (YPP doesn't), so it's a
candidate upgrade/complement to the YPP signal, not a replacement by default --
validate both head-to-head before changing live weights (see PENDING-CHANGES.md).
"""

import os
import json
import pandas as pd
import db


class EPAModel:
    def __init__(self, coeff_path=None):
        if coeff_path is None:
            coeff_path = os.path.join(
                os.path.dirname(__file__), "data", "model_fits", "epa_coefficients.json"
            )
        with open(coeff_path, 'r') as f:
            coeff = json.load(f)
        self.alpha = coeff.get('alpha', 0.0)
        self.beta = coeff.get('beta', 0.0)
        self.r_squared = coeff.get('r2', 0.0)
        self.training_n = coeff.get('n_samples', 0)

    def _load_team_stats(self):
        raw, _ = db.cache_get('team_epa_history')
        if raw is None:
            return pd.DataFrame()
        try:
            rows = json.loads(raw)
        except Exception:
            return pd.DataFrame()
        df = pd.DataFrame(rows)
        if 'date' in df.columns:
            df['date'] = pd.to_datetime(df['date']).dt.date
        return df

    def get_team_epa_stats(self, team, date=None):
        """Rolling last-4-game average net EPA/play (off_epa - def_epa_allowed)
        for a team, using only games strictly before `date`."""
        df = self._load_team_stats()
        if df.empty:
            return 0.0, 0
        mask = df['team'] == team.upper()
        if date is not None and 'date' in df.columns:
            mask &= df['date'] < pd.to_datetime(date).date()
        team_df = df[mask].sort_values('date', ascending=False).head(4)
        if team_df.empty:
            return 0.0, 0
        return team_df['net_epa'].mean(), len(team_df)

    def predict_spread(self, away_team, home_team, date=None):
        """Predicted spread from home perspective (negative = home favored)."""
        away_net, away_n = self.get_team_epa_stats(away_team, date)
        home_net, home_n = self.get_team_epa_stats(home_team, date)
        if away_n == 0 or home_n == 0:
            epa_diff = 0.0
        else:
            epa_diff = home_net - away_net
        return -(self.alpha + self.beta * epa_diff)
