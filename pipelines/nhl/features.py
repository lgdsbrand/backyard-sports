"""
Feature engineering module for NHLML.

Builds a strictly leak-free 56-feature matchup matrix (positive = favors Home team)
across 9 hockey analytics categories:
  1. Elo & Power
  2. Expected Goals (xG)
  3. Shot Volume & Possession
  4. Shot Quality & High-Danger
  5. Scoring & Finishing
  6. Special Teams
  7. Team Goaltending
  8. Starting Goalie (2-Yr)   [Current Season Pre-Game YTD + Last Season Only]
  9. Rest, Schedule & Misc

Also exports the latest pre-game team state snapshots so predict_today.py generates
upcoming game feature vectors with zero train/serve skew.
"""

from __future__ import annotations

import json
import warnings
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore", category=pd.errors.PerformanceWarning)

from fetch_data import CURRENT_SEASON_START, HISTORICAL_SEASONS, RAW_DIR, normalize_team
from goalie_features import build_historical_goalie_features

# Feature catalog: (column_name, human_label, category, short_desc)
FEATURE_CATALOG: list[tuple[str, str, str, str]] = [
    # 1. Elo & Power (6)
    ("diff_elo", "Elo Rating Differential", "Elo & Power", "Season-carryover dynamic Elo with home-ice adjustment"),
    ("diff_elo_margin", "Margin-Weighted Elo Diff", "Elo & Power", "Elo incorporating goal differential margin of victory"),
    ("diff_pts_pct_season", "Season Points% Diff (Shrunk)", "Elo & Power", "Regressed current-season standings points percentage"),
    ("diff_win_pct_20", "Last-20 Win% Diff", "Elo & Power", "Rolling 20-game win rate differential"),
    ("diff_reg_win_pct_season", "Reg/OT Win% Diff (No SO)", "Elo & Power", "Regulation + OT win rate excluding shootout coin-flips"),
    ("diff_sos_20", "Strength of Schedule (L20)", "Elo & Power", "Average opponent Elo faced over the last 20 games"),
    # 2. Expected Goals (9)
    ("diff_xg_pct_all_season", "All-Sit xGoals% (Season)", "Expected Goals (xG)", "Season-to-date expected goals share across all situations"),
    ("diff_xg_pct_5on5_season", "5v5 xGoals% (Season)", "Expected Goals (xG)", "Season-to-date even-strength expected goals share"),
    ("diff_xg_pct_5on5_20", "5v5 xGoals% (L20)", "Expected Goals (xG)", "Rolling 20-game 5-on-5 expected goals percentage"),
    ("diff_xg_pct_5on5_10", "5v5 xGoals% (L10)", "Expected Goals (xG)", "Recent 10-game 5-on-5 expected goals momentum"),
    ("diff_flurry_sva_xg_pct_20", "Flurry+SVA xGoals% (L20)", "Expected Goals (xG)", "Flurry, score, and venue-adjusted xGoals% (L20)"),
    ("diff_xgf_60_5on5_20", "5v5 xGF/60 (L20)", "Expected Goals (xG)", "Rolling 20-game 5-on-5 offensive expected goals rate"),
    ("diff_xga_60_5on5_20", "5v5 xGA/60 Defense (L20)", "Expected Goals (xG)", "Rolling 20-game 5-on-5 defensive xG suppression"),
    ("diff_xg_diff_pg_season", "xGoal Diff/Game (Season)", "Expected Goals (xG)", "Season expected goal differential per game"),
    ("diff_xg_ewm", "EWM xGoals% (HL=15)", "Expected Goals (xG)", "Exponentially weighted all-situation xGoals%"),
    # 3. Shot Volume & Possession (6)
    ("diff_corsi_pct_5on5_20", "5v5 Corsi% (L20)", "Shot Volume & Possession", "Rolling 20-game 5-on-5 total shot attempt share"),
    ("diff_fenwick_pct_5on5_20", "5v5 Fenwick% (L20)", "Shot Volume & Possession", "Rolling 20-game 5-on-5 unblocked shot attempt share"),
    ("diff_score_adj_fenwick_20", "Score-Adj Fenwick% (L20)", "Shot Volume & Possession", "Score-adjusted unblocked shot share at 5v5 (L20)"),
    ("diff_sog_diff_20", "Shots on Goal Diff/G (L20)", "Shot Volume & Possession", "Rolling 20-game net shots on goal per game"),
    ("diff_corsi_pct_season", "5v5 Corsi% (Season)", "Shot Volume & Possession", "Season-to-date 5-on-5 shot attempt share"),
    ("diff_shot_quality_20", "Shot Quality xG/Shot (L20)", "Shot Volume & Possession", "Net expected goals per unblocked shot attempt"),
    # 4. Shot Quality & High-Danger (6)
    ("diff_hd_xg_pct_20", "High-Danger xG% (L20)", "Shot Quality & High-Danger", "Rolling 20-game share of high-danger expected goals"),
    ("diff_hd_shots_share_20", "High-Danger Shot Share (L20)", "Shot Quality & High-Danger", "Rolling 20-game share of slot/high-danger shots"),
    ("diff_hd_xgf_60_20", "High-Danger xGF/60 (L20)", "Shot Quality & High-Danger", "Offensive high-danger xG creation rate per 60"),
    ("diff_hd_xga_60_20", "High-Danger xGA/60 Def (L20)", "Shot Quality & High-Danger", "Defensive high-danger xG suppression rate per 60"),
    ("diff_rebound_xg_share_20", "Rebound xG Share (L20)", "Shot Quality & High-Danger", "Share of expected goals generated off rebounds"),
    ("diff_hd_xg_pct_season", "High-Danger xG% (Season)", "Shot Quality & High-Danger", "Season-to-date high-danger expected goals share"),
    # 5. Scoring & Finishing (6)
    ("diff_goal_diff_season", "Goal Diff/Game (Season)", "Scoring & Finishing", "Regressed season-to-date goal differential per game"),
    ("diff_goal_diff_20", "Goal Diff/Game (L20)", "Scoring & Finishing", "Rolling 20-game goal differential per game"),
    ("diff_goal_diff_10", "Goal Diff/Game (L10)", "Scoring & Finishing", "Recent 10-game goal differential momentum"),
    ("diff_gsax_off_season", "Finishing Above xG (Season)", "Scoring & Finishing", "Season shooting talent: (GF - xGF) per game shrunk"),
    ("diff_sh_pct_5on5_20", "5v5 Shooting% (L20)", "Scoring & Finishing", "Rolling 20-game even-strength shooting percentage"),
    ("diff_pdo_20", "5v5 PDO (L20)", "Scoring & Finishing", "5v5 Shooting% + Save% (luck/regression signal)"),
    # 6. Special Teams (5)
    ("diff_pp_xg60_season", "Power Play xGF/60 (Season)", "Special Teams", "5-on-4 expected goals created per 60 minutes"),
    ("diff_pk_xga60_season", "Penalty Kill xGA/60 (Season)", "Special Teams", "4-on-5 expected goals suppression per 60 minutes"),
    ("diff_pp_pct_season", "Power Play Goal% (Season)", "Special Teams", "Regressed official NHL power play conversion rate"),
    ("diff_pk_pct_season", "Penalty Kill% (Season)", "Special Teams", "Regressed official NHL penalty kill success rate"),
    ("diff_pen_diff_20", "Penalty Diff/Game (L20)", "Special Teams", "Net penalties drawn minus taken per game (L20)"),
    # 7. Team Goaltending (4)
    ("diff_team_gsax60_season", "Team GSAx/60 (Season)", "Team Goaltending", "Team-level season goals saved above expected per 60"),
    ("diff_team_gsax60_20", "Team GSAx/60 (L20)", "Team Goaltending", "Team-level rolling 20-game GSAx per 60"),
    ("diff_team_svpct_season", "Team Save% (Season)", "Team Goaltending", "Regressed team-level season save percentage"),
    ("diff_team_hd_gsax60_season", "Team HD GSAx/60 (Season)", "Team Goaltending", "Team-level high-danger GSAx per 60"),
    # 8. Starting Goalie (2-Yr) (8)
    ("diff_g_gsax60_this_yr_shrunk", "Starting Goalie GSAx/60 (This Yr Shrunk)", "Starting Goalie (2-Yr)", "Starter current-season pre-game GSAx/60 (Bayes shrunk)"),
    ("diff_g_gsax60_prev_yr_shrunk", "Starting Goalie GSAx/60 (Prior Yr Shrunk)", "Starting Goalie (2-Yr)", "Starter strictly last-season MoneyPuck GSAx/60 (shrunk)"),
    ("diff_g_gsax60_2yr_shrunk", "Starting Goalie GSAx/60 (2-Yr Blended)", "Starting Goalie (2-Yr)", "Current YTD + 0.65x prior-season starter GSAx/60"),
    ("diff_g_svpct_this_yr_shrunk", "Starting Goalie Save% (This Yr Shrunk)", "Starting Goalie (2-Yr)", "Starter pre-game current-season save percentage"),
    ("diff_g_svpct_2yr_shrunk", "Starting Goalie Save% (2-Yr Blended)", "Starting Goalie (2-Yr)", "2-season blended starter save percentage"),
    ("diff_g_hd_gsax60_2yr_shrunk", "Starting Goalie HD GSAx/60 (2-Yr)", "Starting Goalie (2-Yr)", "2-season blended starter high-danger GSAx/60"),
    ("diff_g_recent5_gsax60_shrunk", "Starting Goalie Recent 5-Start GSAx/60", "Starting Goalie (2-Yr)", "Starter form over last 5 appearances (shrunk)"),
    ("diff_g_is_backup", "Backup Goalie Edge (Away BKP - Home BKP)", "Starting Goalie (2-Yr)", "Positive when opponent starts backup vs team's #1"),
    # 9. Rest, Schedule & Misc (6)
    ("diff_rest_days", "Rest Days Differential", "Rest, Schedule & Misc", "Days since previous game (capped at 5)"),
    ("diff_b2b", "Back-to-Back Fatigue Edge", "Rest, Schedule & Misc", "Positive when away team plays on zero days rest"),
    ("diff_games_last_7d", "7-Day Schedule Density Edge", "Rest, Schedule & Misc", "Games played in prior 7 days (away minus home)"),
    ("diff_home_road_split", "Home/Road Win% Split", "Rest, Schedule & Misc", "Home team home-ice win% minus away team road win%"),
    ("diff_faceoff_pct_20", "Faceoff Win% (L20)", "Rest, Schedule & Misc", "Rolling 20-game faceoff win percentage"),
    ("diff_takeaway_giveaway_20", "Takeaway-DZone Giveaway Diff (L20)", "Rest, Schedule & Misc", "Net puck possession recovery differential (L20)"),
]

FEATURE_COLS = [f[0] for f in FEATURE_CATALOG]
FEATURE_META = {f[0]: {"label": f[1], "category": f[2], "description": f[3]} for f in FEATURE_CATALOG}

# 15 combined pace, scoring, special-teams, and 2-season starting goalie features for O/U Totals
TOTAL_FEATURE_COLS: list[str] = [
    "sum_xgf_60_5on5_20",
    "sum_xga_60_5on5_20",
    "sum_hd_xgf_60_20",
    "sum_hd_xga_60_20",
    "sum_pp_xg60_season",
    "sum_pk_xga60_season",
    "sum_pp_pct_season",
    "sum_pk_pct_season",
    "sum_sh_pct_5on5_20",
    "sum_pdo_20",
    "sum_g_gsax60_2yr_shrunk",
    "sum_g_gsax60_this_yr_shrunk",
    "sum_g_svpct_2yr_shrunk",
    "sum_g_is_backup",
    "sum_b2b",
]

BTTS2_FEATURE_COLS: list[str] = TOTAL_FEATURE_COLS + [
    "abs_diff_elo",
    "abs_diff_xg_5on5",
]

# Franchise continuity mapping for Elo carryover across relocations
FRANCHISE_MAP = {"ARI": "UTA"}


def _franchise_key(team: str) -> str:
    return FRANCHISE_MAP.get(team, team)


def load_nhl_team_results() -> pd.DataFrame:
    """Load official NHL per-game team results (exact W/L/OTL, PP%, PK%, FO%)."""
    rows: list[dict[str, Any]] = []
    for yr in HISTORICAL_SEASONS:
        season_id = int(f"{yr}{yr + 1}")
        path = RAW_DIR / f"nhl_team_logs_{season_id}.json"
        if not path.exists():
            continue
        data = json.loads(path.read_text())
        for r in data:
            r["season"] = yr
            rows.append(r)

    df = pd.DataFrame(rows)
    df["gameId"] = pd.to_numeric(df["gameId"], errors="coerce").astype("Int64")
    # Derive teamAbbrev from opponentTeamAbbrev/homeRoad by pairing games, or map teamFullName
    name_to_abbrev = {
        "Anaheim Ducks": "ANA",
        "Arizona Coyotes": "ARI",
        "Boston Bruins": "BOS",
        "Buffalo Sabres": "BUF",
        "Calgary Flames": "CGY",
        "Carolina Hurricanes": "CAR",
        "Chicago Blackhawks": "CHI",
        "Colorado Avalanche": "COL",
        "Columbus Blue Jackets": "CBJ",
        "Dallas Stars": "DAL",
        "Detroit Red Wings": "DET",
        "Edmonton Oilers": "EDM",
        "Florida Panthers": "FLA",
        "Los Angeles Kings": "LAK",
        "Minnesota Wild": "MIN",
        "Montréal Canadiens": "MTL",
        "Montreal Canadiens": "MTL",
        "Nashville Predators": "NSH",
        "New Jersey Devils": "NJD",
        "New York Islanders": "NYI",
        "New York Rangers": "NYR",
        "Ottawa Senators": "OTT",
        "Philadelphia Flyers": "PHI",
        "Pittsburgh Penguins": "PIT",
        "San Jose Sharks": "SJS",
        "Seattle Kraken": "SEA",
        "St. Louis Blues": "STL",
        "Tampa Bay Lightning": "TBL",
        "Toronto Maple Leafs": "TOR",
        "Utah Hockey Club": "UTA",
        "Utah Mammoth": "UTA",
        "Vancouver Canucks": "VAN",
        "Vegas Golden Knights": "VGK",
        "Washington Capitals": "WSH",
        "Winnipeg Jets": "WPG",
    }
    df["team"] = df["teamFullName"].map(name_to_abbrev)
    df["home_or_away"] = df["homeRoad"].map({"H": "HOME", "R": "AWAY"})
    for col in [
        "wins",
        "losses",
        "otLosses",
        "points",
        "goalsFor",
        "goalsAgainst",
        "regulationAndOtWins",
        "winsInRegulation",
        "winsInShootout",
        "powerPlayPct",
        "penaltyKillPct",
        "faceoffWinPct",
    ]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["gameId", "team"]).drop_duplicates(subset=["gameId", "team"])
    return df[
        [
            "gameId",
            "team",
            "wins",
            "losses",
            "otLosses",
            "points",
            "goalsFor",
            "goalsAgainst",
            "regulationAndOtWins",
            "winsInShootout",
            "powerPlayPct",
            "penaltyKillPct",
            "faceoffWinPct",
        ]
    ].rename(
        columns={
            "wins": "nhl_win",
            "points": "nhl_points",
            "goalsFor": "nhl_gf",
            "goalsAgainst": "nhl_ga",
            "regulationAndOtWins": "nhl_row",
            "winsInShootout": "nhl_so_win",
            "powerPlayPct": "nhl_pp_pct",
            "penaltyKillPct": "nhl_pk_pct",
            "faceoffWinPct": "nhl_fo_pct",
        }
    )


def load_moneypuck_team_games() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load MoneyPuck all_teams.csv filtered to regular-season games from 2019-20 onward."""
    path = RAW_DIR / "all_teams.csv"
    usecols = [
        "team",
        "season",
        "gameId",
        "opposingTeam",
        "home_or_away",
        "gameDate",
        "situation",
        "playoffGame",
        "iceTime",
        "xGoalsPercentage",
        "corsiPercentage",
        "fenwickPercentage",
        "xGoalsFor",
        "xGoalsAgainst",
        "flurryScoreVenueAdjustedxGoalsFor",
        "flurryScoreVenueAdjustedxGoalsAgainst",
        "shotsOnGoalFor",
        "shotsOnGoalAgainst",
        "shotAttemptsFor",
        "shotAttemptsAgainst",
        "unblockedShotAttemptsFor",
        "unblockedShotAttemptsAgainst",
        "scoreAdjustedUnblockedShotAttemptsFor",
        "scoreAdjustedUnblockedShotAttemptsAgainst",
        "goalsFor",
        "goalsAgainst",
        "highDangerShotsFor",
        "highDangerShotsAgainst",
        "highDangerxGoalsFor",
        "highDangerxGoalsAgainst",
        "highDangerGoalsFor",
        "highDangerGoalsAgainst",
        "reboundxGoalsFor",
        "reboundxGoalsAgainst",
        "penaltiesFor",
        "penaltiesAgainst",
        "faceOffsWonFor",
        "faceOffsWonAgainst",
        "takeawaysFor",
        "dZoneGiveawaysFor",
        "takeawaysAgainst",
        "dZoneGiveawaysAgainst",
    ]
    df = pd.read_csv(path, usecols=usecols)
    df = df[(df["playoffGame"] == 0) & (df["season"] >= min(HISTORICAL_SEASONS))].copy()
    df["team"] = df["team"].map(normalize_team)
    df["opposingTeam"] = df["opposingTeam"].map(normalize_team)
    df["gameId"] = pd.to_numeric(df["gameId"], errors="coerce").astype("Int64")
    df["gameDate_dt"] = pd.to_datetime(df["gameDate"].astype(str), format="%Y%m%d", errors="coerce")
    df = df.dropna(subset=["gameId", "gameDate_dt"])

    df_all = df[df["situation"] == "all"].drop_duplicates(subset=["gameId", "team"]).copy()
    df_5v5 = df[df["situation"] == "5on5"].drop_duplicates(subset=["gameId", "team"]).copy()
    df_pp = df[df["situation"] == "5on4"].drop_duplicates(subset=["gameId", "team"]).copy()
    df_pk = df[df["situation"] == "4on5"].drop_duplicates(subset=["gameId", "team"]).copy()
    return df_all, df_5v5, df_pp, df_pk


def _compute_elo_series(games_df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, dict[str, float]]]:
    """
    Compute strictly pre-game standard Elo and margin-weighted Elo across seasons.
    Regresses 25% toward 1500 between seasons and respects franchise continuity.
    """
    HOME_ADV_ELO = 32.0
    K_BASE = 14.0
    K_MARGIN = 12.0
    SEASON_REGRESS = 0.25

    elo: dict[str, float] = {}
    elo_m: dict[str, float] = {}
    last_season_seen: dict[str, int] = {}

    home_elo_pre = np.zeros(len(games_df), dtype=float)
    away_elo_pre = np.zeros(len(games_df), dtype=float)
    home_elom_pre = np.zeros(len(games_df), dtype=float)
    away_elom_pre = np.zeros(len(games_df), dtype=float)

    ordered = games_df.sort_values(["gameDate_dt", "gameId"]).reset_index(drop=True)

    for i, row in enumerate(ordered.itertuples(index=False)):
        s = int(row.season)
        hf = _franchise_key(row.home_team)
        af = _franchise_key(row.away_team)

        for fk in (hf, af):
            if fk not in elo:
                elo[fk] = 1500.0
                elo_m[fk] = 1500.0
                last_season_seen[fk] = s
            elif last_season_seen[fk] != s:
                # Regress toward mean between seasons
                gap = max(1, s - last_season_seen[fk])
                factor = (1.0 - SEASON_REGRESS) ** gap
                elo[fk] = 1500.0 + factor * (elo[fk] - 1500.0)
                elo_m[fk] = 1500.0 + factor * (elo_m[fk] - 1500.0)
                last_season_seen[fk] = s

        he = elo[hf]
        ae = elo[af]
        hem = elo_m[hf]
        aem = elo_m[af]

        home_elo_pre[i] = he
        away_elo_pre[i] = ae
        home_elom_pre[i] = hem
        away_elom_pre[i] = aem

        # Update after game
        exp_h = 1.0 / (1.0 + 10.0 ** ((ae - (he + HOME_ADV_ELO)) / 400.0))
        y = float(row.home_win)
        delta = K_BASE * (y - exp_h)
        elo[hf] = he + delta
        elo[af] = ae - delta

        exp_hm = 1.0 / (1.0 + 10.0 ** ((aem - (hem + HOME_ADV_ELO)) / 400.0))
        gd = abs(float(row.home_goals) - float(row.away_goals))
        mov = np.log(max(gd, 1.0) + 1.0) * (2.2 / (0.001 * abs(hem - aem) + 2.2))
        delta_m = K_MARGIN * mov * (y - exp_hm)
        elo_m[hf] = hem + delta_m
        elo_m[af] = aem - delta_m

    ordered["home_elo"] = home_elo_pre
    ordered["away_elo"] = away_elo_pre
    ordered["home_elo_margin"] = home_elom_pre
    ordered["away_elo_margin"] = away_elom_pre

    latest_elo = {
        fk: {"elo": elo[fk], "elo_margin": elo_m[fk]}
        for fk in elo
    }
    return ordered, latest_elo


def _safe_ratio(num: pd.Series, den: pd.Series, default: float = 0.5) -> pd.Series:
    return np.where(den > 1e-6, num / den, default)


def _compute_team_rolling_features(
    team_df: pd.DataFrame,
    elo_lookup: dict[tuple[int, str], float],
) -> tuple[pd.DataFrame, dict[str, dict[str, Any]]]:
    """
    Compute strictly pre-game rolling & season-to-date team metrics for every (gameId, team).
    Also returns each team's latest post-game snapshot (for live predictions).
    """
    df = team_df.sort_values(["team", "gameDate_dt", "gameId"]).reset_index(drop=True)

    # Opponent pre-game Elo for Strength of Schedule
    df["opp_elo"] = [
        elo_lookup.get((int(gid), str(opp)), 1500.0)
        for gid, opp in zip(df["gameId"], df["opposingTeam"])
    ]

    # Schedule / rest features (strictly pre-game)
    rest_days = np.full(len(df), 3.0, dtype=float)
    b2b = np.zeros(len(df), dtype=float)
    games_7d = np.zeros(len(df), dtype=float)

    for _, gdf in df.groupby(["team", "season"], sort=False):
        idxs = gdf.index.to_numpy()
        dates = gdf["gameDate_dt"].to_numpy()
        for pos, idx in enumerate(idxs):
            if pos > 0:
                diff = int((dates[pos] - dates[pos - 1]) / np.timedelta64(1, "D"))
                rest_days[idx] = float(min(max(diff, 1), 5))
                if diff <= 1:
                    b2b[idx] = 1.0
                cutoff = dates[pos] - np.timedelta64(7, "D")
                games_7d[idx] = float(np.sum((dates[:pos] >= cutoff) & (dates[:pos] < dates[pos])))

    df["rest_days"] = rest_days
    df["is_b2b"] = b2b
    df["games_last_7d"] = games_7d

    # Per-game building blocks
    df["goal_diff"] = df["nhl_gf"] - df["nhl_ga"]
    df["xg_diff"] = df["xGoalsFor"] - df["xGoalsAgainst"]
    df["sog_diff"] = df["shotsOnGoalFor"] - df["shotsOnGoalAgainst"]
    df["gsax_game"] = df["xGoalsAgainst"] - df["goalsAgainst"]
    df["hd_gsax_game"] = df["highDangerxGoalsAgainst"] - df["highDangerGoalsAgainst"]
    df["finishing_game"] = df["goalsFor"] - df["xGoalsFor"]
    df["pen_diff_game"] = df["penaltiesAgainst"] - df["penaltiesFor"]  # positive = drew more penalties
    df["tg_diff_game"] = (df["takeawaysFor"] - df["dZoneGiveawaysFor"]) - (
        df["takeawaysAgainst"] - df["dZoneGiveawaysAgainst"]
    )
    df["toi_hrs"] = df["iceTime"] / 3600.0
    df["toi_5v5_hrs"] = df["iceTime_5v5"] / 3600.0
    df["toi_pp_hrs"] = df["iceTime_pp"] / 3600.0
    df["toi_pk_hrs"] = df["iceTime_pk"] / 3600.0
    df["saves_game"] = np.maximum(0.0, df["shotsOnGoalAgainst"] - df["goalsAgainst"])
    df["saves_5v5"] = np.maximum(0.0, df["shotsOnGoalAgainst_5v5"] - df["goalsAgainst_5v5"])

    # Helper: strictly pre-game season cumulative sum & cross-season rolling window sums
    g_season = df.groupby(["team", "season"], sort=False)
    g_team = df.groupby("team", sort=False)

    def pre_season_sum(col: str) -> pd.Series:
        return g_season[col].cumsum() - df[col]

    def pre_roll_sum(col: str, w: int) -> pd.Series:
        return g_team[col].transform(lambda s: s.shift(1).rolling(w, min_periods=1).sum()).fillna(0.0)

    def pre_roll_mean(col: str, w: int, default: float) -> pd.Series:
        return g_team[col].transform(lambda s: s.shift(1).rolling(w, min_periods=1).mean()).fillna(default)

    gp_s = g_season.cumcount().astype(float)
    df["gp_season"] = gp_s

    # --- Elo & Power ---
    pts_s = pre_season_sum("nhl_points")
    df["pts_pct_season"] = (pts_s + 10.0) / (2.0 * gp_s + 20.0)
    df["win_pct_20"] = pre_roll_mean("nhl_win", 20, 0.5)
    row_s = pre_season_sum("nhl_row")
    df["reg_win_pct_season"] = (row_s + 4.5) / (gp_s + 10.0)
    df["sos_20"] = pre_roll_mean("opp_elo", 20, 1500.0)

    # Home/Road split win% (strictly pre-game, shrunk)
    df["is_home_flag"] = (df["home_or_away"] == "HOME").astype(float)
    df["home_win_val"] = df["nhl_win"] * df["is_home_flag"]
    df["road_win_val"] = df["nhl_win"] * (1.0 - df["is_home_flag"])
    h_wins_r = pre_roll_sum("home_win_val", 40)
    h_gp_r = pre_roll_sum("is_home_flag", 40)
    r_wins_r = pre_roll_sum("road_win_val", 40)
    r_gp_r = pre_roll_sum("games_cnt", 40) - h_gp_r if "games_cnt" in df.columns else (
        g_team["is_home_flag"].transform(lambda s: (1.0 - s).shift(1).rolling(40, min_periods=1).sum()).fillna(0.0)
    )
    df["home_win_pct_split"] = (h_wins_r + 5.4) / (h_gp_r + 10.0)
    df["road_win_pct_split"] = (r_wins_r + 4.6) / (r_gp_r + 10.0)

    # --- Expected Goals (xG) ---
    xgf_all_s = pre_season_sum("xGoalsFor")
    xga_all_s = pre_season_sum("xGoalsAgainst")
    df["xg_pct_all_season"] = (xgf_all_s + 24.0) / (xgf_all_s + xga_all_s + 48.0)
    df["xg_diff_pg_season"] = (xgf_all_s - xga_all_s) / (gp_s + 12.0)

    xgf_5_s = pre_season_sum("xGoalsFor_5v5")
    xga_5_s = pre_season_sum("xGoalsAgainst_5v5")
    df["xg_pct_5on5_season"] = (xgf_5_s + 18.0) / (xgf_5_s + xga_5_s + 36.0)

    xgf_5_20 = pre_roll_sum("xGoalsFor_5v5", 20)
    xga_5_20 = pre_roll_sum("xGoalsAgainst_5v5", 20)
    df["xg_pct_5on5_20"] = (xgf_5_20 + 10.0) / (xgf_5_20 + xga_5_20 + 20.0)

    xgf_5_10 = pre_roll_sum("xGoalsFor_5v5", 10)
    xga_5_10 = pre_roll_sum("xGoalsAgainst_5v5", 10)
    df["xg_pct_5on5_10"] = (xgf_5_10 + 10.0) / (xgf_5_10 + xga_5_10 + 20.0)

    fxgf_20 = pre_roll_sum("flurryScoreVenueAdjustedxGoalsFor_5v5", 20)
    fxga_20 = pre_roll_sum("flurryScoreVenueAdjustedxGoalsAgainst_5v5", 20)
    df["flurry_sva_xg_pct_20"] = (fxgf_20 + 10.0) / (fxgf_20 + fxga_20 + 20.0)

    toi_5_20 = pre_roll_sum("toi_5v5_hrs", 20)
    df["xgf_60_5on5_20"] = (xgf_5_20 + 10.0) / (toi_5_20 + 4.0)
    df["xga_60_5on5_20"] = (xga_5_20 + 10.0) / (toi_5_20 + 4.0)

    df["xg_pct_game"] = _safe_ratio(df["xGoalsFor"], df["xGoalsFor"] + df["xGoalsAgainst"], 0.5)
    df["xg_ewm"] = g_team["xg_pct_game"].transform(lambda s: s.shift(1).ewm(halflife=15, min_periods=1).mean()).fillna(0.5)

    # --- Shot Volume & Possession ---
    cf_20 = pre_roll_sum("shotAttemptsFor_5v5", 20)
    ca_20 = pre_roll_sum("shotAttemptsAgainst_5v5", 20)
    df["corsi_pct_5on5_20"] = (cf_20 + 150.0) / (cf_20 + ca_20 + 300.0)

    cf_s = pre_season_sum("shotAttemptsFor_5v5")
    ca_s = pre_season_sum("shotAttemptsAgainst_5v5")
    df["corsi_pct_season"] = (cf_s + 200.0) / (cf_s + ca_s + 400.0)

    ff_20 = pre_roll_sum("unblockedShotAttemptsFor_5v5", 20)
    fa_20 = pre_roll_sum("unblockedShotAttemptsAgainst_5v5", 20)
    df["fenwick_pct_5on5_20"] = (ff_20 + 120.0) / (ff_20 + fa_20 + 240.0)

    sff_20 = pre_roll_sum("scoreAdjustedUnblockedShotAttemptsFor_5v5", 20)
    sfa_20 = pre_roll_sum("scoreAdjustedUnblockedShotAttemptsAgainst_5v5", 20)
    df["score_adj_fenwick_20"] = (sff_20 + 120.0) / (sff_20 + sfa_20 + 240.0)

    df["sog_diff_20"] = pre_roll_mean("sog_diff", 20, 0.0)
    df["shot_quality_20"] = (xgf_5_20 / np.maximum(ff_20, 1.0)) - (xga_5_20 / np.maximum(fa_20, 1.0))

    # --- Shot Quality & High-Danger ---
    hd_xgf_20 = pre_roll_sum("highDangerxGoalsFor", 20)
    hd_xga_20 = pre_roll_sum("highDangerxGoalsAgainst", 20)
    df["hd_xg_pct_20"] = (hd_xgf_20 + 5.0) / (hd_xgf_20 + hd_xga_20 + 10.0)

    hd_xgf_s = pre_season_sum("highDangerxGoalsFor")
    hd_xga_s = pre_season_sum("highDangerxGoalsAgainst")
    df["hd_xg_pct_season"] = (hd_xgf_s + 8.0) / (hd_xgf_s + hd_xga_s + 16.0)

    hd_sf_20 = pre_roll_sum("highDangerShotsFor", 20)
    hd_sa_20 = pre_roll_sum("highDangerShotsAgainst", 20)
    df["hd_shots_share_20"] = (hd_sf_20 + 20.0) / (hd_sf_20 + hd_sa_20 + 40.0)

    toi_all_20 = pre_roll_sum("toi_hrs", 20)
    df["hd_xgf_60_20"] = (hd_xgf_20 + 4.0) / (toi_all_20 + 4.0)
    df["hd_xga_60_20"] = (hd_xga_20 + 4.0) / (toi_all_20 + 4.0)

    reb_f_20 = pre_roll_sum("reboundxGoalsFor", 20)
    reb_a_20 = pre_roll_sum("reboundxGoalsAgainst", 20)
    df["rebound_xg_share_20"] = (reb_f_20 + 2.5) / (reb_f_20 + reb_a_20 + 5.0)

    # --- Scoring & Finishing ---
    gd_s = pre_season_sum("goal_diff")
    df["goal_diff_season"] = gd_s / (gp_s + 12.0)
    df["goal_diff_20"] = pre_roll_mean("goal_diff", 20, 0.0)
    df["goal_diff_10"] = pre_roll_mean("goal_diff", 10, 0.0)

    fin_s = pre_season_sum("finishing_game")
    df["gsax_off_season"] = fin_s / (gp_s + 16.0)

    gf5_20 = pre_roll_sum("goalsFor_5v5", 20)
    sogf5_20 = pre_roll_sum("shotsOnGoalFor_5v5", 20)
    sv5_20 = pre_roll_sum("saves_5v5", 20)
    soga5_20 = pre_roll_sum("shotsOnGoalAgainst_5v5", 20)
    sh5_20 = (gf5_20 + 24.0) / (sogf5_20 + 300.0)
    sv5_pct_20 = (sv5_20 + 276.0) / (soga5_20 + 300.0)
    df["sh_pct_5on5_20"] = sh5_20
    df["pdo_20"] = sh5_20 + sv5_pct_20

    # --- Special Teams ---
    pp_xg_s = pre_season_sum("xGoalsFor_pp")
    pp_toi_s = pre_season_sum("toi_pp_hrs")
    df["pp_xg60_season"] = (pp_xg_s + 7.5) / (pp_toi_s + 1.0)

    pk_xg_s = pre_season_sum("xGoalsAgainst_pk")
    pk_toi_s = pre_season_sum("toi_pk_hrs")
    df["pk_xga60_season"] = (pk_xg_s + 7.5) / (pk_toi_s + 1.0)

    # Official NHL PP% and PK% shrunk toward league average (0.21 and 0.79)
    pp_valid = df["nhl_pp_pct"].notna().astype(float)
    pp_val = df["nhl_pp_pct"].fillna(0.0)
    df["_pp_v"] = pp_valid
    df["_pp_val"] = pp_val
    pp_n_s = g_season["_pp_v"].cumsum() - df["_pp_v"]
    pp_sum_s = g_season["_pp_val"].cumsum() - df["_pp_val"]
    df["pp_pct_season"] = (pp_sum_s + 12.0 * 0.21) / (pp_n_s + 12.0)

    pk_valid = df["nhl_pk_pct"].notna().astype(float)
    pk_val = df["nhl_pk_pct"].fillna(0.0)
    df["_pk_v"] = pk_valid
    df["_pk_val"] = pk_val
    pk_n_s = g_season["_pk_v"].cumsum() - df["_pk_v"]
    pk_sum_s = g_season["_pk_val"].cumsum() - df["_pk_val"]
    df["pk_pct_season"] = (pk_sum_s + 12.0 * 0.79) / (pk_n_s + 12.0)

    df["pen_diff_20"] = pre_roll_mean("pen_diff_game", 20, 0.0)

    # --- Team Goaltending ---
    gsax_s = pre_season_sum("gsax_game")
    toi_s = pre_season_sum("toi_hrs")
    df["team_gsax60_season"] = gsax_s / (toi_s + 18.0)

    gsax_20 = pre_roll_sum("gsax_game", 20)
    df["team_gsax60_20"] = gsax_20 / (toi_all_20 + 12.0)

    sv_s = pre_season_sum("saves_game")
    sa_s = pre_season_sum("shotsOnGoalAgainst")
    df["team_svpct_season"] = (sv_s + 450.0 * 0.904) / (sa_s + 450.0)

    hd_gsax_s = pre_season_sum("hd_gsax_game")
    df["team_hd_gsax60_season"] = hd_gsax_s / (toi_s + 22.0)

    # --- Misc (Faceoffs & Takeaways/Giveaways) ---
    fo_w_20 = pre_roll_sum("faceOffsWonFor", 20)
    fo_l_20 = pre_roll_sum("faceOffsWonAgainst", 20)
    df["faceoff_pct_20"] = (fo_w_20 + 250.0) / (fo_w_20 + fo_l_20 + 500.0)
    df["takeaway_giveaway_20"] = pre_roll_mean("tg_diff_game", 20, 0.0)

    # Build latest POST-GAME snapshot per team (for upcoming live games!)
    latest_team_state: dict[str, dict[str, Any]] = {}
    cur_df = df[df["season"] == CURRENT_SEASON_START].copy()
    for team, tdf in df.groupby("team", sort=False):
        tdf_cur = tdf[tdf["season"] == CURRENT_SEASON_START]
        if tdf_cur.empty:
            continue
        tdf_all = tdf.sort_values(["gameDate_dt", "gameId"])
        tdf_cur = tdf_cur.sort_values(["gameDate_dt", "gameId"])
        gp_c = float(len(tdf_cur))
        last20 = tdf_all.tail(20)
        last10 = tdf_all.tail(10)
        last40 = tdf_all.tail(40)

        h_40 = last40[last40["home_or_away"] == "HOME"]
        r_40 = last40[last40["home_or_away"] == "AWAY"]

        xgf5_20 = float(last20["xGoalsFor_5v5"].sum())
        xga5_20 = float(last20["xGoalsAgainst_5v5"].sum())
        xgf5_10 = float(last10["xGoalsFor_5v5"].sum())
        xga5_10 = float(last10["xGoalsAgainst_5v5"].sum())
        fxgf_20_v = float(last20["flurryScoreVenueAdjustedxGoalsFor_5v5"].sum())
        fxga_20_v = float(last20["flurryScoreVenueAdjustedxGoalsAgainst_5v5"].sum())
        toi5_20 = float(last20["toi_5v5_hrs"].sum())
        toi20 = float(last20["toi_hrs"].sum())
        cf20 = float(last20["shotAttemptsFor_5v5"].sum())
        ca20 = float(last20["shotAttemptsAgainst_5v5"].sum())
        ff20 = float(last20["unblockedShotAttemptsFor_5v5"].sum())
        fa20 = float(last20["unblockedShotAttemptsAgainst_5v5"].sum())
        sff20 = float(last20["scoreAdjustedUnblockedShotAttemptsFor_5v5"].sum())
        sfa20 = float(last20["scoreAdjustedUnblockedShotAttemptsAgainst_5v5"].sum())
        hd_xgf20 = float(last20["highDangerxGoalsFor"].sum())
        hd_xga20 = float(last20["highDangerxGoalsAgainst"].sum())
        hd_sf20 = float(last20["highDangerShotsFor"].sum())
        hd_sa20 = float(last20["highDangerShotsAgainst"].sum())
        reb_f20 = float(last20["reboundxGoalsFor"].sum())
        reb_a20 = float(last20["reboundxGoalsAgainst"].sum())

        gf5_20_v = float(last20["goalsFor_5v5"].sum())
        sogf5_20_v = float(last20["shotsOnGoalFor_5v5"].sum())
        sv5_20_v = float(last20["saves_5v5"].sum())
        soga5_20_v = float(last20["shotsOnGoalAgainst_5v5"].sum())
        sh5_v = (gf5_20_v + 24.0) / (sogf5_20_v + 300.0)
        sv5_v = (sv5_20_v + 276.0) / (soga5_20_v + 300.0)

        xgf_c = float(tdf_cur["xGoalsFor"].sum())
        xga_c = float(tdf_cur["xGoalsAgainst"].sum())
        xgf5_c = float(tdf_cur["xGoalsFor_5v5"].sum())
        xga5_c = float(tdf_cur["xGoalsAgainst_5v5"].sum())
        cf_c = float(tdf_cur["shotAttemptsFor_5v5"].sum())
        ca_c = float(tdf_cur["shotAttemptsAgainst_5v5"].sum())
        hd_xgf_c = float(tdf_cur["highDangerxGoalsFor"].sum())
        hd_xga_c = float(tdf_cur["highDangerxGoalsAgainst"].sum())
        toi_c = float(tdf_cur["toi_hrs"].sum())
        pp_vals = tdf_cur["nhl_pp_pct"].dropna()
        pk_vals = tdf_cur["nhl_pk_pct"].dropna()
        fo_w20 = float(last20["faceOffsWonFor"].sum())
        fo_l20 = float(last20["faceOffsWonAgainst"].sum())

        ewm_val = float(tdf_all["xg_pct_game"].ewm(halflife=15, min_periods=1).mean().iloc[-1])

        game_dates_str = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in tdf_cur["gameDate_dt"]]

        latest_team_state[str(team)] = {
            "gp_season": int(gp_c),
            "wins": int(tdf_cur["nhl_win"].sum()),
            "points": int(tdf_cur["nhl_points"].sum()),
            "game_dates": game_dates_str,
            "pts_pct_season": (float(tdf_cur["nhl_points"].sum()) + 10.0) / (2.0 * gp_c + 20.0),
            "win_pct_20": float(last20["nhl_win"].mean()),
            "reg_win_pct_season": (float(tdf_cur["nhl_row"].sum()) + 4.5) / (gp_c + 10.0),
            "sos_20": float(last20["opp_elo"].mean()),
            "home_win_pct_split": (float(h_40["nhl_win"].sum()) + 5.4) / (len(h_40) + 10.0),
            "road_win_pct_split": (float(r_40["nhl_win"].sum()) + 4.6) / (len(r_40) + 10.0),
            "xg_pct_all_season": (xgf_c + 24.0) / (xgf_c + xga_c + 48.0),
            "xg_pct_5on5_season": (xgf5_c + 18.0) / (xgf5_c + xga5_c + 36.0),
            "xg_pct_5on5_20": (xgf5_20 + 10.0) / (xgf5_20 + xga5_20 + 20.0),
            "xg_pct_5on5_10": (xgf5_10 + 10.0) / (xgf5_10 + xga5_10 + 20.0),
            "flurry_sva_xg_pct_20": (fxgf_20_v + 10.0) / (fxgf_20_v + fxga_20_v + 20.0),
            "xgf_60_5on5_20": (xgf5_20 + 10.0) / (toi5_20 + 4.0),
            "xga_60_5on5_20": (xga5_20 + 10.0) / (toi5_20 + 4.0),
            "xg_diff_pg_season": (xgf_c - xga_c) / (gp_c + 12.0),
            "xg_ewm": ewm_val,
            "corsi_pct_5on5_20": (cf20 + 150.0) / (cf20 + ca20 + 300.0),
            "fenwick_pct_5on5_20": (ff20 + 120.0) / (ff20 + fa20 + 240.0),
            "score_adj_fenwick_20": (sff20 + 120.0) / (sff20 + sfa20 + 240.0),
            "sog_diff_20": float(last20["sog_diff"].mean()),
            "corsi_pct_season": (cf_c + 200.0) / (cf_c + ca_c + 400.0),
            "shot_quality_20": (xgf5_20 / max(ff20, 1.0)) - (xga5_20 / max(fa20, 1.0)),
            "hd_xg_pct_20": (hd_xgf20 + 5.0) / (hd_xgf20 + hd_xga20 + 10.0),
            "hd_shots_share_20": (hd_sf20 + 20.0) / (hd_sf20 + hd_sa20 + 40.0),
            "hd_xgf_60_20": (hd_xgf20 + 4.0) / (toi20 + 4.0),
            "hd_xga_60_20": (hd_xga20 + 4.0) / (toi20 + 4.0),
            "rebound_xg_share_20": (reb_f20 + 2.5) / (reb_f20 + reb_a20 + 5.0),
            "hd_xg_pct_season": (hd_xgf_c + 8.0) / (hd_xgf_c + hd_xga_c + 16.0),
            "goal_diff_season": float(tdf_cur["goal_diff"].sum()) / (gp_c + 12.0),
            "goal_diff_20": float(last20["goal_diff"].mean()),
            "goal_diff_10": float(last10["goal_diff"].mean()),
            "gsax_off_season": float(tdf_cur["finishing_game"].sum()) / (gp_c + 16.0),
            "sh_pct_5on5_20": sh5_v,
            "pdo_20": sh5_v + sv5_v,
            "pp_xg60_season": (float(tdf_cur["xGoalsFor_pp"].sum()) + 7.5) / (float(tdf_cur["toi_pp_hrs"].sum()) + 1.0),
            "pk_xga60_season": (float(tdf_cur["xGoalsAgainst_pk"].sum()) + 7.5) / (float(tdf_cur["toi_pk_hrs"].sum()) + 1.0),
            "pp_pct_season": (float(pp_vals.sum()) + 12.0 * 0.21) / (len(pp_vals) + 12.0),
            "pk_pct_season": (float(pk_vals.sum()) + 12.0 * 0.79) / (len(pk_vals) + 12.0),
            "pen_diff_20": float(last20["pen_diff_game"].mean()),
            "team_gsax60_season": float(tdf_cur["gsax_game"].sum()) / (toi_c + 18.0),
            "team_gsax60_20": float(last20["gsax_game"].sum()) / (toi20 + 12.0),
            "team_svpct_season": (float(tdf_cur["saves_game"].sum()) + 450.0 * 0.904)
            / (float(tdf_cur["shotsOnGoalAgainst"].sum()) + 450.0),
            "team_hd_gsax60_season": float(tdf_cur["hd_gsax_game"].sum()) / (toi_c + 22.0),
            "faceoff_pct_20": (fo_w20 + 250.0) / (fo_w20 + fo_l20 + 500.0),
            "takeaway_giveaway_20": float(last20["tg_diff_game"].mean()),
            "l10_record": f"{int(last10['nhl_win'].sum())}-{int((last10['nhl_points'] == 0).sum())}-{int((last10['nhl_points'] == 1).sum())}",
        }

    return df, latest_team_state


def build_matchup_dataset() -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Build the complete historical game-level matchup dataset (2019-20 through 2026-27 YTD)
    plus live state dictionaries for predicting upcoming games.
    """
    print("Loading MoneyPuck team games & NHL official results...")
    df_all, df_5v5, df_pp, df_pk = load_moneypuck_team_games()
    nhl_res = load_nhl_team_results()

    # Merge official NHL outcomes onto MoneyPuck all-situations rows
    team_df = df_all.merge(nhl_res, on=["gameId", "team"], how="inner")

    # Merge 5on5, 5on4 (PP), and 4on5 (PK) situational stats
    cols_5v5 = [
        "gameId",
        "team",
        "iceTime",
        "xGoalsFor",
        "xGoalsAgainst",
        "flurryScoreVenueAdjustedxGoalsFor",
        "flurryScoreVenueAdjustedxGoalsAgainst",
        "shotAttemptsFor",
        "shotAttemptsAgainst",
        "unblockedShotAttemptsFor",
        "unblockedShotAttemptsAgainst",
        "scoreAdjustedUnblockedShotAttemptsFor",
        "scoreAdjustedUnblockedShotAttemptsAgainst",
        "shotsOnGoalFor",
        "shotsOnGoalAgainst",
        "goalsFor",
        "goalsAgainst",
    ]
    team_df = team_df.merge(
        df_5v5[cols_5v5],
        on=["gameId", "team"],
        how="left",
        suffixes=("", "_5v5"),
    )
    team_df = team_df.merge(
        df_pp[["gameId", "team", "iceTime", "xGoalsFor", "goalsFor"]].rename(
            columns={"iceTime": "iceTime_pp", "xGoalsFor": "xGoalsFor_pp", "goalsFor": "goalsFor_pp"}
        ),
        on=["gameId", "team"],
        how="left",
    )
    team_df = team_df.merge(
        df_pk[["gameId", "team", "iceTime", "xGoalsAgainst"]].rename(
            columns={"iceTime": "iceTime_pk", "xGoalsAgainst": "xGoalsAgainst_pk"}
        ),
        on=["gameId", "team"],
        how="left",
    )
    for c in [col for col in team_df.columns if col.endswith(("_5v5", "_pp", "_pk"))]:
        team_df[c] = team_df[c].fillna(0.0)

    # Build 2-Season Individual Starting Goalie features
    print("Building 2-season individual starting goalie features (Current YTD + Last Season Only)...")
    starter_df, goalie_live_state = build_historical_goalie_features(df_all)

    before_cnt = len(team_df)
    team_df = team_df.merge(starter_df, on=["gameId", "team"], how="left")
    matched_cnt = int(team_df["goalie_id"].notna().sum())
    print(f"  Historical starting goalie coverage: {matched_cnt:,}/{before_cnt:,} team-games ({100.0 * matched_cnt / max(before_cnt, 1):.2f}%)")

    # Fill any tiny missing edge cases with league neutral defaults
    goalie_defaults = {
        "g_gsax60_this_yr_shrunk": 0.0,
        "g_gsax60_prev_yr_shrunk": 0.0,
        "g_gsax60_2yr_shrunk": 0.0,
        "g_svpct_this_yr_shrunk": 0.904,
        "g_svpct_2yr_shrunk": 0.904,
        "g_hd_gsax60_2yr_shrunk": 0.0,
        "g_recent5_gsax60_shrunk": 0.0,
        "g_is_backup": 0.0,
        "g_starter_share": 0.65,
        "g_workload_7d": 2.0,
        "g_started_yesterday": 0.0,
        "g_days_rest": 3.0,
    }
    for k, v in goalie_defaults.items():
        team_df[k] = team_df[k].fillna(v)
    team_df["goalie_name"] = team_df["goalie_name"].fillna("Unknown")
    team_df["goalie_id"] = team_df["goalie_id"].fillna(0).astype(int)

    # Pair Home & Away rows first to compute exact pre-game Elo
    home_base = team_df[team_df["home_or_away"] == "HOME"][
        ["gameId", "season", "gameDate_dt", "team", "opposingTeam", "nhl_win", "nhl_gf", "nhl_ga"]
    ].rename(
        columns={
            "team": "home_team",
            "opposingTeam": "away_team",
            "nhl_win": "home_win",
            "nhl_gf": "home_goals",
            "nhl_ga": "away_goals",
        }
    )
    elo_games, latest_elo = _compute_elo_series(home_base)

    # Build (gameId, team) -> pre-game Elo lookup for SOS
    elo_lookup: dict[tuple[int, str], float] = {}
    for row in elo_games.itertuples(index=False):
        gid = int(row.gameId)
        elo_lookup[(gid, str(row.home_team))] = float(row.home_elo)
        elo_lookup[(gid, str(row.away_team))] = float(row.away_elo)

    # Compute strictly pre-game rolling & season team features
    print("Computing rolling & season-to-date team analytics...")
    team_feat_df, latest_team_state = _compute_team_rolling_features(team_df, elo_lookup)

    # Merge home & away team features into single game rows
    home_rows = team_feat_df[team_feat_df["home_or_away"] == "HOME"].copy()
    away_rows = team_feat_df[team_feat_df["home_or_away"] == "AWAY"].copy()

    games = home_rows.merge(
        away_rows,
        on=["gameId", "season", "gameDate_dt"],
        suffixes=("_h", "_a"),
        how="inner",
    )
    games = games.merge(
        elo_games[["gameId", "home_elo", "away_elo", "home_elo_margin", "away_elo_margin"]],
        on="gameId",
        how="inner",
    )
    games = games.sort_values(["gameDate_dt", "gameId"]).reset_index(drop=True)

    # Assemble all 56 matchup differential features (positive = favors Home team)
    games["home_win"] = games["nhl_win_h"].astype(int)
    games["home_team"] = games["team_h"]
    games["away_team"] = games["team_a"]
    games["home_goals"] = games["nhl_gf_h"].astype(int)
    games["away_goals"] = games["nhl_gf_a"].astype(int)
    games["game_date"] = games["gameDate_dt"].dt.strftime("%Y-%m-%d")

    # 1. Elo & Power
    games["diff_elo"] = games["home_elo"] - games["away_elo"]
    games["diff_elo_margin"] = games["home_elo_margin"] - games["away_elo_margin"]
    games["diff_pts_pct_season"] = games["pts_pct_season_h"] - games["pts_pct_season_a"]
    games["diff_win_pct_20"] = games["win_pct_20_h"] - games["win_pct_20_a"]
    games["diff_reg_win_pct_season"] = games["reg_win_pct_season_h"] - games["reg_win_pct_season_a"]
    games["diff_sos_20"] = games["sos_20_h"] - games["sos_20_a"]

    # 2. Expected Goals
    games["diff_xg_pct_all_season"] = games["xg_pct_all_season_h"] - games["xg_pct_all_season_a"]
    games["diff_xg_pct_5on5_season"] = games["xg_pct_5on5_season_h"] - games["xg_pct_5on5_season_a"]
    games["diff_xg_pct_5on5_20"] = games["xg_pct_5on5_20_h"] - games["xg_pct_5on5_20_a"]
    games["diff_xg_pct_5on5_10"] = games["xg_pct_5on5_10_h"] - games["xg_pct_5on5_10_a"]
    games["diff_flurry_sva_xg_pct_20"] = games["flurry_sva_xg_pct_20_h"] - games["flurry_sva_xg_pct_20_a"]
    games["diff_xgf_60_5on5_20"] = games["xgf_60_5on5_20_h"] - games["xgf_60_5on5_20_a"]
    games["diff_xga_60_5on5_20"] = games["xga_60_5on5_20_a"] - games["xga_60_5on5_20_h"]  # lower GA is better
    games["diff_xg_diff_pg_season"] = games["xg_diff_pg_season_h"] - games["xg_diff_pg_season_a"]
    games["diff_xg_ewm"] = games["xg_ewm_h"] - games["xg_ewm_a"]

    # 3. Shot Volume & Possession
    games["diff_corsi_pct_5on5_20"] = games["corsi_pct_5on5_20_h"] - games["corsi_pct_5on5_20_a"]
    games["diff_fenwick_pct_5on5_20"] = games["fenwick_pct_5on5_20_h"] - games["fenwick_pct_5on5_20_a"]
    games["diff_score_adj_fenwick_20"] = games["score_adj_fenwick_20_h"] - games["score_adj_fenwick_20_a"]
    games["diff_sog_diff_20"] = games["sog_diff_20_h"] - games["sog_diff_20_a"]
    games["diff_corsi_pct_season"] = games["corsi_pct_season_h"] - games["corsi_pct_season_a"]
    games["diff_shot_quality_20"] = games["shot_quality_20_h"] - games["shot_quality_20_a"]

    # 4. Shot Quality & High-Danger
    games["diff_hd_xg_pct_20"] = games["hd_xg_pct_20_h"] - games["hd_xg_pct_20_a"]
    games["diff_hd_shots_share_20"] = games["hd_shots_share_20_h"] - games["hd_shots_share_20_a"]
    games["diff_hd_xgf_60_20"] = games["hd_xgf_60_20_h"] - games["hd_xgf_60_20_a"]
    games["diff_hd_xga_60_20"] = games["hd_xga_60_20_a"] - games["hd_xga_60_20_h"]  # lower GA is better
    games["diff_rebound_xg_share_20"] = games["rebound_xg_share_20_h"] - games["rebound_xg_share_20_a"]
    games["diff_hd_xg_pct_season"] = games["hd_xg_pct_season_h"] - games["hd_xg_pct_season_a"]

    # 5. Scoring & Finishing
    games["diff_goal_diff_season"] = games["goal_diff_season_h"] - games["goal_diff_season_a"]
    games["diff_goal_diff_20"] = games["goal_diff_20_h"] - games["goal_diff_20_a"]
    games["diff_goal_diff_10"] = games["goal_diff_10_h"] - games["goal_diff_10_a"]
    games["diff_gsax_off_season"] = games["gsax_off_season_h"] - games["gsax_off_season_a"]
    games["diff_sh_pct_5on5_20"] = games["sh_pct_5on5_20_h"] - games["sh_pct_5on5_20_a"]
    games["diff_pdo_20"] = games["pdo_20_h"] - games["pdo_20_a"]

    # 6. Special Teams
    games["diff_pp_xg60_season"] = games["pp_xg60_season_h"] - games["pp_xg60_season_a"]
    games["diff_pk_xga60_season"] = games["pk_xga60_season_a"] - games["pk_xga60_season_h"]
    games["diff_pp_pct_season"] = games["pp_pct_season_h"] - games["pp_pct_season_a"]
    games["diff_pk_pct_season"] = games["pk_pct_season_h"] - games["pk_pct_season_a"]
    games["diff_pen_diff_20"] = games["pen_diff_20_h"] - games["pen_diff_20_a"]

    # 7. Team Goaltending
    games["diff_team_gsax60_season"] = games["team_gsax60_season_h"] - games["team_gsax60_season_a"]
    games["diff_team_gsax60_20"] = games["team_gsax60_20_h"] - games["team_gsax60_20_a"]
    games["diff_team_svpct_season"] = games["team_svpct_season_h"] - games["team_svpct_season_a"]
    games["diff_team_hd_gsax60_season"] = games["team_hd_gsax60_season_h"] - games["team_hd_gsax60_season_a"]

    # 8. Starting Goalie (2-Yr)
    games["diff_g_gsax60_this_yr_shrunk"] = games["g_gsax60_this_yr_shrunk_h"] - games["g_gsax60_this_yr_shrunk_a"]
    games["diff_g_gsax60_prev_yr_shrunk"] = games["g_gsax60_prev_yr_shrunk_h"] - games["g_gsax60_prev_yr_shrunk_a"]
    games["diff_g_gsax60_2yr_shrunk"] = games["g_gsax60_2yr_shrunk_h"] - games["g_gsax60_2yr_shrunk_a"]
    games["diff_g_svpct_this_yr_shrunk"] = games["g_svpct_this_yr_shrunk_h"] - games["g_svpct_this_yr_shrunk_a"]
    games["diff_g_svpct_2yr_shrunk"] = games["g_svpct_2yr_shrunk_h"] - games["g_svpct_2yr_shrunk_a"]
    games["diff_g_hd_gsax60_2yr_shrunk"] = games["g_hd_gsax60_2yr_shrunk_h"] - games["g_hd_gsax60_2yr_shrunk_a"]
    games["diff_g_recent5_gsax60_shrunk"] = games["g_recent5_gsax60_shrunk_h"] - games["g_recent5_gsax60_shrunk_a"]
    games["diff_g_is_backup"] = games["g_is_backup_a"] - games["g_is_backup_h"]  # +1 when away plays backup

    # 9. Rest, Schedule & Misc
    games["diff_rest_days"] = games["rest_days_h"] - games["rest_days_a"]
    games["diff_b2b"] = games["is_b2b_a"] - games["is_b2b_h"]  # +1 when away on B2B
    games["diff_games_last_7d"] = games["games_last_7d_a"] - games["games_last_7d_h"]
    games["diff_home_road_split"] = games["home_win_pct_split_h"] - games["road_win_pct_split_a"]
    games["diff_faceoff_pct_20"] = games["faceoff_pct_20_h"] - games["faceoff_pct_20_a"]
    games["diff_takeaway_giveaway_20"] = games["takeaway_giveaway_20_h"] - games["takeaway_giveaway_20_a"]

    # Combined Total-Goals (O/U) & BTTS 2+ Features (strictly pre-game)
    games["total_goals"] = games["home_goals"] + games["away_goals"]
    games["btts_2plus"] = ((games["home_goals"] >= 2) & (games["away_goals"] >= 2)).astype(int)
    games["home_sog"] = pd.to_numeric(games["shotsOnGoalFor_h"], errors="coerce").fillna(0).round().astype(int)
    games["away_sog"] = pd.to_numeric(games["shotsOnGoalFor_a"], errors="coerce").fillna(0).round().astype(int)
    games["home_pp_goals"] = pd.to_numeric(games["goalsFor_pp_h"], errors="coerce").fillna(0).round().astype(int)
    games["away_pp_goals"] = pd.to_numeric(games["goalsFor_pp_a"], errors="coerce").fillna(0).round().astype(int)
    games["home_pp_opp"] = np.maximum(
        games["home_pp_goals"],
        pd.to_numeric(games["penaltiesAgainst_h"], errors="coerce").fillna(0).round().astype(int),
    )
    games["away_pp_opp"] = np.maximum(
        games["away_pp_goals"],
        pd.to_numeric(games["penaltiesAgainst_a"], errors="coerce").fillna(0).round().astype(int),
    )

    games["sum_xgf_60_5on5_20"] = games["xgf_60_5on5_20_h"] + games["xgf_60_5on5_20_a"]
    games["sum_xga_60_5on5_20"] = games["xga_60_5on5_20_h"] + games["xga_60_5on5_20_a"]
    games["sum_hd_xgf_60_20"] = games["hd_xgf_60_20_h"] + games["hd_xgf_60_20_a"]
    games["sum_hd_xga_60_20"] = games["hd_xga_60_20_h"] + games["hd_xga_60_20_a"]
    games["sum_pp_xg60_season"] = games["pp_xg60_season_h"] + games["pp_xg60_season_a"]
    games["sum_pk_xga60_season"] = games["pk_xga60_season_h"] + games["pk_xga60_season_a"]
    games["sum_pp_pct_season"] = games["pp_pct_season_h"] + games["pp_pct_season_a"]
    games["sum_pk_pct_season"] = games["pk_pct_season_h"] + games["pk_pct_season_a"]
    games["sum_sh_pct_5on5_20"] = games["sh_pct_5on5_20_h"] + games["sh_pct_5on5_20_a"]
    games["sum_pdo_20"] = games["pdo_20_h"] + games["pdo_20_a"]
    games["sum_g_gsax60_2yr_shrunk"] = games["g_gsax60_2yr_shrunk_h"] + games["g_gsax60_2yr_shrunk_a"]
    games["sum_g_gsax60_this_yr_shrunk"] = games["g_gsax60_this_yr_shrunk_h"] + games["g_gsax60_this_yr_shrunk_a"]
    games["sum_g_svpct_2yr_shrunk"] = games["g_svpct_2yr_shrunk_h"] + games["g_svpct_2yr_shrunk_a"]
    games["sum_g_is_backup"] = games["g_is_backup_h"] + games["g_is_backup_a"]
    games["sum_b2b"] = games["is_b2b_h"] + games["is_b2b_a"]
    games["abs_diff_elo"] = np.abs(games["diff_elo"])
    games["abs_diff_xg_5on5"] = np.abs(games["diff_xg_pct_5on5_20"])

    # Ensure zero NaNs in feature columns
    for col in FEATURE_COLS + BTTS2_FEATURE_COLS:
        games[col] = pd.to_numeric(games[col], errors="coerce").fillna(0.0)

    meta_cols = [
        "gameId",
        "season",
        "game_date",
        "gameDate_dt",
        "home_team",
        "away_team",
        "home_goals",
        "away_goals",
        "total_goals",
        "btts_2plus",
        "home_sog",
        "away_sog",
        "home_pp_goals",
        "away_pp_goals",
        "home_pp_opp",
        "away_pp_opp",
        "home_win",
        "home_elo",
        "away_elo",
        "goalie_id_h",
        "goalie_name_h",
        "g_is_backup_h",
        "g_gsax60_2yr_shrunk_h",
        "g_svpct_2yr_shrunk_h",
        "goalie_id_a",
        "goalie_name_a",
        "g_is_backup_a",
        "g_gsax60_2yr_shrunk_a",
        "g_svpct_2yr_shrunk_a",
        "is_b2b_h",
        "is_b2b_a",
        "rest_days_h",
        "rest_days_a",
    ]

    all_feat_cols = list(dict.fromkeys(FEATURE_COLS + BTTS2_FEATURE_COLS))
    out_df = games[meta_cols + all_feat_cols].copy()
    print(f"Built matchup dataset: {len(out_df):,} games across seasons {sorted(out_df['season'].unique().tolist())}, {len(FEATURE_COLS)} ML features + {len(BTTS2_FEATURE_COLS)} O/U & BTTS features.")

    live_context = {
        "team_state": latest_team_state,
        "latest_elo": latest_elo,
        "goalie_state": goalie_live_state,
        "team_games_matched": matched_cnt,
        "team_games_total": before_cnt,
    }
    return out_df, live_context


def extract_live_matchup_features(
    home_team: str,
    away_team: str,
    game_date_str: str,
    home_goalie_feats: dict[str, float],
    away_goalie_feats: dict[str, float],
    live_context: dict[str, Any],
) -> tuple[dict[str, float], dict[str, Any]]:
    """
    Construct the exact 56 ML + 17 Total Goals / BTTS 2+ feature dictionary for an upcoming NHL game
    using the same formulas as historical training/backtest (zero train/serve skew).
    """
    home_team = normalize_team(home_team)
    away_team = normalize_team(away_team)
    ts = live_context["team_state"]
    elo_map = live_context["latest_elo"]

    hs = ts[home_team]
    as_ = ts[away_team]

    h_elo = elo_map.get(_franchise_key(home_team), {"elo": 1500.0, "elo_margin": 1500.0})
    a_elo = elo_map.get(_franchise_key(away_team), {"elo": 1500.0, "elo_margin": 1500.0})

    game_dt = datetime.strptime(game_date_str, "%Y-%m-%d")

    def calc_rest(dates_list: list[str]) -> tuple[float, float, float]:
        past = [datetime.strptime(d, "%Y-%m-%d") for d in dates_list if d < game_date_str]
        if not past:
            return 3.0, 0.0, 2.0
        diff = (game_dt - past[-1]).days
        rest = float(min(max(diff, 1), 5))
        b2b = 1.0 if diff <= 1 else 0.0
        g7 = float(sum(1 for d in past if 0 < (game_dt - d).days <= 7))
        return rest, b2b, g7

    h_rest, h_b2b, h_g7 = calc_rest(hs["game_dates"])
    a_rest, a_b2b, a_g7 = calc_rest(as_["game_dates"])

    feats: dict[str, float] = {
        # 1. Elo & Power
        "diff_elo": h_elo["elo"] - a_elo["elo"],
        "diff_elo_margin": h_elo["elo_margin"] - a_elo["elo_margin"],
        "diff_pts_pct_season": hs["pts_pct_season"] - as_["pts_pct_season"],
        "diff_win_pct_20": hs["win_pct_20"] - as_["win_pct_20"],
        "diff_reg_win_pct_season": hs["reg_win_pct_season"] - as_["reg_win_pct_season"],
        "diff_sos_20": hs["sos_20"] - as_["sos_20"],
        # 2. Expected Goals
        "diff_xg_pct_all_season": hs["xg_pct_all_season"] - as_["xg_pct_all_season"],
        "diff_xg_pct_5on5_season": hs["xg_pct_5on5_season"] - as_["xg_pct_5on5_season"],
        "diff_xg_pct_5on5_20": hs["xg_pct_5on5_20"] - as_["xg_pct_5on5_20"],
        "diff_xg_pct_5on5_10": hs["xg_pct_5on5_10"] - as_["xg_pct_5on5_10"],
        "diff_flurry_sva_xg_pct_20": hs["flurry_sva_xg_pct_20"] - as_["flurry_sva_xg_pct_20"],
        "diff_xgf_60_5on5_20": hs["xgf_60_5on5_20"] - as_["xgf_60_5on5_20"],
        "diff_xga_60_5on5_20": as_["xga_60_5on5_20"] - hs["xga_60_5on5_20"],
        "diff_xg_diff_pg_season": hs["xg_diff_pg_season"] - as_["xg_diff_pg_season"],
        "diff_xg_ewm": hs["xg_ewm"] - as_["xg_ewm"],
        # 3. Shot Volume & Possession
        "diff_corsi_pct_5on5_20": hs["corsi_pct_5on5_20"] - as_["corsi_pct_5on5_20"],
        "diff_fenwick_pct_5on5_20": hs["fenwick_pct_5on5_20"] - as_["fenwick_pct_5on5_20"],
        "diff_score_adj_fenwick_20": hs["score_adj_fenwick_20"] - as_["score_adj_fenwick_20"],
        "diff_sog_diff_20": hs["sog_diff_20"] - as_["sog_diff_20"],
        "diff_corsi_pct_season": hs["corsi_pct_season"] - as_["corsi_pct_season"],
        "diff_shot_quality_20": hs["shot_quality_20"] - as_["shot_quality_20"],
        # 4. Shot Quality & High-Danger
        "diff_hd_xg_pct_20": hs["hd_xg_pct_20"] - as_["hd_xg_pct_20"],
        "diff_hd_shots_share_20": hs["hd_shots_share_20"] - as_["hd_shots_share_20"],
        "diff_hd_xgf_60_20": hs["hd_xgf_60_20"] - as_["hd_xgf_60_20"],
        "diff_hd_xga_60_20": as_["hd_xga_60_20"] - hs["hd_xga_60_20"],
        "diff_rebound_xg_share_20": hs["rebound_xg_share_20"] - as_["rebound_xg_share_20"],
        "diff_hd_xg_pct_season": hs["hd_xg_pct_season"] - as_["hd_xg_pct_season"],
        # 5. Scoring & Finishing
        "diff_goal_diff_season": hs["goal_diff_season"] - as_["goal_diff_season"],
        "diff_goal_diff_20": hs["goal_diff_20"] - as_["goal_diff_20"],
        "diff_goal_diff_10": hs["goal_diff_10"] - as_["goal_diff_10"],
        "diff_gsax_off_season": hs["gsax_off_season"] - as_["gsax_off_season"],
        "diff_sh_pct_5on5_20": hs["sh_pct_5on5_20"] - as_["sh_pct_5on5_20"],
        "diff_pdo_20": hs["pdo_20"] - as_["pdo_20"],
        # 6. Special Teams
        "diff_pp_xg60_season": hs["pp_xg60_season"] - as_["pp_xg60_season"],
        "diff_pk_xga60_season": as_["pk_xga60_season"] - hs["pk_xga60_season"],
        "diff_pp_pct_season": hs["pp_pct_season"] - as_["pp_pct_season"],
        "diff_pk_pct_season": hs["pk_pct_season"] - as_["pk_pct_season"],
        "diff_pen_diff_20": hs["pen_diff_20"] - as_["pen_diff_20"],
        # 7. Team Goaltending
        "diff_team_gsax60_season": hs["team_gsax60_season"] - as_["team_gsax60_season"],
        "diff_team_gsax60_20": hs["team_gsax60_20"] - as_["team_gsax60_20"],
        "diff_team_svpct_season": hs["team_svpct_season"] - as_["team_svpct_season"],
        "diff_team_hd_gsax60_season": hs["team_hd_gsax60_season"] - as_["team_hd_gsax60_season"],
        # 8. Starting Goalie (2-Yr)
        "diff_g_gsax60_this_yr_shrunk": home_goalie_feats["g_gsax60_this_yr_shrunk"] - away_goalie_feats["g_gsax60_this_yr_shrunk"],
        "diff_g_gsax60_prev_yr_shrunk": home_goalie_feats["g_gsax60_prev_yr_shrunk"] - away_goalie_feats["g_gsax60_prev_yr_shrunk"],
        "diff_g_gsax60_2yr_shrunk": home_goalie_feats["g_gsax60_2yr_shrunk"] - away_goalie_feats["g_gsax60_2yr_shrunk"],
        "diff_g_svpct_this_yr_shrunk": home_goalie_feats["g_svpct_this_yr_shrunk"] - away_goalie_feats["g_svpct_this_yr_shrunk"],
        "diff_g_svpct_2yr_shrunk": home_goalie_feats["g_svpct_2yr_shrunk"] - away_goalie_feats["g_svpct_2yr_shrunk"],
        "diff_g_hd_gsax60_2yr_shrunk": home_goalie_feats["g_hd_gsax60_2yr_shrunk"] - away_goalie_feats["g_hd_gsax60_2yr_shrunk"],
        "diff_g_recent5_gsax60_shrunk": home_goalie_feats["g_recent5_gsax60_shrunk"] - away_goalie_feats["g_recent5_gsax60_shrunk"],
        "diff_g_is_backup": away_goalie_feats["g_is_backup"] - home_goalie_feats["g_is_backup"],
        # 9. Rest, Schedule & Misc
        "diff_rest_days": h_rest - a_rest,
        "diff_b2b": a_b2b - h_b2b,
        "diff_games_last_7d": a_g7 - h_g7,
        "diff_home_road_split": hs["home_win_pct_split"] - as_["road_win_pct_split"],
        "diff_faceoff_pct_20": hs["faceoff_pct_20"] - as_["faceoff_pct_20"],
        "diff_takeaway_giveaway_20": hs["takeaway_giveaway_20"] - as_["takeaway_giveaway_20"],
        # Combined Total-Goals (O/U) & BTTS 2+ features
        "sum_xgf_60_5on5_20": hs["xgf_60_5on5_20"] + as_["xgf_60_5on5_20"],
        "sum_xga_60_5on5_20": hs["xga_60_5on5_20"] + as_["xga_60_5on5_20"],
        "sum_hd_xgf_60_20": hs["hd_xgf_60_20"] + as_["hd_xgf_60_20"],
        "sum_hd_xga_60_20": hs["hd_xga_60_20"] + as_["hd_xga_60_20"],
        "sum_pp_xg60_season": hs["pp_xg60_season"] + as_["pp_xg60_season"],
        "sum_pk_xga60_season": hs["pk_xga60_season"] + as_["pk_xga60_season"],
        "sum_pp_pct_season": hs["pp_pct_season"] + as_["pp_pct_season"],
        "sum_pk_pct_season": hs["pk_pct_season"] + as_["pk_pct_season"],
        "sum_sh_pct_5on5_20": hs["sh_pct_5on5_20"] + as_["sh_pct_5on5_20"],
        "sum_pdo_20": hs["pdo_20"] + as_["pdo_20"],
        "sum_g_gsax60_2yr_shrunk": home_goalie_feats["g_gsax60_2yr_shrunk"] + away_goalie_feats["g_gsax60_2yr_shrunk"],
        "sum_g_gsax60_this_yr_shrunk": home_goalie_feats["g_gsax60_this_yr_shrunk"] + away_goalie_feats["g_gsax60_this_yr_shrunk"],
        "sum_g_svpct_2yr_shrunk": home_goalie_feats["g_svpct_2yr_shrunk"] + away_goalie_feats["g_svpct_2yr_shrunk"],
        "sum_g_is_backup": home_goalie_feats["g_is_backup"] + away_goalie_feats["g_is_backup"],
        "sum_b2b": h_b2b + a_b2b,
        "abs_diff_elo": abs(h_elo["elo"] - a_elo["elo"]),
        "abs_diff_xg_5on5": abs(hs["xg_pct_5on5_20"] - as_["xg_pct_5on5_20"]),
    }

    context = {
        "homeElo": round(float(h_elo["elo"]), 1),
        "awayElo": round(float(a_elo["elo"]), 1),
        "homeRestDays": int(h_rest),
        "awayRestDays": int(a_rest),
        "homeB2B": bool(h_b2b >= 0.5),
        "awayB2B": bool(a_b2b >= 0.5),
        "homeXgPct": round(float(hs["xg_pct_5on5_20"]) * 100.0, 1),
        "awayXgPct": round(float(as_["xg_pct_5on5_20"]) * 100.0, 1),
        "homeCorsiPct": round(float(hs["corsi_pct_5on5_20"]) * 100.0, 1),
        "awayCorsiPct": round(float(as_["corsi_pct_5on5_20"]) * 100.0, 1),
        "homeL10": hs["l10_record"],
        "awayL10": as_["l10_record"],
    }
    return feats, context
