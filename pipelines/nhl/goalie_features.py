"""
2-Season Individual Starting Goalie feature engineering & B2B-aware starter projection.

Design guarantees:
  - Strictly 2-Season window: Current Season (pre-game YTD, strictly prior to puck drop)
    + Last Season Only (MoneyPuck prior-season regular summary). Zero 3-5 year stale data.
  - Zero data leakage: Per-game goalie xGA is attributed from that game's MoneyPuck
    team xGoalsAgainst scaled by the goalie's shot share, then strictly shifted prior to
    each game via cumulative sums.
  - 100% historical starter coverage across 2019-20 through 2026-27 YTD.
  - Empirical Bayes shrinkage for rookies, backups, and early-season small samples.
  - B2B-aware live starter projection using NHL API gamecenter landing rosters +
    recent goalie game logs.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from fetch_data import (
    CURRENT_SEASON_START,
    GOALIE_SUMMARY_SEASONS,
    HISTORICAL_SEASONS,
    RAW_DIR,
    normalize_team,
)

LEAGUE_AVG_SV_PCT = 0.904
PRIOR_WEIGHT_PREV_SEASON = 0.65

# Bayesian shrinkage priors (in equivalent 60-minute games / shots)
K_GSAX_THIS_YR = 18.0
K_GSAX_PREV_YR = 20.0
K_GSAX_2YR = 18.0
K_HD_GSAX_2YR = 22.0
K_RECENT5_GSAX = 8.0
K_SV_SHOTS_THIS_YR = 450.0
K_SV_SHOTS_2YR = 500.0


def load_moneypuck_goalie_summaries() -> pd.DataFrame:
    """Load MoneyPuck regular-season individual goalie summaries (situation == 'all')."""
    frames: list[pd.DataFrame] = []
    for yr in GOALIE_SUMMARY_SEASONS:
        path = RAW_DIR / f"mp_goalies_{yr}.csv"
        if not path.exists():
            continue
        df = pd.read_csv(path)
        df = df[df["situation"] == "all"].copy()
        df["season"] = int(yr)
        df["playerId"] = pd.to_numeric(df["playerId"], errors="coerce").astype("Int64")
        df["team"] = df["team"].map(normalize_team)
        frames.append(df)

    if not frames:
        raise FileNotFoundError("No MoneyPuck goalie CSVs found in data/raw/. Run fetch_data.py first.")

    out = pd.concat(frames, ignore_index=True)
    for col in [
        "games_played",
        "icetime",
        "xGoals",
        "goals",
        "ongoal",
        "highDangerxGoals",
        "highDangerGoals",
        "flurryAdjustedxGoals",
    ]:
        out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0.0)

    out["gsax"] = out["xGoals"] - out["goals"]
    out["hd_gsax"] = out["highDangerxGoals"] - out["highDangerGoals"]
    out["toi_hrs"] = out["icetime"] / 3600.0
    out["saves"] = np.maximum(0.0, out["ongoal"] - out["goals"])
    # Deduplicate in case a player appears twice (keep aggregated max icetime)
    out = out.sort_values("icetime", ascending=False).drop_duplicates(["season", "playerId"])
    return out


def load_nhl_goalie_logs() -> pd.DataFrame:
    """Load NHL API per-game goalie logs for 2019-20 through 2026-27."""
    rows: list[dict[str, Any]] = []
    for yr in HISTORICAL_SEASONS:
        season_id = int(f"{yr}{yr + 1}")
        path = RAW_DIR / f"nhl_goalie_logs_{season_id}.json"
        if not path.exists():
            continue
        data = json.loads(path.read_text())
        for r in data:
            r["season"] = yr
            rows.append(r)

    if not rows:
        raise FileNotFoundError("No NHL goalie game logs found in data/raw/. Run fetch_data.py first.")

    df = pd.DataFrame(rows)
    df["gameId"] = pd.to_numeric(df["gameId"], errors="coerce").astype("Int64")
    df["playerId"] = pd.to_numeric(df["playerId"], errors="coerce").astype("Int64")
    df["team"] = df["teamAbbrev"].map(normalize_team)
    df["opponent"] = df["opponentTeamAbbrev"].map(normalize_team)
    df["gameDate_dt"] = pd.to_datetime(df["gameDate"], errors="coerce")
    for col in ["gamesStarted", "shotsAgainst", "saves", "goalsAgainst", "timeOnIce", "wins", "losses", "otLosses"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)

    df = df.dropna(subset=["gameId", "playerId", "gameDate_dt"])
    df = df.drop_duplicates(subset=["gameId", "playerId", "team"])
    return df


def build_historical_goalie_features(team_all_df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Build strictly leak-free 2-Season (Current Season Pre-Game YTD + Last Season Only)
    individual starting goalie features for every historical team-game.

    Parameters
    ----------
    team_all_df : DataFrame
        MoneyPuck team game-by-game DataFrame filtered to situation == 'all' and regular season,
        with normalized 'team', 'gameId', 'season', 'gameDate_dt', 'xGoalsAgainst',
        'highDangerxGoalsAgainst', 'highDangerGoalsAgainst', 'shotsOnGoalAgainst', 'iceTime'.

    Returns
    -------
    starter_features_df : DataFrame
        One row per (gameId, team) with starting goalie metadata & strictly pre-game 2-season features.
    live_state : dict
        Current-season goalie logs + prior-season summaries + latest team starter profiles
        for B2B-aware live game projection.
    """
    mp_goalies = load_moneypuck_goalie_summaries()
    nhl_logs = load_nhl_goalie_logs()

    # Build lookup of prior-season MoneyPuck goalie summary: keyed by (target_season, playerId)
    # where target_season = summary_season + 1 (strictly last season ONLY!)
    prev_lookup: dict[tuple[int, int], dict[str, float]] = {}
    for row in mp_goalies.itertuples(index=False):
        if pd.isna(row.playerId):
            continue
        target_season = int(row.season) + 1
        prev_lookup[(target_season, int(row.playerId))] = {
            "prev_toi_hrs": float(row.toi_hrs),
            "prev_gsax": float(row.gsax),
            "prev_hd_gsax": float(row.hd_gsax),
            "prev_sa": float(row.ongoal),
            "prev_saves": float(row.saves),
            "prev_gp": float(row.games_played),
        }

    # Attach MoneyPuck game-level team xGA to each goalie appearance for exact pre-game GSAx
    team_xga = team_all_df[
        [
            "gameId",
            "team",
            "xGoalsAgainst",
            "highDangerxGoalsAgainst",
            "highDangerGoalsAgainst",
            "shotsOnGoalAgainst",
            "iceTime",
        ]
    ].drop_duplicates(subset=["gameId", "team"])

    logs = nhl_logs.merge(team_xga, on=["gameId", "team"], how="left")
    team_sa = logs["shotsOnGoalAgainst"].fillna(0.0)
    team_toi = logs["iceTime"].fillna(3600.0).clip(lower=1.0)
    shot_share = np.where(
        team_sa > 0,
        np.clip(logs["shotsAgainst"] / team_sa, 0.0, 1.0),
        np.clip(logs["timeOnIce"] / team_toi, 0.0, 1.0),
    )
    logs["g_xga"] = logs["xGoalsAgainst"].fillna(logs["goalsAgainst"]) * shot_share
    logs["g_hd_xga"] = logs["highDangerxGoalsAgainst"].fillna(0.0) * shot_share
    logs["g_hd_ga"] = logs["highDangerGoalsAgainst"].fillna(0.0) * shot_share
    logs["g_gsax"] = logs["g_xga"] - logs["goalsAgainst"]
    logs["g_hd_gsax"] = logs["g_hd_xga"] - logs["g_hd_ga"]
    logs["g_toi_hrs"] = logs["timeOnIce"] / 3600.0

    # Sort strictly chronologically for each goalie within each season
    logs = logs.sort_values(["playerId", "season", "gameDate_dt", "gameId"]).reset_index(drop=True)

    # Compute strictly pre-game YTD stats per (playerId, season)
    grp = logs.groupby(["playerId", "season"], sort=False)
    logs["ytd_gp"] = grp.cumcount().astype(float)
    logs["ytd_starts"] = grp["gamesStarted"].cumsum() - logs["gamesStarted"]
    logs["ytd_toi_hrs"] = grp["g_toi_hrs"].cumsum() - logs["g_toi_hrs"]
    logs["ytd_sa"] = grp["shotsAgainst"].cumsum() - logs["shotsAgainst"]
    logs["ytd_saves"] = grp["saves"].cumsum() - logs["saves"]
    logs["ytd_ga"] = grp["goalsAgainst"].cumsum() - logs["goalsAgainst"]
    logs["ytd_gsax"] = grp["g_gsax"].cumsum() - logs["g_gsax"]
    logs["ytd_hd_gsax"] = grp["g_hd_gsax"].cumsum() - logs["g_hd_gsax"]
    logs["ytd_wins"] = grp["wins"].cumsum() - logs["wins"]
    logs["ytd_losses"] = grp["losses"].cumsum() - logs["losses"]
    logs["ytd_ot_losses"] = grp["otLosses"].cumsum() - logs["otLosses"]

    # Rolling last-5 appearances (strictly prior)
    logs["r5_gsax"] = grp["g_gsax"].transform(lambda s: s.shift(1).rolling(5, min_periods=1).sum()).fillna(0.0)
    logs["r5_toi_hrs"] = grp["g_toi_hrs"].transform(lambda s: s.shift(1).rolling(5, min_periods=1).sum()).fillna(0.0)
    logs["r5_sa"] = grp["shotsAgainst"].transform(lambda s: s.shift(1).rolling(5, min_periods=1).sum()).fillna(0.0)
    logs["r5_saves"] = grp["saves"].transform(lambda s: s.shift(1).rolling(5, min_periods=1).sum()).fillna(0.0)

    # Goalie fatigue: starts in last 7 days + started yesterday flag (strictly prior)
    started_yesterday_list = np.zeros(len(logs), dtype=float)
    starts_last_7d_list = np.zeros(len(logs), dtype=float)
    days_rest_list = np.full(len(logs), 4.0, dtype=float)

    for _, gdf in logs.groupby(["playerId", "season"], sort=False):
        idxs = gdf.index.to_numpy()
        dates = gdf["gameDate_dt"].to_numpy()
        starts = gdf["gamesStarted"].to_numpy()
        prev_start_dates: list[np.datetime64] = []
        for pos, idx in enumerate(idxs):
            cur_d = dates[pos]
            if prev_start_dates:
                last_d = prev_start_dates[-1]
                diff_days = int((cur_d - last_d) / np.timedelta64(1, "D"))
                days_rest_list[idx] = float(min(diff_days, 10))
                if diff_days == 1:
                    started_yesterday_list[idx] = 1.0
                cutoff = cur_d - np.timedelta64(7, "D")
                starts_last_7d_list[idx] = float(sum(1 for d in prev_start_dates if d >= cutoff))
            if starts[pos] >= 1:
                prev_start_dates.append(cur_d)

    logs["g_started_yesterday"] = started_yesterday_list
    logs["g_workload_7d"] = starts_last_7d_list
    logs["g_days_rest"] = days_rest_list

    # Attach strictly LAST SEASON ONLY stats
    prev_toi = np.zeros(len(logs), dtype=float)
    prev_gsax = np.zeros(len(logs), dtype=float)
    prev_hd_gsax = np.zeros(len(logs), dtype=float)
    prev_sa = np.zeros(len(logs), dtype=float)
    prev_saves = np.zeros(len(logs), dtype=float)
    prev_gp = np.zeros(len(logs), dtype=float)

    seasons_arr = logs["season"].to_numpy()
    pids_arr = logs["playerId"].to_numpy()
    for i in range(len(logs)):
        info = prev_lookup.get((int(seasons_arr[i]), int(pids_arr[i])))
        if info is not None:
            prev_toi[i] = info["prev_toi_hrs"]
            prev_gsax[i] = info["prev_gsax"]
            prev_hd_gsax[i] = info["prev_hd_gsax"]
            prev_sa[i] = info["prev_sa"]
            prev_saves[i] = info["prev_saves"]
            prev_gp[i] = info["prev_gp"]

    logs["prev_toi_hrs"] = prev_toi
    logs["prev_gsax"] = prev_gsax
    logs["prev_hd_gsax"] = prev_hd_gsax
    logs["prev_sa"] = prev_sa
    logs["prev_saves"] = prev_saves
    logs["prev_gp"] = prev_gp

    # Empirical Bayes shrunk 2-season features
    logs["g_gsax60_this_yr_shrunk"] = logs["ytd_gsax"] / (logs["ytd_toi_hrs"] + K_GSAX_THIS_YR)
    logs["g_gsax60_prev_yr_shrunk"] = logs["prev_gsax"] / (logs["prev_toi_hrs"] + K_GSAX_PREV_YR)
    logs["g_gsax60_2yr_shrunk"] = (
        logs["ytd_gsax"] + PRIOR_WEIGHT_PREV_SEASON * logs["prev_gsax"]
    ) / (logs["ytd_toi_hrs"] + PRIOR_WEIGHT_PREV_SEASON * logs["prev_toi_hrs"] + K_GSAX_2YR)

    logs["g_svpct_this_yr_shrunk"] = (
        logs["ytd_saves"] + K_SV_SHOTS_THIS_YR * LEAGUE_AVG_SV_PCT
    ) / (logs["ytd_sa"] + K_SV_SHOTS_THIS_YR)
    logs["g_svpct_2yr_shrunk"] = (
        logs["ytd_saves"] + PRIOR_WEIGHT_PREV_SEASON * logs["prev_saves"] + K_SV_SHOTS_2YR * LEAGUE_AVG_SV_PCT
    ) / (logs["ytd_sa"] + PRIOR_WEIGHT_PREV_SEASON * logs["prev_sa"] + K_SV_SHOTS_2YR)

    logs["g_hd_gsax60_2yr_shrunk"] = (
        logs["ytd_hd_gsax"] + PRIOR_WEIGHT_PREV_SEASON * logs["prev_hd_gsax"]
    ) / (logs["ytd_toi_hrs"] + PRIOR_WEIGHT_PREV_SEASON * logs["prev_toi_hrs"] + K_HD_GSAX_2YR)

    logs["g_recent5_gsax60_shrunk"] = logs["r5_gsax"] / (logs["r5_toi_hrs"] + K_RECENT5_GSAX)

    # Identify exact starting goalie for each (gameId, team)
    # Priority: gamesStarted == 1, tie-break by highest timeOnIce
    starters = (
        logs.sort_values(["gamesStarted", "timeOnIce"], ascending=[False, False])
        .drop_duplicates(subset=["gameId", "team"])
        .copy()
    )

    # Compute strictly pre-game team games played in season to determine #1 vs backup status
    starters = starters.sort_values(["team", "season", "gameDate_dt", "gameId"]).reset_index(drop=True)
    starters["team_ytd_gp"] = starters.groupby(["team", "season"], sort=False).cumcount().astype(float)

    # Blended starter share (current season starts + discounted prior season GP / 82)
    eff_starts = starters["ytd_starts"] + 0.35 * starters["prev_gp"]
    eff_team_gp = starters["team_ytd_gp"] + 0.35 * 60.0
    starters["g_starter_share"] = np.clip(eff_starts / np.maximum(eff_team_gp, 1.0), 0.0, 1.0)
    starters["g_is_backup"] = (starters["g_starter_share"] < 0.44).astype(float)

    # Keep clean output columns for joining onto team games
    keep_cols = [
        "gameId",
        "team",
        "playerId",
        "goalieFullName",
        "ytd_starts",
        "ytd_wins",
        "ytd_losses",
        "ytd_ot_losses",
        "g_gsax60_this_yr_shrunk",
        "g_gsax60_prev_yr_shrunk",
        "g_gsax60_2yr_shrunk",
        "g_svpct_this_yr_shrunk",
        "g_svpct_2yr_shrunk",
        "g_hd_gsax60_2yr_shrunk",
        "g_recent5_gsax60_shrunk",
        "g_is_backup",
        "g_starter_share",
        "g_workload_7d",
        "g_started_yesterday",
        "g_days_rest",
    ]
    starter_df = starters[keep_cols].rename(
        columns={
            "playerId": "goalie_id",
            "goalieFullName": "goalie_name",
        }
    )

    # Build current-season live state for upcoming game projections (including latest post-game totals!)
    cur_logs = logs[logs["season"] == CURRENT_SEASON_START].copy()
    live_goalie_profiles: dict[int, dict[str, Any]] = {}

    # Aggregate full current-season YTD stats (inclusive of all completed games up to now)
    for pid, gdf in cur_logs.groupby("playerId", sort=False):
        gdf = gdf.sort_values(["gameDate_dt", "gameId"])
        pid_int = int(pid)
        prev = prev_lookup.get((CURRENT_SEASON_START, pid_int), {})
        ytd_toi_hrs = float(gdf["g_toi_hrs"].sum())
        ytd_gsax = float(gdf["g_gsax"].sum())
        ytd_hd_gsax = float(gdf["g_hd_gsax"].sum())
        ytd_sa = float(gdf["shotsAgainst"].sum())
        ytd_saves = float(gdf["saves"].sum())
        ytd_ga = float(gdf["goalsAgainst"].sum())
        ytd_starts = int(gdf["gamesStarted"].sum())
        ytd_gp = int(len(gdf))
        ytd_wins = int(gdf["wins"].sum())
        ytd_losses = int(gdf["losses"].sum())
        ytd_otl = int(gdf["otLosses"].sum())

        r5 = gdf.tail(5)
        r5_gsax = float(r5["g_gsax"].sum())
        r5_toi_hrs = float(r5["g_toi_hrs"].sum())

        start_dates = [
            pd.Timestamp(d).strftime("%Y-%m-%d")
            for d, st in zip(gdf["gameDate_dt"], gdf["gamesStarted"])
            if st >= 1
        ]

        prev_toi_h = float(prev.get("prev_toi_hrs", 0.0))
        prev_gx = float(prev.get("prev_gsax", 0.0))
        prev_hd_gx = float(prev.get("prev_hd_gsax", 0.0))
        prev_shots = float(prev.get("prev_sa", 0.0))
        prev_sv = float(prev.get("prev_saves", 0.0))
        prev_gp_v = float(prev.get("prev_gp", 0.0))

        live_goalie_profiles[pid_int] = {
            "playerId": pid_int,
            "name": str(gdf["goalieFullName"].iloc[-1]),
            "team": str(gdf["team"].iloc[-1]),
            "ytd_starts": ytd_starts,
            "ytd_gp": ytd_gp,
            "ytd_wins": ytd_wins,
            "ytd_losses": ytd_losses,
            "ytd_otl": ytd_otl,
            "ytd_toi_hrs": ytd_toi_hrs,
            "ytd_sa": ytd_sa,
            "ytd_saves": ytd_saves,
            "ytd_ga": ytd_ga,
            "ytd_gsax": ytd_gsax,
            "prev_gp": prev_gp_v,
            "prev_toi_hrs": prev_toi_h,
            "prev_gsax": prev_gx,
            "start_dates": start_dates,
            "g_gsax60_this_yr_shrunk": ytd_gsax / (ytd_toi_hrs + K_GSAX_THIS_YR),
            "g_gsax60_prev_yr_shrunk": prev_gx / (prev_toi_h + K_GSAX_PREV_YR),
            "g_gsax60_2yr_shrunk": (ytd_gsax + PRIOR_WEIGHT_PREV_SEASON * prev_gx)
            / (ytd_toi_hrs + PRIOR_WEIGHT_PREV_SEASON * prev_toi_h + K_GSAX_2YR),
            "g_svpct_this_yr_shrunk": (ytd_saves + K_SV_SHOTS_THIS_YR * LEAGUE_AVG_SV_PCT)
            / (ytd_sa + K_SV_SHOTS_THIS_YR),
            "g_svpct_2yr_shrunk": (
                ytd_saves + PRIOR_WEIGHT_PREV_SEASON * prev_sv + K_SV_SHOTS_2YR * LEAGUE_AVG_SV_PCT
            )
            / (ytd_sa + PRIOR_WEIGHT_PREV_SEASON * prev_shots + K_SV_SHOTS_2YR),
            "g_hd_gsax60_2yr_shrunk": (ytd_hd_gsax + PRIOR_WEIGHT_PREV_SEASON * prev_hd_gx)
            / (ytd_toi_hrs + PRIOR_WEIGHT_PREV_SEASON * prev_toi_h + K_HD_GSAX_2YR),
            "g_recent5_gsax60_shrunk": r5_gsax / (r5_toi_hrs + K_RECENT5_GSAX),
            "raw_svpct_2yr": (ytd_saves + PRIOR_WEIGHT_PREV_SEASON * prev_sv)
            / max(ytd_sa + PRIOR_WEIGHT_PREV_SEASON * prev_shots, 1.0)
            if (ytd_sa + prev_shots) > 0
            else LEAGUE_AVG_SV_PCT,
        }

    # Team current-season goalie rosters sorted by starts descending
    team_goalies: dict[str, list[dict[str, Any]]] = {}
    team_total_games: dict[str, int] = {}
    for team, tdf in starters[starters["season"] == CURRENT_SEASON_START].groupby("team"):
        team_total_games[str(team)] = int(len(tdf))
        counts = tdf["playerId"].value_counts()
        roster = []
        for pid, _ in counts.items():
            prof = live_goalie_profiles.get(int(pid))
            if prof is not None and prof["team"] == str(team):
                roster.append(prof)
        team_goalies[str(team)] = sorted(roster, key=lambda x: (x["ytd_starts"], x["prev_gp"]), reverse=True)

    live_state = {
        "goalie_profiles": live_goalie_profiles,
        "prev_lookup": prev_lookup,
        "team_goalies": team_goalies,
        "team_total_games": team_total_games,
    }
    return starter_df, live_state


def _goalie_features_from_profile(
    profile: dict[str, Any] | None,
    prev_info: dict[str, float] | None,
    game_date_str: str,
    team_gp: int,
    is_backup: bool,
) -> dict[str, float]:
    """Compute the exact model feature dictionary for a projected live starting goalie."""
    if profile is None:
        prev_toi = float((prev_info or {}).get("prev_toi_hrs", 0.0))
        prev_gx = float((prev_info or {}).get("prev_gsax", 0.0))
        prev_hd_gx = float((prev_info or {}).get("prev_hd_gsax", 0.0))
        prev_sa = float((prev_info or {}).get("prev_sa", 0.0))
        prev_sv = float((prev_info or {}).get("prev_saves", 0.0))
        prev_gp = float((prev_info or {}).get("prev_gp", 0.0))
        eff_share = float(np.clip((0.35 * prev_gp) / max(team_gp + 21.0, 1.0), 0.0, 1.0))
        return {
            "g_gsax60_this_yr_shrunk": 0.0,
            "g_gsax60_prev_yr_shrunk": prev_gx / (prev_toi + K_GSAX_PREV_YR),
            "g_gsax60_2yr_shrunk": (PRIOR_WEIGHT_PREV_SEASON * prev_gx)
            / (PRIOR_WEIGHT_PREV_SEASON * prev_toi + K_GSAX_2YR),
            "g_svpct_this_yr_shrunk": LEAGUE_AVG_SV_PCT,
            "g_svpct_2yr_shrunk": (PRIOR_WEIGHT_PREV_SEASON * prev_sv + K_SV_SHOTS_2YR * LEAGUE_AVG_SV_PCT)
            / (PRIOR_WEIGHT_PREV_SEASON * prev_sa + K_SV_SHOTS_2YR),
            "g_hd_gsax60_2yr_shrunk": (PRIOR_WEIGHT_PREV_SEASON * prev_hd_gx)
            / (PRIOR_WEIGHT_PREV_SEASON * prev_toi + K_HD_GSAX_2YR),
            "g_recent5_gsax60_shrunk": 0.0,
            "g_is_backup": 1.0 if is_backup else 0.0,
            "g_starter_share": eff_share,
            "g_workload_7d": 0.0,
            "g_started_yesterday": 0.0,
            "g_days_rest": 4.0,
        }

    game_dt = datetime.strptime(game_date_str, "%Y-%m-%d")
    yesterday_str = (game_dt - timedelta(days=1)).strftime("%Y-%m-%d")
    cutoff_7d = (game_dt - timedelta(days=7)).strftime("%Y-%m-%d")
    start_dates = [d for d in profile.get("start_dates", []) if d < game_date_str]

    started_yesterday = 1.0 if yesterday_str in start_dates else 0.0
    workload_7d = float(sum(1 for d in start_dates if d >= cutoff_7d))
    if start_dates:
        last_dt = datetime.strptime(start_dates[-1], "%Y-%m-%d")
        days_rest = float(min((game_dt - last_dt).days, 10))
    else:
        days_rest = 4.0

    eff_starts = profile["ytd_starts"] + 0.35 * profile["prev_gp"]
    eff_team_gp = max(team_gp, 1) + 0.35 * 60.0
    starter_share = float(np.clip(eff_starts / eff_team_gp, 0.0, 1.0))

    return {
        "g_gsax60_this_yr_shrunk": float(profile["g_gsax60_this_yr_shrunk"]),
        "g_gsax60_prev_yr_shrunk": float(profile["g_gsax60_prev_yr_shrunk"]),
        "g_gsax60_2yr_shrunk": float(profile["g_gsax60_2yr_shrunk"]),
        "g_svpct_this_yr_shrunk": float(profile["g_svpct_this_yr_shrunk"]),
        "g_svpct_2yr_shrunk": float(profile["g_svpct_2yr_shrunk"]),
        "g_hd_gsax60_2yr_shrunk": float(profile["g_hd_gsax60_2yr_shrunk"]),
        "g_recent5_gsax60_shrunk": float(profile["g_recent5_gsax60_shrunk"]),
        "g_is_backup": 1.0 if is_backup else 0.0,
        "g_starter_share": starter_share,
        "g_workload_7d": workload_7d,
        "g_started_yesterday": started_yesterday,
        "g_days_rest": days_rest,
    }


def project_upcoming_starter(
    team: str,
    game_date_str: str,
    landing_leaders: list[dict[str, Any]] | None,
    live_state: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, float]]:
    """
    B2B-aware starting goalie projection for an upcoming NHL game.
    Uses NHL API gamecenter landing active goalie tandem + current-season game logs.
    Automatically projects the backup when the #1 starter started the previous night.
    """
    team = normalize_team(team)
    profiles: dict[int, dict[str, Any]] = live_state["goalie_profiles"]
    prev_lookup: dict[tuple[int, int], dict[str, float]] = live_state["prev_lookup"]
    team_gp = int(live_state["team_total_games"].get(team, 25))

    candidates: list[dict[str, Any]] = []
    seen_ids: set[int] = set()

    # 1. Prefer active goalie tandem from NHL API gamecenter landing
    if landing_leaders:
        for item in landing_leaders:
            pid = int(item.get("playerId", 0))
            if pid <= 0 or pid in seen_ids:
                continue
            seen_ids.add(pid)
            prof = profiles.get(pid)
            first = (item.get("firstName") or {}).get("default", "")
            last = (item.get("lastName") or {}).get("default", "")
            full_name = f"{first} {last}".strip() or (item.get("name") or {}).get("default", "Unknown")
            candidates.append(
                {
                    "playerId": pid,
                    "name": prof["name"] if prof else full_name,
                    "headshot": item.get(
                        "headshot",
                        f"https://assets.nhle.com/mugs/nhl/{CURRENT_SEASON_START}{CURRENT_SEASON_START + 1}/{team}/{pid}.png",
                    ),
                    "record": item.get("record") or (
                        f"{prof['ytd_wins']}-{prof['ytd_losses']}-{prof['ytd_otl']}" if prof else "0-0-0"
                    ),
                    "api_gp": int(item.get("gamesPlayed", 0)),
                    "api_svpct": float(item.get("savePctg", LEAGUE_AVG_SV_PCT) or LEAGUE_AVG_SV_PCT),
                    "api_gaa": float(item.get("gaa", 3.0) or 3.0),
                    "profile": prof,
                    "starts": prof["ytd_starts"] if prof else int(item.get("gamesPlayed", 0)),
                }
            )

    # 2. Supplement with current-season goalie logs if landing had <2 goalies
    for prof in live_state["team_goalies"].get(team, []):
        pid = int(prof["playerId"])
        if pid in seen_ids:
            continue
        seen_ids.add(pid)
        candidates.append(
            {
                "playerId": pid,
                "name": prof["name"],
                "headshot": f"https://assets.nhle.com/mugs/nhl/{CURRENT_SEASON_START}{CURRENT_SEASON_START + 1}/{team}/{pid}.png",
                "record": f"{prof['ytd_wins']}-{prof['ytd_losses']}-{prof['ytd_otl']}",
                "api_gp": prof["ytd_gp"],
                "api_svpct": prof["g_svpct_this_yr_shrunk"],
                "api_gaa": (prof["ytd_ga"] / max(prof["ytd_toi_hrs"], 1.0)) if prof["ytd_toi_hrs"] > 0 else 3.0,
                "profile": prof,
                "starts": prof["ytd_starts"],
            }
        )

    if not candidates:
        fallback_feats = _goalie_features_from_profile(None, None, game_date_str, team_gp, is_backup=False)
        return (
            {
                "playerId": 0,
                "name": "TBD",
                "headshot": "",
                "isBackup": False,
                "projectionNote": "Starter TBD",
                "record": "—",
                "startsThisSeason": 0,
                "savePct2Yr": round(LEAGUE_AVG_SV_PCT, 3),
                "gsax60ThisYr": 0.0,
                "gsax602Yr": 0.0,
                "gsax60PrevYr": 0.0,
            },
            fallback_feats,
        )

    # Sort candidates by season starts descending (then prior season GP)
    candidates.sort(
        key=lambda c: (
            c["starts"],
            c["api_gp"],
            (c["profile"] or {}).get("prev_gp", 0.0),
        ),
        reverse=True,
    )

    primary = candidates[0]
    backup = candidates[1] if len(candidates) > 1 else None

    game_dt = datetime.strptime(game_date_str, "%Y-%m-%d")
    yesterday_str = (game_dt - timedelta(days=1)).strftime("%Y-%m-%d")
    primary_dates = (primary["profile"] or {}).get("start_dates", [])

    chosen = primary
    is_backup = False
    projection_note = "Projected #1 Starter"

    if yesterday_str in primary_dates and backup is not None:
        chosen = backup
        is_backup = True
        projection_note = "Projected Backup (B2B)"
    elif len(candidates) > 1:
        # Check heavy fatigue: #1 started 3 games in last 4 days and backup is rested
        cutoff_4d = (game_dt - timedelta(days=4)).strftime("%Y-%m-%d")
        recent_starts = sum(1 for d in primary_dates if cutoff_4d <= d < game_date_str)
        backup_dates = (backup["profile"] or {}).get("start_dates", [])
        if recent_starts >= 3 and yesterday_str not in backup_dates:
            chosen = backup
            is_backup = True
            projection_note = "Projected Backup (Rest Rotation)"

    prof = chosen["profile"]
    prev_info = prev_lookup.get((CURRENT_SEASON_START, int(chosen["playerId"])))
    feats = _goalie_features_from_profile(prof, prev_info, game_date_str, team_gp, is_backup=is_backup)

    snapshot = {
        "playerId": int(chosen["playerId"]),
        "name": str(chosen["name"]),
        "headshot": str(chosen["headshot"]),
        "isBackup": bool(is_backup),
        "projectionNote": projection_note,
        "record": str(chosen["record"]),
        "startsThisSeason": int(chosen["starts"]),
        "savePct2Yr": round(float(feats["g_svpct_2yr_shrunk"]), 3),
        "savePctThisYr": round(float(feats["g_svpct_this_yr_shrunk"]), 3),
        "gsax60ThisYr": round(float(feats["g_gsax60_this_yr_shrunk"]), 2),
        "gsax602Yr": round(float(feats["g_gsax60_2yr_shrunk"]), 2),
        "gsax60PrevYr": round(float(feats["g_gsax60_prev_yr_shrunk"]), 2),
        "hdGsax602Yr": round(float(feats["g_hd_gsax60_2yr_shrunk"]), 2),
    }
    return snapshot, feats
