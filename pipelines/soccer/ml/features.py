"""Leak-free rolling feature engineering, Club Elo ratings, and per-team state snapshots."""

from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

STATS_FEATURES = [
    "elo_diff",
    "elo_home",
    "elo_away",
    "h_ppg_5",
    "a_ppg_5",
    "ppg_5_diff",
    "h_ppg_10",
    "a_ppg_10",
    "h_home_ppg_8",
    "a_away_ppg_8",
    "h_gf_5",
    "h_ga_5",
    "a_gf_5",
    "a_ga_5",
    "h_gf_10",
    "h_ga_10",
    "a_gf_10",
    "a_ga_10",
    "h_xg_5",
    "h_xga_5",
    "a_xg_5",
    "a_xga_5",
    "h_xg_10",
    "h_xga_10",
    "a_xg_10",
    "a_xga_10",
    "xg_diff_5",
    "xg_diff_10",
    "combined_xg_5",
    "combined_xg_10",
    "combined_goals_5",
    "combined_goals_10",
    "h_xg_overperf_10",
    "a_xg_overperf_10",
    "h_sot_5",
    "a_sot_5",
    "h_sot_against_5",
    "a_sot_against_5",
    "h_shots_5",
    "a_shots_5",
    "h_corners_5",
    "a_corners_5",
    "h_btts_rate_10",
    "a_btts_rate_10",
    "combined_btts_rate_10",
    "h_over25_rate_10",
    "a_over25_rate_10",
    "combined_over25_rate_10",
    "h_cs_rate_10",
    "a_cs_rate_10",
    "h_fts_rate_10",
    "a_fts_rate_10",
    "h_rest_days",
    "a_rest_days",
    "rest_diff",
    "h_games_14d",
    "a_games_14d",
    "league_avg_goals",
    "h2h_avg_goals",
]

ODDS_FEATURES = [
    "mkt_prob_h",
    "mkt_prob_d",
    "mkt_prob_a",
    "mkt_prob_over25",
]

ALL_FEATURES = STATS_FEATURES + ODDS_FEATURES

LEAGUE_PRIOR_GOALS = {
    "EPL": 2.92,
    "LALIGA": 2.62,
    "SERIEA": 2.60,
    "BUNDESLIGA": 3.15,
    "LIGUE1": 2.72,
    "UCL": 3.05,
    "UEL": 2.92,
}


class TeamTracker:
    """Tracks chronologically updated team match history and Elo ratings with zero lookahead."""

    def __init__(self) -> None:
        self.elo: dict[str, float] = defaultdict(lambda: 1500.0)
        self.history: dict[str, list[dict]] = defaultdict(list)
        self.h2h: dict[tuple[str, str], list[dict]] = defaultdict(list)
        self.last_season_seen: dict[str, str] = {}
        self.league_goals: dict[str, deque] = defaultdict(lambda: deque(maxlen=120))

    def _regress_elo_if_new_season(self, team: str, season: str) -> None:
        prev = self.last_season_seen.get(team)
        if prev is not None and prev != season:
            self.elo[team] = 1500.0 + 0.78 * (self.elo[team] - 1500.0)
        self.last_season_seen[team] = season

    def _window_stats(self, matches: list[dict], n: int) -> dict[str, float]:
        sub = matches[-n:] if matches else []
        if not sub:
            return {
                "ppg": 1.35, "gf": 1.35, "ga": 1.35, "xg": 1.35, "xga": 1.35,
                "shots": 12.0, "sot": 4.2, "sot_a": 4.2, "corners": 5.0,
                "btts": 0.52, "over25": 0.52, "cs": 0.28, "fts": 0.25, "xg_overperf": 0.0,
            }
        gf = float(np.mean([m["gf"] for m in sub]))
        ga = float(np.mean([m["ga"] for m in sub]))
        xg = float(np.mean([m["xg"] for m in sub]))
        xga = float(np.mean([m["xga"] for m in sub]))
        return {
            "ppg": float(np.mean([m["pts"] for m in sub])),
            "gf": gf,
            "ga": ga,
            "xg": xg,
            "xga": xga,
            "shots": float(np.mean([m["shots"] for m in sub])),
            "sot": float(np.mean([m["sot"] for m in sub])),
            "sot_a": float(np.mean([m["sot_a"] for m in sub])),
            "corners": float(np.mean([m["corners"] for m in sub])),
            "btts": float(np.mean([1.0 if (m["gf"] > 0 and m["ga"] > 0) else 0.0 for m in sub])),
            "over25": float(np.mean([1.0 if (m["gf"] + m["ga"] > 2.5) else 0.0 for m in sub])),
            "cs": float(np.mean([1.0 if m["ga"] == 0 else 0.0 for m in sub])),
            "fts": float(np.mean([1.0 if m["gf"] == 0 else 0.0 for m in sub])),
            "xg_overperf": gf - xg,
        }

    def get_match_features(
        self,
        home: str,
        away: str,
        league: str,
        match_date: datetime | pd.Timestamp,
        season: str,
        odds_h: float | None = None,
        odds_d: float | None = None,
        odds_a: float | None = None,
        odds_o25: float | None = None,
        odds_u25: float | None = None,
    ) -> dict[str, float]:
        self._regress_elo_if_new_season(home, season)
        self._regress_elo_if_new_season(away, season)

        h_hist = self.history[home]
        a_hist = self.history[away]
        h_home_hist = [m for m in h_hist if m["is_home"]]
        a_away_hist = [m for m in a_hist if not m["is_home"]]

        h5 = self._window_stats(h_hist, 5)
        a5 = self._window_stats(a_hist, 5)
        h10 = self._window_stats(h_hist, 10)
        a10 = self._window_stats(a_hist, 10)
        hh8 = self._window_stats(h_home_hist, 8)
        aa8 = self._window_stats(a_away_hist, 8)

        ts = pd.Timestamp(match_date)
        if ts.tzinfo is not None:
            ts = ts.tz_localize(None)

        def rest_and_load(hist: list[dict]) -> tuple[float, float]:
            if not hist:
                return 7.0, 2.0
            last_dt = hist[-1]["date"]
            days = max(1.0, min(14.0, (ts - last_dt).total_seconds() / 86400.0))
            g14 = sum(1 for m in hist[-6:] if 0 < (ts - m["date"]).total_seconds() <= 14 * 86400)
            return float(days), float(g14)

        h_rest, h_g14 = rest_and_load(h_hist)
        a_rest, a_g14 = rest_and_load(a_hist)

        lg_q = self.league_goals[league]
        lg_avg = float(np.mean(lg_q)) if len(lg_q) >= 15 else LEAGUE_PRIOR_GOALS.get(league, 2.75)

        pair = tuple(sorted((home, away)))
        h2h_list = self.h2h[pair][-6:]
        h2h_avg = float(np.mean([m["total"] for m in h2h_list])) if h2h_list else lg_avg

        elo_h, elo_a = self.elo[home], self.elo[away]
        elo_exp_h = 1.0 / (1.0 + 10.0 ** ((elo_a - (elo_h + 55.0)) / 400.0))
        elo_d = max(0.16, 0.29 - 0.35 * abs(elo_exp_h - 0.5))
        elo_h_p = elo_exp_h * (1.0 - elo_d)
        elo_a_p = (1.0 - elo_exp_h) * (1.0 - elo_d)

        mkt_h, mkt_d, mkt_a = elo_h_p, elo_d, elo_a_p
        if odds_h and odds_d and odds_a and not any(np.isnan([odds_h, odds_d, odds_a])):
            if odds_h > 1.01 and odds_d > 1.01 and odds_a > 1.01:
                rh, rd, ra = 1.0 / odds_h, 1.0 / odds_d, 1.0 / odds_a
                s = rh + rd + ra
                mkt_h, mkt_d, mkt_a = rh / s, rd / s, ra / s

        mkt_o25 = 0.52
        if odds_o25 and odds_u25 and not any(np.isnan([odds_o25, odds_u25])):
            if odds_o25 > 1.01 and odds_u25 > 1.01:
                ro, ru = 1.0 / odds_o25, 1.0 / odds_u25
                mkt_o25 = ro / (ro + ru)

        return {
            "elo_diff": (elo_h + 55.0) - elo_a,
            "elo_home": elo_h,
            "elo_away": elo_a,
            "h_ppg_5": h5["ppg"],
            "a_ppg_5": a5["ppg"],
            "ppg_5_diff": h5["ppg"] - a5["ppg"],
            "h_ppg_10": h10["ppg"],
            "a_ppg_10": a10["ppg"],
            "h_home_ppg_8": hh8["ppg"],
            "a_away_ppg_8": aa8["ppg"],
            "h_gf_5": h5["gf"],
            "h_ga_5": h5["ga"],
            "a_gf_5": a5["gf"],
            "a_ga_5": a5["ga"],
            "h_gf_10": h10["gf"],
            "h_ga_10": h10["ga"],
            "a_gf_10": a10["gf"],
            "a_ga_10": a10["ga"],
            "h_xg_5": h5["xg"],
            "h_xga_5": h5["xga"],
            "a_xg_5": a5["xg"],
            "a_xga_5": a5["xga"],
            "h_xg_10": h10["xg"],
            "h_xga_10": h10["xga"],
            "a_xg_10": a10["xg"],
            "a_xga_10": a10["xga"],
            "xg_diff_5": (h5["xg"] - h5["xga"]) - (a5["xg"] - a5["xga"]),
            "xg_diff_10": (h10["xg"] - h10["xga"]) - (a10["xg"] - a10["xga"]),
            "combined_xg_5": (h5["xg"] + h5["xga"] + a5["xg"] + a5["xga"]) / 2.0,
            "combined_xg_10": (h10["xg"] + h10["xga"] + a10["xg"] + a10["xga"]) / 2.0,
            "combined_goals_5": (h5["gf"] + h5["ga"] + a5["gf"] + a5["ga"]) / 2.0,
            "combined_goals_10": (h10["gf"] + h10["ga"] + a10["gf"] + a10["ga"]) / 2.0,
            "h_xg_overperf_10": h10["xg_overperf"],
            "a_xg_overperf_10": a10["xg_overperf"],
            "h_sot_5": h5["sot"],
            "a_sot_5": a5["sot"],
            "h_sot_against_5": h5["sot_a"],
            "a_sot_against_5": a5["sot_a"],
            "h_shots_5": h5["shots"],
            "a_shots_5": a5["shots"],
            "h_corners_5": h5["corners"],
            "a_corners_5": a5["corners"],
            "h_btts_rate_10": h10["btts"],
            "a_btts_rate_10": a10["btts"],
            "combined_btts_rate_10": (h10["btts"] + a10["btts"]) / 2.0,
            "h_over25_rate_10": h10["over25"],
            "a_over25_rate_10": a10["over25"],
            "combined_over25_rate_10": (h10["over25"] + a10["over25"]) / 2.0,
            "h_cs_rate_10": h10["cs"],
            "a_cs_rate_10": a10["cs"],
            "h_fts_rate_10": h10["fts"],
            "a_fts_rate_10": a10["fts"],
            "h_rest_days": h_rest,
            "a_rest_days": a_rest,
            "rest_diff": h_rest - a_rest,
            "h_games_14d": h_g14,
            "a_games_14d": a_g14,
            "league_avg_goals": lg_avg,
            "h2h_avg_goals": h2h_avg,
            "mkt_prob_h": mkt_h,
            "mkt_prob_d": mkt_d,
            "mkt_prob_a": mkt_a,
            "mkt_prob_over25": mkt_o25,
        }

    def update(self, row: dict[str, Any]) -> None:
        home = row["home_team"]
        away = row["away_team"]
        hg = int(row["home_goals"])
        ag = int(row["away_goals"])
        dt = pd.Timestamp(row["date"])
        if dt.tzinfo is not None:
            dt = dt.tz_localize(None)
        lg = row["league"]
        season = row["season"]

        eh, ea = self.elo[home], self.elo[away]
        exp_h = 1.0 / (1.0 + 10.0 ** ((ea - (eh + 55.0)) / 400.0))
        act_h = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
        gd = abs(hg - ag)
        margin_mult = 1.0 if gd <= 1 else (1.5 if gd == 2 else (1.75 + (gd - 3) / 8.0))
        delta = 24.0 * margin_mult * (act_h - exp_h)
        self.elo[home] = eh + delta
        self.elo[away] = ea - delta

        h_pts = 3 if hg > ag else (1 if hg == ag else 0)
        a_pts = 3 if ag > hg else (1 if hg == ag else 0)
        h_res = "W" if hg > ag else ("D" if hg == ag else "L")
        a_res = "W" if ag > hg else ("D" if hg == ag else "L")

        h_xg = float(row["home_xg_eff"]) if pd.notna(row.get("home_xg_eff")) else (0.7 * hg + 0.4)
        a_xg = float(row["away_xg_eff"]) if pd.notna(row.get("away_xg_eff")) else (0.7 * ag + 0.35)
        h_sh = float(row["home_shots"]) if pd.notna(row.get("home_shots")) else 12.0
        a_sh = float(row["away_shots"]) if pd.notna(row.get("away_shots")) else 10.5
        h_sot = float(row["home_sot"]) if pd.notna(row.get("home_sot")) else 4.2
        a_sot = float(row["away_sot"]) if pd.notna(row.get("away_sot")) else 3.6
        h_cor = float(row["home_corners"]) if pd.notna(row.get("home_corners")) else 5.0
        a_cor = float(row["away_corners"]) if pd.notna(row.get("away_corners")) else 4.5

        self.history[home].append({
            "date": dt, "league": lg, "season": season, "opponent": away, "is_home": True,
            "gf": hg, "ga": ag, "xg": h_xg, "xga": a_xg,
            "shots": h_sh, "sot": h_sot, "sot_a": a_sot, "corners": h_cor,
            "pts": h_pts, "result": h_res,
        })
        self.history[away].append({
            "date": dt, "league": lg, "season": season, "opponent": home, "is_home": False,
            "gf": ag, "ga": hg, "xg": a_xg, "xga": h_xg,
            "shots": a_sh, "sot": a_sot, "sot_a": h_sot, "corners": a_cor,
            "pts": a_pts, "result": a_res,
        })
        pair = tuple(sorted((home, away)))
        self.h2h[pair].append({"date": dt, "home": home, "away": away, "hg": hg, "ag": ag, "total": hg + ag})
        self.league_goals[lg].append(hg + ag)


def build_feature_dataset(matches_df: pd.DataFrame) -> tuple[pd.DataFrame, TeamTracker]:
    df = matches_df.sort_values(["date", "league", "home_team"]).reset_index(drop=True)
    tracker = TeamTracker()
    feat_rows: list[dict] = []
    for row in df.to_dict("records"):
        feats = tracker.get_match_features(
            home=row["home_team"],
            away=row["away_team"],
            league=row["league"],
            match_date=row["date"],
            season=row["season"],
            odds_h=row.get("odds_home"),
            odds_d=row.get("odds_draw"),
            odds_a=row.get("odds_away"),
            odds_o25=row.get("odds_over25"),
            odds_u25=row.get("odds_under25"),
        )
        feats["min_team_matches"] = min(len(tracker.history[row["home_team"]]), len(tracker.history[row["away_team"]]))
        feat_rows.append(feats)
        tracker.update(row)
    return pd.concat([df.reset_index(drop=True), pd.DataFrame(feat_rows)], axis=1), tracker
