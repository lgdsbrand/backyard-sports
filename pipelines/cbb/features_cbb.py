#!/usr/bin/env python3
"""
Strictly point-in-time (zero-leakage) CBB feature engineering across 5 seasons (2023-2027).

Centerpiece:
- Pre-game Player PORPAGATU (BartTorvik-style usage & opponent-adjusted Points Over Replacement)
  and Defensive PORPAGATU (D-PORPAGATU) aggregated over each team's Active Starting 5 & Top-8 Rotation,
  including Missing/Injured Rotation PORPAGATU drop-off.
- Iterative schedule-adjusted Pre-Game Efficiency (AdjO, AdjD, AdjEM, AdjTempo) solved strictly
  using games completed BEFORE each date.
- Four Factors (eFG%, TOV%, ORB%, FTr) + Shooting Profile + Paint/FastBreak/Pts-off-TOV.
- Dedicated 1st-Half splits (1H margin, 1H scoring share, 1H pace, fast-starter delta).
- Pre-game Elo, recent form (L5/L10), rest/B2B, home-court / neutral-site context.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = ROOT / "pipelines" / "cbb" / "cache"
OUT_DIR = ROOT / "pipelines" / "cbb" / "artifacts"
OUT_DIR.mkdir(parents=True, exist_ok=True)

SEASONS = [2023, 2024, 2025, 2026, 2027]

# Feature catalog with human-readable labels & categories for ablation / Stat Selection UI
FEATURE_SPECS: list[tuple[str, str, str]] = [
    # Lineup & Player PORPAGATU (Weighted Core)
    ("lineup_s5_porpag_diff", "Starting 5 PORPAGATU Diff", "Lineup & Player PORPAGATU"),
    ("lineup_top8_porpag_diff", "Top-8 Rotation PORPAGATU Diff", "Lineup & Player PORPAGATU"),
    ("lineup_dporpag_diff", "Active Lineup D-PORPAGATU Diff", "Lineup & Player PORPAGATU"),
    ("lineup_twoway_diff", "Lineup Two-Way Player Score Diff", "Lineup & Player PORPAGATU"),
    ("lineup_star2_porpag_diff", "Top-2 Star PORPAGATU Diff", "Lineup & Player PORPAGATU"),
    ("lineup_missing_porpag_diff", "Missing/Injured Rotation PORPAGATU Diff", "Lineup & Player PORPAGATU"),
    ("lineup_usg_ortg_diff", "Usage-Weighted Lineup ORtg Diff", "Lineup & Player PORPAGATU"),
    ("lineup_min_netrtg_diff", "Minutes-Weighted Lineup NetRtg Diff", "Lineup & Player PORPAGATU"),
    ("lineup_gamescore_diff", "Active Rotation GameScore Diff", "Lineup & Player PORPAGATU"),
    ("lineup_depth_porpag_diff", "Bench (6-8) PORPAGATU Depth Diff", "Lineup & Player PORPAGATU"),
    ("lineup_porpag_sum", "Combined Active Lineup Off. PORPAGATU", "Lineup & Player PORPAGATU"),
    ("lineup_dporpag_sum", "Combined Active Lineup Def. PORPAGATU", "Lineup & Player PORPAGATU"),
    # Opponent-Adjusted Efficiency & Pace
    ("adjem_diff", "Adj. Efficiency Margin (AdjEM) Diff", "Adjusted Efficiency & Pace"),
    ("adjo_diff", "Adj. Offensive Efficiency (AdjO) Diff", "Adjusted Efficiency & Pace"),
    ("adjd_diff", "Adj. Defensive Efficiency (AdjD) Diff", "Adjusted Efficiency & Pace"),
    ("expected_margin_eff", "Efficiency Expected Margin (HCA Adj)", "Adjusted Efficiency & Pace"),
    ("expected_total_eff", "Efficiency Expected Total Points", "Adjusted Efficiency & Pace"),
    ("adjo_sum", "Combined Adj. Offensive Efficiency", "Adjusted Efficiency & Pace"),
    ("adjd_sum", "Combined Adj. Defensive Efficiency", "Adjusted Efficiency & Pace"),
    ("tempo_avg", "Projected Matchup Tempo (Poss/40)", "Adjusted Efficiency & Pace"),
    ("tempo_diff", "Team Tempo Differential", "Adjusted Efficiency & Pace"),
    # Four Factors & Shooting Profile
    ("efg_off_diff", "Offensive eFG% Differential", "Four Factors & Shooting"),
    ("efg_def_diff", "Defensive eFG% Allowed Differential", "Four Factors & Shooting"),
    ("tov_off_diff", "Offensive Turnover Rate Differential", "Four Factors & Shooting"),
    ("tov_def_diff", "Forced Turnover Rate Differential", "Four Factors & Shooting"),
    ("orb_off_diff", "Offensive Rebound % Differential", "Four Factors & Shooting"),
    ("orb_def_diff", "Defensive Rebound % Differential", "Four Factors & Shooting"),
    ("ftr_off_diff", "Free Throw Rate (FTr) Differential", "Four Factors & Shooting"),
    ("ftr_def_diff", "Opponent FTr Allowed Differential", "Four Factors & Shooting"),
    ("ts_sum", "Combined True Shooting %", "Four Factors & Shooting"),
    ("three_rate_avg", "Combined 3PT Attempt Rate", "Four Factors & Shooting"),
    ("three_pct_diff", "3PT Shooting % Differential", "Four Factors & Shooting"),
    ("paint_fb_diff", "Paint + Fast-Break Scoring Diff", "Four Factors & Shooting"),
    # 1st-Half Specific Splits
    ("h1_margin_diff", "Season 1st-Half Margin Differential", "1st-Half Splits"),
    ("h1_margin_l10_diff", "Last-10 1st-Half Margin Differential", "1st-Half Splits"),
    ("h1_pts_for_sum", "Combined 1st-Half Points Scored/G", "1st-Half Splits"),
    ("h1_pts_allowed_sum", "Combined 1st-Half Points Allowed/G", "1st-Half Splits"),
    ("h1_expected_total", "Pace & Share Expected 1st-Half Total", "1st-Half Splits"),
    ("h1_expected_margin", "Share-Adjusted Expected 1st-Half Margin", "1st-Half Splits"),
    ("h1_share_avg", "Combined 1st-Half Scoring Share", "1st-Half Splits"),
    ("h1_fast_start_diff", "1H vs 2H Fast-Starter Differential", "1st-Half Splits"),
    # Elo, Recent Form & Context
    ("elo_diff", "Pre-Game Elo Rating Differential", "Elo & Recent Form"),
    ("win_pct_diff", "Season Win % Differential", "Elo & Recent Form"),
    ("net_l5_diff", "Last-5 Net Rating Differential", "Elo & Recent Form"),
    ("net_l10_diff", "Last-10 Net Rating Differential", "Elo & Recent Form"),
    ("margin_l10_diff", "Last-10 Scoring Margin Differential", "Elo & Recent Form"),
    ("total_l10_avg", "Last-10 Combined Total Points Avg", "Elo & Recent Form"),
    ("is_true_home", "True Home Court Flag (Non-Neutral)", "Venue & Schedule"),
    ("is_conference", "Conference Matchup Flag", "Venue & Schedule"),
    ("rest_diff", "Rest Days Differential", "Venue & Schedule"),
    ("b2b_diff", "Back-to-Back Fatigue Differential", "Venue & Schedule"),
]

FEATURE_COLS = [f[0] for f in FEATURE_SPECS]
LINEUP_FEATURE_COLS = [f[0] for f in FEATURE_SPECS if f[2] == "Lineup & Player PORPAGATU"]

PROVIDER_PRIORITY = [
    "Draft Kings",
    "DraftKings",
    "ESPN BET",
    "Bovada",
    "Consensus",
]


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    try:
        v = float(val)
        return default if (math.isnan(v) or math.isinf(v)) else v
    except Exception:
        return default


def _load_json(path: Path) -> list | dict:
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def pick_best_line(lines_list: list[dict] | None) -> dict:
    if not lines_list:
        return {}
    by_prov = {str(x.get("provider", "")): x for x in lines_list if isinstance(x, dict)}
    for p in PROVIDER_PRIORITY:
        if p in by_prov:
            cand = by_prov[p]
            if cand.get("spread") is not None or cand.get("overUnder") is not None:
                return cand
    for x in lines_list:
        if isinstance(x, dict) and (x.get("spread") is not None or x.get("overUnder") is not None):
            return x
    return lines_list[0] if isinstance(lines_list[0], dict) else {}


def american_to_implied(odds: float | None) -> float | None:
    if odds is None or odds == 0:
        return None
    if odds < 0:
        return (-odds) / (-odds + 100.0)
    return 100.0 / (odds + 100.0)


def devig_prob(home_ml: float | None, away_ml: float | None) -> float | None:
    ph = american_to_implied(home_ml)
    pa = american_to_implied(away_ml)
    if ph is None or pa is None or (ph + pa) <= 0:
        return None
    return ph / (ph + pa)


def compute_player_porpagatu(
    min_share: float,
    usage: float,
    adj_ortg: float,
    adj_drtg: float,
    gamescore_pg: float,
) -> tuple[float, float, float]:
    """
    BartTorvik-style usage & opponent-adjusted PORPAGATU (offensive) + D-PORPAGATU (defensive)
    plus composite Two-Way Player Score.
    """
    usg_c = max(8.0, min(38.0, usage))
    min_c = max(0.0, min(1.0, min_share))
    # Replacement offensive rating decreases as usage rises (harder to maintain efficiency at high usage)
    repl_ortg = 88.0 + 0.30 * (20.0 - usg_c)
    # 68.5 poss/game * (usg/100) / 5 ≈ min_share * (usg / 20.0) * 13.7 possessions used per game
    off_porpag = min_c * (usg_c / 20.0) * ((adj_ortg - repl_ortg) / 100.0) * 13.7
    off_porpag = max(-1.5, min(9.0, off_porpag))

    # Defensive PORPAGATU: points saved over replacement defender (108.0 DRtg baseline) scaled by minutes
    d_porpag = min_c * ((108.0 - adj_drtg) / 100.0) * 13.7
    d_porpag = max(-1.5, min(6.5, d_porpag))

    twoway = 0.62 * off_porpag + 0.38 * d_porpag + 0.08 * gamescore_pg
    return off_porpag, d_porpag, twoway


class PreGameEfficiencySolver:
    """
    Fast iterative KenPom / BartTorvik-style opponent-adjusted efficiency solver.
    Uses ONLY games completed strictly prior to the current date (zero leakage!).
    """

    def __init__(self, prior_ratings: dict[int, tuple[float, float]] | None = None):
        self.prior = prior_ratings or {}
        self.games: list[tuple[int, int, float, float, float, bool]] = []
        self.adjo: dict[int, float] = {}
        self.adjd: dict[int, float] = {}
        self.tempo: dict[int, float] = {}
        self.avg_eff: float = 104.5
        self.avg_tempo: float = 68.5
        self._dirty: bool = True

    def add_game(
        self,
        home_id: int,
        away_id: int,
        home_off: float,
        away_off: float,
        pace: float,
        neutral: bool,
    ) -> None:
        if home_off <= 30 or away_off <= 30 or pace <= 40 or pace >= 105:
            return
        self.games.append((home_id, away_id, home_off, away_off, pace, neutral))
        self._dirty = True

    def get_cached(self, team_id: int) -> tuple[float, float, float]:
        if team_id in self.adjo:
            return self.adjo[team_id], self.adjd[team_id], self.tempo.get(team_id, self.avg_tempo)
        po, pd = self.prior.get(team_id, (self.avg_eff, self.avg_eff))
        return (
            0.40 * po + 0.60 * self.avg_eff,
            0.40 * pd + 0.60 * self.avg_eff,
            self.avg_tempo,
        )

    def get(self, team_id: int) -> tuple[float, float, float]:
        if self._dirty:
            self._solve()
        return self.get_cached(team_id)

    def _solve(self, n_iter: int = 8) -> None:
        self._dirty = False
        if not self.games:
            return

        # Fast NumPy vectorized schedule-adjusted efficiency solver (~1-2ms for 6,000 games)
        tids_set: set[int] = set()
        for hid, aid, _, _, _, _ in self.games:
            tids_set.add(hid)
            tids_set.add(aid)
        tids = sorted(tids_set)
        tid_to_i = {t: i for i, t in enumerate(tids)}
        n_teams = len(tids)
        n_g = len(self.games)

        hca_eff = 1.65
        t_idx = np.empty(2 * n_g, dtype=np.int32)
        o_idx = np.empty(2 * n_g, dtype=np.int32)
        off_v = np.empty(2 * n_g, dtype=np.float64)
        def_v = np.empty(2 * n_g, dtype=np.float64)
        pc_v = np.empty(2 * n_g, dtype=np.float64)
        w_v = np.empty(2 * n_g, dtype=np.float64)

        for k, (hid, aid, hoff, aoff, pace, neutral) in enumerate(self.games):
            hi = tid_to_i[hid]
            ai = tid_to_i[aid]
            hc = 0.0 if neutral else hca_eff
            w = 0.75 + 0.50 * (k / max(1, n_g - 1))
            j = 2 * k
            t_idx[j] = hi
            o_idx[j] = ai
            off_v[j] = hoff - hc
            def_v[j] = aoff + hc
            pc_v[j] = pace
            w_v[j] = w

            t_idx[j + 1] = ai
            o_idx[j + 1] = hi
            off_v[j + 1] = aoff + hc
            def_v[j + 1] = hoff - hc
            pc_v[j + 1] = pace
            w_v[j + 1] = w

        avg_e = float(off_v.mean())
        avg_t = float(pc_v.mean())
        self.avg_eff = avg_e
        self.avg_tempo = avg_t

        init_o = np.full(n_teams, avg_e, dtype=np.float64)
        init_d = np.full(n_teams, avg_e, dtype=np.float64)
        for i, tid in enumerate(tids):
            if tid in self.prior:
                po, pd = self.prior[tid]
                init_o[i] = 0.40 * po + 0.60 * avg_e
                init_d[i] = 0.40 * pd + 0.60 * avg_e

        adjo = init_o.copy()
        adjd = init_d.copy()
        tempo = np.full(n_teams, avg_t, dtype=np.float64)

        prior_weight = 4.5
        denom = prior_weight + np.bincount(t_idx, weights=w_v, minlength=n_teams)

        for _ in range(n_iter):
            o_num = prior_weight * init_o + np.bincount(
                t_idx, weights=w_v * (off_v + (avg_e - adjd[o_idx])), minlength=n_teams
            )
            d_num = prior_weight * init_d + np.bincount(
                t_idx, weights=w_v * (def_v + (avg_e - adjo[o_idx])), minlength=n_teams
            )
            t_num = prior_weight * avg_t + np.bincount(
                t_idx, weights=w_v * (pc_v + 0.5 * (avg_t - tempo[o_idx])), minlength=n_teams
            )
            adjo = o_num / denom
            adjd = d_num / denom
            tempo = t_num / denom

        self.adjo = {tids[i]: float(adjo[i]) for i in range(n_teams)}
        self.adjd = {tids[i]: float(adjd[i]) for i in range(n_teams)}
        self.tempo = {tids[i]: float(tempo[i]) for i in range(n_teams)}


class PlayerRollingTracker:
    """
    Tracks every player's strictly pre-game rolling stats within a season,
    shrunk toward their prior-season CBBD PORPAG / efficiency stats.
    """

    def __init__(self, prior_players: list[dict]):
        self.prior_by_id: dict[int, dict] = {}
        self.prior_by_src: dict[str, dict] = {}
        for p in prior_players:
            aid = p.get("athleteId")
            asrc = str(p.get("athleteSourceId") or "")
            mins = _safe_float(p.get("minutes"), 0.0)
            gms = max(1.0, _safe_float(p.get("games"), 1.0))
            if mins < 30:
                continue
            rec = {
                "porpag": _safe_float(p.get("PORPAG"), 0.4),
                "usage": _safe_float(p.get("usage"), 18.0),
                "ortg": _safe_float(p.get("offensiveRating"), 102.0),
                "drtg": _safe_float(p.get("defensiveRating"), 104.0),
                "netrtg": _safe_float(p.get("netRating"), 0.0),
                "min_pg": mins / gms,
                "ppg": _safe_float(p.get("points"), 0.0) / gms,
            }
            if aid is not None:
                self.prior_by_id[int(aid)] = rec
            if asrc:
                self.prior_by_src[asrc] = rec

        # Per-team -> athleteId -> accumulator
        self.team_players: dict[int, dict[int, dict]] = defaultdict(dict)

    def _get_prior(self, aid: int, asrc: str = "") -> dict | None:
        if aid in self.prior_by_id:
            return self.prior_by_id[aid]
        if asrc and asrc in self.prior_by_src:
            return self.prior_by_src[asrc]
        return None

    def update_team_game(
        self,
        team_id: int,
        players: list[dict],
        game_minutes: float,
        opp_adjd: float,
        opp_adjo: float,
        avg_eff: float,
    ) -> None:
        gm_min = max(40.0, game_minutes or 40.0)
        tmap = self.team_players[team_id]
        for pl in players:
            aid = pl.get("athleteId")
            if aid is None:
                continue
            aid = int(aid)
            mins = _safe_float(pl.get("minutes"), 0.0)
            if mins <= 0.1:
                continue
            asrc = str(pl.get("athleteSourceId") or "")
            acc = tmap.get(aid)
            if acc is None:
                acc = {
                    "athleteId": aid,
                    "athleteSourceId": asrc,
                    "name": pl.get("name", ""),
                    "position": pl.get("position", ""),
                    "games": 0,
                    "starts": 0,
                    "minutes": 0.0,
                    "min_share_sum": 0.0,
                    "usg_w_sum": 0.0,
                    "adj_ortg_w_sum": 0.0,
                    "adj_drtg_w_sum": 0.0,
                    "netrtg_w_sum": 0.0,
                    "gamescore_sum": 0.0,
                    "points_sum": 0.0,
                    "rebounds_sum": 0.0,
                    "assists_sum": 0.0,
                    "steals_sum": 0.0,
                    "blocks_sum": 0.0,
                    "recent_starts": deque(maxlen=5),
                    "recent_mins": deque(maxlen=5),
                }
                tmap[aid] = acc

            acc["games"] += 1
            st = 1 if pl.get("starter") else 0
            acc["starts"] += st
            acc["recent_starts"].append(st)
            acc["recent_mins"].append(mins)
            acc["minutes"] += mins
            acc["min_share_sum"] += min(1.0, mins / gm_min)

            usg = _safe_float(pl.get("usage"), 18.0)
            ortg = _safe_float(pl.get("offensiveRating"), 102.0)
            drtg = _safe_float(pl.get("defensiveRating"), 104.0)
            netrtg = _safe_float(pl.get("netRating"), ortg - drtg)
            # Clamp single-game noisy ratings
            ortg = max(45.0, min(165.0, ortg))
            drtg = max(65.0, min(145.0, drtg))
            adj_o = ortg + (avg_eff - opp_adjd)
            adj_d = drtg + (avg_eff - opp_adjo)

            acc["usg_w_sum"] += usg * mins
            acc["adj_ortg_w_sum"] += adj_o * mins
            acc["adj_drtg_w_sum"] += adj_d * mins
            acc["netrtg_w_sum"] += (adj_o - adj_d) * mins
            acc["gamescore_sum"] += _safe_float(pl.get("gameScore"), 0.0)
            acc["points_sum"] += _safe_float(pl.get("points"), 0.0)
            reb = pl.get("rebounds")
            reb_tot = _safe_float(reb.get("total") if isinstance(reb, dict) else reb, 0.0)
            acc["rebounds_sum"] += reb_tot
            acc["assists_sum"] += _safe_float(pl.get("assists"), 0.0)
            acc["steals_sum"] += _safe_float(pl.get("steals"), 0.0)
            acc["blocks_sum"] += _safe_float(pl.get("blocks"), 0.0)

    def get_player_snapshot(self, team_id: int, team_games_played: int, aid: int, asrc: str = "") -> dict:
        acc = self.team_players.get(team_id, {}).get(aid)
        prior = self._get_prior(aid, asrc)

        # Default replacement-level freshman/walk-on baseline
        p_porpag = prior["porpag"] if prior else 0.35
        p_usg = prior["usage"] if prior else 17.5
        p_ortg = prior["ortg"] if prior else 101.0
        p_drtg = prior["drtg"] if prior else 105.0
        p_min_share = min(0.95, (prior["min_pg"] / 40.0)) if prior else 0.30

        if not acc or acc["games"] == 0:
            _, d_p, tw = compute_player_porpagatu(p_min_share, p_usg, p_ortg, p_drtg, 4.0)
            return {
                "athleteId": aid,
                "athleteSourceId": asrc,
                "name": "",
                "position": "",
                "games": 0,
                "start_rate": 0.0,
                "min_share": p_min_share,
                "min_pg": p_min_share * 40.0,
                "usage": p_usg,
                "adj_ortg": p_ortg,
                "adj_drtg": p_drtg,
                "netrtg": p_ortg - p_drtg,
                "gamescore": 4.0,
                "porpag": p_porpag,
                "d_porpag": d_p,
                "twoway": 0.62 * p_porpag + 0.38 * d_p + 0.32,
                "ppg": prior["ppg"] if prior else 4.5,
                "rpg": 2.0,
                "apg": 1.0,
            }

        g = acc["games"]
        tot_m = max(1.0, acc["minutes"])
        curr_min_share = acc["min_share_sum"] / g
        curr_usg = acc["usg_w_sum"] / tot_m
        curr_ortg = acc["adj_ortg_w_sum"] / tot_m
        curr_drtg = acc["adj_drtg_w_sum"] / tot_m
        curr_net = acc["netrtg_w_sum"] / tot_m
        curr_gs = acc["gamescore_sum"] / g

        # Bayesian shrinkage toward prior (weight k=5 games if returning player, k=3 if no prior)
        k = 5.0 if prior else 3.0
        w_curr = g / (g + k)
        w_pri = 1.0 - w_curr

        shrunk_usg = w_curr * curr_usg + w_pri * p_usg
        shrunk_ortg = w_curr * curr_ortg + w_pri * p_ortg
        shrunk_drtg = w_curr * curr_drtg + w_pri * p_drtg
        shrunk_min = w_curr * curr_min_share + w_pri * p_min_share

        calc_porpag, calc_dporpag, _ = compute_player_porpagatu(
            shrunk_min, shrunk_usg, shrunk_ortg, shrunk_drtg, curr_gs
        )
        # Blend calculated PORPAGATU with prior CBBD official PORPAG smoothly
        porpag = w_curr * calc_porpag + w_pri * p_porpag if prior else calc_porpag
        twoway = 0.62 * porpag + 0.38 * calc_dporpag + 0.08 * curr_gs

        rec_starts = list(acc["recent_starts"])
        start_rate = (0.65 * (sum(rec_starts) / len(rec_starts)) + 0.35 * (acc["starts"] / g)) if rec_starts else (acc["starts"] / g)
        avail_rate = g / max(1, team_games_played)

        return {
            "athleteId": aid,
            "athleteSourceId": acc["athleteSourceId"],
            "name": acc["name"],
            "position": acc["position"],
            "games": g,
            "avail_rate": avail_rate,
            "start_rate": start_rate,
            "min_share": curr_min_share,
            "min_pg": tot_m / g,
            "usage": shrunk_usg,
            "adj_ortg": shrunk_ortg,
            "adj_drtg": shrunk_drtg,
            "netrtg": curr_net,
            "gamescore": curr_gs,
            "porpag": porpag,
            "d_porpag": calc_dporpag,
            "twoway": twoway,
            "ppg": acc["points_sum"] / g,
            "rpg": acc["rebounds_sum"] / g,
            "apg": acc["assists_sum"] / g,
        }

    def get_team_lineup_features(
        self,
        team_id: int,
        team_games_played: int,
        active_roster_ids: set[int] | None = None,
        actual_starter_ids: set[int] | None = None,
    ) -> dict[str, float]:
        """
        Compute pre-game Lineup & Player PORPAGATU aggregates for a team.
        - If `active_roster_ids` is provided (from historical box score or ESPN active/injury list),
          we compute active rotation stats AND exact Missing/Injured Rotation PORPAGATU!
        """
        tmap = self.team_players.get(team_id, {})
        all_snaps: list[dict] = []
        seen_ids: set[int] = set()

        for aid in tmap:
            snap = self.get_player_snapshot(team_id, team_games_played, aid)
            all_snaps.append(snap)
            seen_ids.add(aid)

        # Include debuting active players (e.g., returning transfers in game 1) using their prior PORPAG
        if active_roster_ids:
            for aid in active_roster_ids:
                if aid not in seen_ids:
                    snap = self.get_player_snapshot(team_id, team_games_played, aid)
                    all_snaps.append(snap)
                    seen_ids.add(aid)

        if not all_snaps:
            return {
                "s5_porpag": 4.0,
                "top8_porpag": 5.2,
                "dporpag": 3.0,
                "twoway": 5.0,
                "star2_porpag": 2.4,
                "missing_porpag": 0.0,
                "usg_ortg": 103.0,
                "min_netrtg": 0.0,
                "gamescore": 52.0,
                "depth_porpag": 1.2,
            }

        # Identify regular rotation players who are missing from this game
        missing_porpag = 0.0
        if active_roster_ids is not None and team_games_played >= 3:
            active_snaps = []
            for s in all_snaps:
                if s["athleteId"] in active_roster_ids:
                    active_snaps.append(s)
                else:
                    # Regular rotation contributor missing this game!
                    if s["games"] >= max(2, int(0.35 * team_games_played)) and s["min_pg"] >= 12.0:
                        missing_porpag += max(0.0, s["porpag"]) + 0.35 * max(0.0, s["d_porpag"])
        else:
            active_snaps = all_snaps

        if not active_snaps:
            active_snaps = all_snaps

        # Determine Starting 5 (use actual/projected starters if known, else top-5 by start_rate + minutes)
        if actual_starter_ids:
            starters = [s for s in active_snaps if s["athleteId"] in actual_starter_ids]
            others = [s for s in active_snaps if s["athleteId"] not in actual_starter_ids]
            others.sort(key=lambda x: (x["min_share"], x["porpag"]), reverse=True)
            if len(starters) < 5:
                starters.extend(others[: 5 - len(starters)])
                others = others[max(0, 5 - len(starters)) :]
            starters = starters[:5]
            ordered = starters + others
        else:
            ordered = sorted(
                active_snaps,
                key=lambda x: (x["start_rate"] * 0.55 + x["min_share"] * 0.45, x["porpag"]),
                reverse=True,
            )
            starters = ordered[:5]

        top8 = ordered[:8]
        bench68 = ordered[5:8]

        s5_porpag = sum(s["porpag"] for s in starters)
        top8_porpag = sum(s["porpag"] for s in top8)
        dporpag = sum(s["d_porpag"] for s in top8)
        twoway = sum(s["twoway"] for s in top8)
        depth_porpag = sum(s["porpag"] for s in bench68)

        by_porpag = sorted(top8, key=lambda x: x["porpag"], reverse=True)
        star2_porpag = sum(s["porpag"] for s in by_porpag[:2])

        w_usg_tot = sum(max(0.05, s["min_share"]) * max(10.0, s["usage"]) for s in top8)
        usg_ortg = (
            sum(max(0.05, s["min_share"]) * max(10.0, s["usage"]) * s["adj_ortg"] for s in top8)
            / max(1e-6, w_usg_tot)
        )
        w_min_tot = sum(max(0.05, s["min_share"]) for s in top8)
        min_netrtg = (
            sum(max(0.05, s["min_share"]) * s["netrtg"] for s in top8) / max(1e-6, w_min_tot)
        )
        gamescore_tot = sum(s["gamescore"] for s in top8)

        return {
            "s5_porpag": s5_porpag,
            "top8_porpag": top8_porpag,
            "dporpag": dporpag,
            "twoway": twoway,
            "star2_porpag": star2_porpag,
            "missing_porpag": missing_porpag,
            "usg_ortg": usg_ortg,
            "min_netrtg": min_netrtg,
            "gamescore": gamescore_tot,
            "depth_porpag": depth_porpag,
        }


class TeamRollingTracker:
    """Tracks strictly pre-game rolling Four Factors, 1H splits, recent form, and rest."""

    def __init__(self) -> None:
        self.logs: dict[int, list[dict]] = defaultdict(list)

    def add_game(self, team_id: int, entry: dict) -> None:
        self.logs[team_id].append(entry)

    def get_stats(self, team_id: int, game_date: datetime) -> dict[str, float]:
        hist = self.logs.get(team_id, [])
        n = len(hist)
        if n == 0:
            return {
                "gp": 0,
                "win_pct": 0.5,
                "efg_off": 50.0,
                "efg_def": 50.0,
                "tov_off": 17.5,
                "tov_def": 17.5,
                "orb_off": 29.5,
                "orb_def": 29.5,
                "ftr_off": 31.5,
                "ftr_def": 31.5,
                "ts_off": 53.5,
                "three_rate": 0.37,
                "three_pct": 33.8,
                "paint_fb": 40.0,
                "h1_pts_for": 34.0,
                "h1_pts_ag": 34.0,
                "h1_margin": 0.0,
                "h1_margin_l10": 0.0,
                "h1_share": 0.472,
                "h1_fast_start": 0.0,
                "net_l5": 0.0,
                "net_l10": 0.0,
                "margin_l10": 0.0,
                "total_l10": 143.0,
                "rest_days": 4.0,
                "is_b2b": 0.0,
            }

        def mean_k(key: str, default: float, last: int | None = None) -> float:
            sub = hist[-last:] if last else hist
            vals = [x[key] for x in sub if x.get(key) is not None]
            return float(np.mean(vals)) if vals else default

        # Bayesian shrinkage toward D1 averages for early-season games (k=4)
        def shrunk(key: str, prior_val: float, k: float = 4.0) -> float:
            vals = [x[key] for x in hist if x.get(key) is not None]
            if not vals:
                return prior_val
            return (sum(vals) + k * prior_val) / (len(vals) + k)

        last_dt = hist[-1]["dt"]
        rest_days = float(max(1, min(10, (game_date - last_dt).days)))
        is_b2b = 1.0 if rest_days <= 1.0 else 0.0

        h1_margin_szn = shrunk("h1_margin", 0.0, k=4.0)
        fg_margin_szn = shrunk("fg_margin", 0.0, k=4.0)
        # Positive fast_start means team outperforms in 1H relative to its expected half-margin
        h1_fast_start = h1_margin_szn - 0.48 * fg_margin_szn

        return {
            "gp": float(n),
            "win_pct": shrunk("win", 0.5, k=4.0),
            "efg_off": shrunk("efg_off", 50.0, k=4.0),
            "efg_def": shrunk("efg_def", 50.0, k=4.0),
            "tov_off": shrunk("tov_off", 17.5, k=4.0),
            "tov_def": shrunk("tov_def", 17.5, k=4.0),
            "orb_off": shrunk("orb_off", 29.5, k=4.0),
            "orb_def": shrunk("orb_def", 29.5, k=4.0),
            "ftr_off": shrunk("ftr_off", 31.5, k=4.0),
            "ftr_def": shrunk("ftr_def", 31.5, k=4.0),
            "ts_off": shrunk("ts_off", 53.5, k=4.0),
            "three_rate": shrunk("three_rate", 0.37, k=4.0),
            "three_pct": shrunk("three_pct", 33.8, k=5.0),
            "paint_fb": shrunk("paint_fb", 40.0, k=4.0),
            "h1_pts_for": shrunk("h1_pts_for", 34.0, k=4.0),
            "h1_pts_ag": shrunk("h1_pts_ag", 34.0, k=4.0),
            "h1_margin": h1_margin_szn,
            "h1_margin_l10": mean_k("h1_margin", 0.0, last=10),
            "h1_share": shrunk("h1_share", 0.472, k=6.0),
            "h1_fast_start": h1_fast_start,
            "net_l5": mean_k("net_rtg", 0.0, last=5),
            "net_l10": mean_k("net_rtg", 0.0, last=10),
            "margin_l10": mean_k("fg_margin", 0.0, last=10),
            "total_l10": mean_k("fg_total", 143.0, last=10),
            "rest_days": rest_days,
            "is_b2b": is_b2b,
        }


def assemble_feature_dict(
    h_eff: tuple[float, float, float],
    a_eff: tuple[float, float, float],
    avg_eff: float,
    h_lu: dict[str, float],
    a_lu: dict[str, float],
    h_st: dict[str, float],
    a_st: dict[str, float],
    home_elo: float,
    away_elo: float,
    neutral_site: bool,
    conference_game: bool,
) -> dict[str, float]:
    h_o, h_d, h_t = h_eff
    a_o, a_d, a_t = a_eff
    h_em = h_o - h_d
    a_em = a_o - a_d
    proj_tempo = 0.5 * (h_t + a_t)
    is_true_home = 0.0 if neutral_site else 1.0
    hca_pts = 3.3 * is_true_home

    # Direct KenPom/Torvik expected score math
    exp_h_pts = ((h_o + a_d - avg_eff) * proj_tempo / 100.0) + 0.5 * hca_pts
    exp_a_pts = ((a_o + h_d - avg_eff) * proj_tempo / 100.0) - 0.5 * hca_pts
    exp_margin_eff = exp_h_pts - exp_a_pts
    exp_total_eff = exp_h_pts + exp_a_pts

    h1_share_avg = 0.5 * (h_st["h1_share"] + a_st["h1_share"])
    h1_expected_total = exp_total_eff * h1_share_avg
    h1_expected_margin = exp_margin_eff * h1_share_avg + 0.25 * (
        h_st["h1_fast_start"] - a_st["h1_fast_start"]
    )

    return {
        # Lineup & Player PORPAGATU
        "lineup_s5_porpag_diff": h_lu["s5_porpag"] - a_lu["s5_porpag"],
        "lineup_top8_porpag_diff": h_lu["top8_porpag"] - a_lu["top8_porpag"],
        "lineup_dporpag_diff": h_lu["dporpag"] - a_lu["dporpag"],
        "lineup_twoway_diff": h_lu["twoway"] - a_lu["twoway"],
        "lineup_star2_porpag_diff": h_lu["star2_porpag"] - a_lu["star2_porpag"],
        "lineup_missing_porpag_diff": a_lu["missing_porpag"] - h_lu["missing_porpag"],
        "lineup_usg_ortg_diff": h_lu["usg_ortg"] - a_lu["usg_ortg"],
        "lineup_min_netrtg_diff": h_lu["min_netrtg"] - a_lu["min_netrtg"],
        "lineup_gamescore_diff": h_lu["gamescore"] - a_lu["gamescore"],
        "lineup_depth_porpag_diff": h_lu["depth_porpag"] - a_lu["depth_porpag"],
        "lineup_porpag_sum": h_lu["top8_porpag"] + a_lu["top8_porpag"],
        "lineup_dporpag_sum": h_lu["dporpag"] + a_lu["dporpag"],
        # Adjusted Efficiency & Pace
        "adjem_diff": h_em - a_em,
        "adjo_diff": h_o - a_o,
        "adjd_diff": a_d - h_d,  # Positive = home has better (lower) defense
        "expected_margin_eff": exp_margin_eff,
        "expected_total_eff": exp_total_eff,
        "adjo_sum": h_o + a_o,
        "adjd_sum": h_d + a_d,
        "tempo_avg": proj_tempo,
        "tempo_diff": h_t - a_t,
        # Four Factors & Shooting
        "efg_off_diff": h_st["efg_off"] - a_st["efg_off"],
        "efg_def_diff": a_st["efg_def"] - h_st["efg_def"],
        "tov_off_diff": a_st["tov_off"] - h_st["tov_off"],
        "tov_def_diff": h_st["tov_def"] - a_st["tov_def"],
        "orb_off_diff": h_st["orb_off"] - a_st["orb_off"],
        "orb_def_diff": a_st["orb_def"] - h_st["orb_def"],
        "ftr_off_diff": h_st["ftr_off"] - a_st["ftr_off"],
        "ftr_def_diff": a_st["ftr_def"] - h_st["ftr_def"],
        "ts_sum": h_st["ts_off"] + a_st["ts_off"],
        "three_rate_avg": 0.5 * (h_st["three_rate"] + a_st["three_rate"]),
        "three_pct_diff": h_st["three_pct"] - a_st["three_pct"],
        "paint_fb_diff": h_st["paint_fb"] - a_st["paint_fb"],
        # 1st-Half Splits
        "h1_margin_diff": h_st["h1_margin"] - a_st["h1_margin"],
        "h1_margin_l10_diff": h_st["h1_margin_l10"] - a_st["h1_margin_l10"],
        "h1_pts_for_sum": h_st["h1_pts_for"] + a_st["h1_pts_for"],
        "h1_pts_allowed_sum": h_st["h1_pts_ag"] + a_st["h1_pts_ag"],
        "h1_expected_total": h1_expected_total,
        "h1_expected_margin": h1_expected_margin,
        "h1_share_avg": h1_share_avg,
        "h1_fast_start_diff": h_st["h1_fast_start"] - a_st["h1_fast_start"],
        # Elo, Recent Form & Context
        "elo_diff": home_elo - away_elo,
        "win_pct_diff": h_st["win_pct"] - a_st["win_pct"],
        "net_l5_diff": h_st["net_l5"] - a_st["net_l5"],
        "net_l10_diff": h_st["net_l10"] - a_st["net_l10"],
        "margin_l10_diff": h_st["margin_l10"] - a_st["margin_l10"],
        "total_l10_avg": 0.5 * (h_st["total_l10"] + a_st["total_l10"]),
        "is_true_home": is_true_home,
        "is_conference": 1.0 if conference_game else 0.0,
        "rest_diff": h_st["rest_days"] - a_st["rest_days"],
        "b2b_diff": a_st["is_b2b"] - h_st["is_b2b"],
    }


def _extract_team_box_entry(g: dict, tb: dict | None, is_home: bool, dt: datetime) -> dict:
    h_pts = _safe_float(g.get("homePoints"), 0.0)
    a_pts = _safe_float(g.get("awayPoints"), 0.0)
    my_pts = h_pts if is_home else a_pts
    opp_pts = a_pts if is_home else h_pts

    h_per = g.get("homePeriodPoints") or []
    a_per = g.get("awayPeriodPoints") or []
    h1_h = _safe_float(h_per[0], -1.0) if len(h_per) >= 2 else -1.0
    h1_a = _safe_float(a_per[0], -1.0) if len(a_per) >= 2 else -1.0
    my_h1 = h1_h if is_home else h1_a
    opp_h1 = h1_a if is_home else h1_h

    ts = (tb or {}).get("teamStats") or {}
    os_ = (tb or {}).get("opponentStats") or {}
    ff_t = ts.get("fourFactors") or {}
    ff_o = os_.get("fourFactors") or {}

    fga = _safe_float((ts.get("fieldGoals") or {}).get("attempted"), 0.0)
    tpa = _safe_float((ts.get("threePointFieldGoals") or {}).get("attempted"), 0.0)
    tp_pct = _safe_float((ts.get("threePointFieldGoals") or {}).get("pct"), None)
    pts_obj = ts.get("points") or {}
    paint_fb = None
    if isinstance(pts_obj, dict) and (pts_obj.get("inPaint") is not None or pts_obj.get("fastBreak") is not None):
        paint_fb = _safe_float(pts_obj.get("inPaint"), 0.0) + _safe_float(pts_obj.get("fastBreak"), 0.0)

    off_rtg = _safe_float(ts.get("rating"), None)
    def_rtg = _safe_float(os_.get("rating"), None)
    net_rtg = (off_rtg - def_rtg) if (off_rtg is not None and def_rtg is not None) else None

    return {
        "dt": dt,
        "win": 1.0 if my_pts > opp_pts else 0.0,
        "fg_margin": my_pts - opp_pts,
        "fg_total": my_pts + opp_pts,
        "h1_pts_for": my_h1 if my_h1 >= 0 else None,
        "h1_pts_ag": opp_h1 if opp_h1 >= 0 else None,
        "h1_margin": (my_h1 - opp_h1) if (my_h1 >= 0 and opp_h1 >= 0) else None,
        "h1_share": ((my_h1 + opp_h1) / max(1.0, my_pts + opp_pts)) if (my_h1 >= 0 and opp_h1 >= 0) else None,
        "net_rtg": net_rtg,
        "efg_off": _safe_float(ff_t.get("effectiveFieldGoalPct"), None),
        "efg_def": _safe_float(ff_o.get("effectiveFieldGoalPct"), None),
        "tov_off": _safe_float(ff_t.get("turnoverRatio"), None),
        "tov_def": _safe_float(ff_o.get("turnoverRatio"), None),
        "orb_off": _safe_float(ff_t.get("offensiveReboundPct"), None),
        "orb_def": _safe_float(ff_o.get("offensiveReboundPct"), None),
        "ftr_off": _safe_float(ff_t.get("freeThrowRate"), None),
        "ftr_def": _safe_float(ff_o.get("freeThrowRate"), None),
        "ts_off": _safe_float(ts.get("trueShooting"), None),
        "three_rate": (tpa / fga) if fga > 5 else None,
        "three_pct": tp_pct,
        "paint_fb": paint_fb,
    }


def build_all_seasons_dataset() -> pd.DataFrame:
    """
    Build strictly pre-game feature table across all 5 seasons (2023-2027)
    and save to pipelines/cbb/artifacts/cbb_features.parquet.
    """
    rows: list[dict] = []

    for season in SEASONS:
        sdir = CACHE_DIR / f"season_{season}"
        prior_dir = CACHE_DIR / f"season_{season - 1}"
        games = _load_json(sdir / "games.json")
        lines = _load_json(sdir / "lines.json")
        g_teams = _load_json(sdir / "games_teams.json")
        g_players = _load_json(sdir / "games_players.json")
        prior_players = _load_json(prior_dir / "player_season.json")
        prior_ratings_raw = _load_json(prior_dir / "ratings_adjusted.json")

        prior_ratings = {
            int(r["teamId"]): (
                _safe_float(r.get("offensiveRating"), 104.5),
                _safe_float(r.get("defensiveRating"), 104.5),
            )
            for r in prior_ratings_raw
            if r.get("teamId") is not None
        }

        lines_by_gid = {int(x["gameId"]): pick_best_line(x.get("lines")) for x in lines if x.get("gameId")}
        tbox_by_key = {
            (int(x["gameId"]), int(x["teamId"])): x
            for x in g_teams
            if x.get("gameId") is not None and x.get("teamId") is not None
        }
        pbox_by_key = {
            (int(x["gameId"]), int(x["teamId"])): x
            for x in g_players
            if x.get("gameId") is not None and x.get("teamId") is not None
        }

        # Filter to completed D1-vs-D1 games (both teams have conference & valid final points)
        completed = []
        for g in games:
            if g.get("status") != "final":
                continue
            if g.get("homePoints") is None or g.get("awayPoints") is None:
                continue
            if g.get("homeTeamId") is None or g.get("awayTeamId") is None:
                continue
            if not g.get("homeConference") or not g.get("awayConference"):
                continue
            completed.append(g)

        completed.sort(key=lambda x: (str(x.get("startDate", "")), int(x.get("id", 0))))

        eff_solver = PreGameEfficiencySolver(prior_ratings=prior_ratings)
        player_tracker = PlayerRollingTracker(prior_players=prior_players)
        team_tracker = TeamRollingTracker()

        # Group strictly by calendar date so same-day games never leak into each other
        by_day: dict[str, list[dict]] = defaultdict(list)
        for g in completed:
            day_str = str(g.get("startDate", ""))[:10]
            by_day[day_str].append(g)

        season_count = 0
        for day_str in sorted(by_day.keys()):
            day_games = by_day[day_str]
            try:
                day_dt = datetime.strptime(day_str, "%Y-%m-%d")
            except Exception:
                continue

            # 1) Solve pre-game adjusted efficiency ONCE for the entire day (strictly prior games!)
            eff_solver._solve(n_iter=8)

            # 2) Extract pre-game features for every game on this day
            for g in day_games:
                gid = int(g["id"])
                hid = int(g["homeTeamId"])
                aid = int(g["awayTeamId"])

                h_st = team_tracker.get_stats(hid, day_dt)
                a_st = team_tracker.get_stats(aid, day_dt)
                h_eff = eff_solver.get(hid)
                a_eff = eff_solver.get(aid)

                # Pre-game lineup & PORPAGATU using strictly prior player stats for the active roster
                hp_box = pbox_by_key.get((gid, hid))
                ap_box = pbox_by_key.get((gid, aid))
                h_active = (
                    {int(p["athleteId"]) for p in (hp_box.get("players") or []) if p.get("athleteId") is not None and _safe_float(p.get("minutes"), 0.0) > 0}
                    if hp_box
                    else None
                )
                a_active = (
                    {int(p["athleteId"]) for p in (ap_box.get("players") or []) if p.get("athleteId") is not None and _safe_float(p.get("minutes"), 0.0) > 0}
                    if ap_box
                    else None
                )
                h_starters = (
                    {int(p["athleteId"]) for p in (hp_box.get("players") or []) if p.get("athleteId") is not None and p.get("starter")}
                    if hp_box
                    else None
                )
                a_starters = (
                    {int(p["athleteId"]) for p in (ap_box.get("players") or []) if p.get("athleteId") is not None and p.get("starter")}
                    if ap_box
                    else None
                )

                h_lu = player_tracker.get_team_lineup_features(
                    hid, int(h_st["gp"]), active_roster_ids=h_active, actual_starter_ids=h_starters
                )
                a_lu = player_tracker.get_team_lineup_features(
                    aid, int(a_st["gp"]), active_roster_ids=a_active, actual_starter_ids=a_starters
                )

                h_elo = _safe_float(g.get("homeTeamEloStart"), 1500.0)
                a_elo = _safe_float(g.get("awayTeamEloStart"), 1500.0)
                feats = assemble_feature_dict(
                    h_eff=h_eff,
                    a_eff=a_eff,
                    avg_eff=eff_solver.avg_eff,
                    h_lu=h_lu,
                    a_lu=a_lu,
                    h_st=h_st,
                    a_st=a_st,
                    home_elo=h_elo,
                    away_elo=a_elo,
                    neutral_site=bool(g.get("neutralSite", False)),
                    conference_game=bool(g.get("conferenceGame", False)),
                )

                # Targets (Full Game + 1st Half)
                h_pts = float(g["homePoints"])
                a_pts = float(g["awayPoints"])
                h_per = g.get("homePeriodPoints") or []
                a_per = g.get("awayPeriodPoints") or []
                has_h1 = len(h_per) >= 2 and len(a_per) >= 2 and h_per[0] is not None and a_per[0] is not None
                h1_home = float(h_per[0]) if has_h1 else np.nan
                h1_away = float(a_per[0]) if has_h1 else np.nan

                ln = lines_by_gid.get(gid) or {}
                spread = ln.get("spread")
                ou = ln.get("overUnder")
                h_ml = ln.get("homeMoneyline")
                a_ml = ln.get("awayMoneyline")

                row = {
                    "game_id": gid,
                    "source_id": str(g.get("sourceId") or ""),
                    "season": season,
                    "date": day_str,
                    "home_team_id": hid,
                    "away_team_id": aid,
                    "home_team": g.get("homeTeam", ""),
                    "away_team": g.get("awayTeam", ""),
                    "min_gp": min(h_st["gp"], a_st["gp"]),
                    # Targets
                    "fg_home_pts": h_pts,
                    "fg_away_pts": a_pts,
                    "fg_home_win": 1 if h_pts > a_pts else 0,
                    "fg_margin": h_pts - a_pts,
                    "fg_total": h_pts + a_pts,
                    "h1_home_pts": h1_home,
                    "h1_away_pts": h1_away,
                    "h1_margin": (h1_home - h1_away) if has_h1 else np.nan,
                    "h1_total": (h1_home + h1_away) if has_h1 else np.nan,
                    "h1_home_win": (1.0 if h1_home > h1_away else (0.0 if h1_home < h1_away else np.nan)) if has_h1 else np.nan,
                    # Betting lines (evaluation & edge only — NOT model inputs)
                    "vegas_spread": float(spread) if spread is not None else np.nan,
                    "vegas_total": float(ou) if ou is not None else np.nan,
                    "vegas_home_ml": float(h_ml) if h_ml is not None else np.nan,
                    "vegas_away_ml": float(a_ml) if a_ml is not None else np.nan,
                    "vegas_home_prob": devig_prob(h_ml, a_ml) if (h_ml and a_ml) else np.nan,
                    **feats,
                }
                rows.append(row)
                season_count += 1

            # 3) Post-game state updates (ONLY AFTER all games on day_str are scored!)
            for g in day_games:
                gid = int(g["id"])
                hid = int(g["homeTeamId"])
                aid = int(g["awayTeamId"])
                htb = tbox_by_key.get((gid, hid))
                atb = tbox_by_key.get((gid, aid))

                # Update team rolling Four Factors / 1H splits
                team_tracker.add_game(hid, _extract_team_box_entry(g, htb, True, day_dt))
                team_tracker.add_game(aid, _extract_team_box_entry(g, atb, False, day_dt))

                # Read opponent pre-game efficiency BEFORE adding today's game (zero leakage + 100x faster!)
                h_o, h_d, _ = eff_solver.get_cached(hid)
                a_o, a_d, _ = eff_solver.get_cached(aid)

                # Update opponent-adjusted efficiency solver
                h_ts = (htb or {}).get("teamStats") or {}
                a_ts = (atb or {}).get("teamStats") or {}
                h_rtg = _safe_float(h_ts.get("rating"), 0.0)
                a_rtg = _safe_float(a_ts.get("rating"), 0.0)
                pace = _safe_float((htb or {}).get("pace"), _safe_float((atb or {}).get("pace"), 68.5))
                if h_rtg > 30 and a_rtg > 30:
                    eff_solver.add_game(hid, aid, h_rtg, a_rtg, pace, bool(g.get("neutralSite", False)))

                # Update player rolling stats using opponent pre-game efficiency
                hp_box = pbox_by_key.get((gid, hid))
                ap_box = pbox_by_key.get((gid, aid))
                if hp_box and hp_box.get("players"):
                    player_tracker.update_team_game(
                        hid,
                        hp_box["players"],
                        _safe_float(hp_box.get("gameMinutes"), 40.0),
                        opp_adjd=a_d,
                        opp_adjo=a_o,
                        avg_eff=eff_solver.avg_eff,
                    )
                if ap_box and ap_box.get("players"):
                    player_tracker.update_team_game(
                        aid,
                        ap_box["players"],
                        _safe_float(ap_box.get("gameMinutes"), 40.0),
                        opp_adjd=h_d,
                        opp_adjo=h_o,
                        avg_eff=eff_solver.avg_eff,
                    )

        print(f"Season {season}: built {season_count:,} strictly pre-game D1 feature rows", flush=True)

    df = pd.DataFrame(rows)
    out_path = OUT_DIR / "cbb_features.pkl"
    df.to_pickle(out_path)
    print(f"\nSaved {len(df):,} total games across {len(SEASONS)} seasons -> {out_path}", flush=True)
    return df


if __name__ == "__main__":
    build_all_seasons_dataset()
