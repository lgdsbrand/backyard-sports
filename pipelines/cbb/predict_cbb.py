#!/usr/bin/env python3
"""
Generate daily CBB predictions (Full Game + 1st Half for Moneyline, Spread, and Totals)
with projected Starting 5 & Top-8 Rotation PORPAGATU lineups, ESPN live injuries,
OddsSphere-style Best Angles & Evidence comparisons, Records (Overall/Home-Away/L10/ATS/O-U),
Last-10 game logs, and 5-year Head-to-Head (H2H) history.

Outputs -> web/public/data/cbb/predictions.json & snapshot.json
"""

from __future__ import annotations

import json
import math
import pickle
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from scipy.stats import norm

from features_cbb import (
    CACHE_DIR,
    FEATURE_COLS,
    OUT_DIR as ART_DIR,
    PlayerRollingTracker,
    PreGameEfficiencySolver,
    TeamRollingTracker,
    _extract_team_box_entry,
    _load_json,
    _safe_float,
    american_to_implied,
    assemble_feature_dict,
    compute_player_porpagatu,
    devig_prob,
    pick_best_line,
)

ROOT = Path(__file__).resolve().parents[2]
WEB_DATA_DIR = ROOT / "web" / "public" / "data" / "cbb"
WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)
ET_TZ = ZoneInfo("America/New_York")

CURRENT_SEASON = 2027
PRIOR_SEASON = 2026
ALL_H2H_SEASONS = [2023, 2024, 2025, 2026, 2027]


def round_half(val: float) -> float:
    return round(val * 2.0) / 2.0


def prob_to_american(p: float) -> int:
    p = max(0.02, min(0.98, p))
    if p >= 0.5:
        return int(round(-100.0 * p / (1.0 - p)))
    return int(round(100.0 * (1.0 - p) / p))


def fmt_spread(val: float) -> str:
    if abs(val) < 0.05:
        return "PK"
    return f"+{val:.1f}" if val > 0 else f"{val:.1f}"


def fmt_odds(odds: int | float | None) -> str:
    if odds is None:
        return "—"
    iv = int(round(float(odds)))
    return f"+{iv}" if iv > 0 else f"{iv}"


def predict_from_bundle(market_cfg: dict, X: np.ndarray, is_clf: bool) -> float:
    wkey = market_cfg["winnerKey"]
    comps = market_cfg["components"]
    if wkey == "ensemble":
        keys = market_cfg["componentKeys"]
        weights = market_cfg["blendWeights"]
        if is_clf:
            val = sum(weights[i] * float(comps[keys[i]].predict_proba(X)[0]) for i in range(len(keys)))
            return max(0.02, min(0.98, val))
        return float(sum(weights[i] * float(comps[keys[i]].predict(X)[0]) for i in range(len(keys))))
    model = comps[wkey]
    if is_clf:
        return float(model.predict_proba(X)[0])
    return float(model.predict(X)[0])


def confidence_rating(prob: float, edge_pct: float) -> tuple[int, str, float]:
    """Return (0-100 confidence score, letter grade, suggested units)."""
    score = int(round(max(35.0, min(96.0, (prob - 0.45) * 140.0 + max(0.0, edge_pct) * 2.4 + 42.0))))
    if score >= 84:
        grade, units = "A+", 2.5
    elif score >= 78:
        grade, units = "A", 2.0
    elif score >= 72:
        grade, units = "A-", 1.75
    elif score >= 66:
        grade, units = "B+", 1.5
    elif score >= 60:
        grade, units = "B", 1.0
    elif score >= 54:
        grade, units = "B-", 0.75
    else:
        grade, units = "C+", 0.5
    return score, grade, units


def angle_tier(prob: float, edge_pct: float) -> str:
    if prob >= 0.58 and edge_pct >= 3.5:
        return "BEST ANGLE"
    if prob >= 0.54 and edge_pct >= 1.5:
        return "LEAN"
    return "WATCHLIST"


def build_team_maps() -> tuple[dict[int, dict], dict[str, dict]]:
    teams = _load_json(CACHE_DIR / "teams.json")
    by_id: dict[int, dict] = {}
    by_espn: dict[str, dict] = {}
    for t in teams:
        tid = t.get("id")
        if tid is None:
            continue
        logos = t.get("logos") or []
        logo_light = next((u for u in logos if "/256/" in u and "-dark" not in u), logos[0] if logos else "")
        logo_dark = next((u for u in logos if "/256/" in u and "-dark" in u), logo_light)
        src_id = str(t.get("sourceId") or "")
        if not logo_light and src_id:
            logo_light = f"https://a.espncdn.com/i/teamlogos/ncaa/500/{src_id}.png"
            logo_dark = logo_light
        info = {
            "id": int(tid),
            "espnId": src_id,
            "school": t.get("school", ""),
            "mascot": t.get("mascot", ""),
            "abbreviation": (t.get("abbreviation") or t.get("school", "")[:4]).upper(),
            "displayName": t.get("displayName") or t.get("school", ""),
            "shortName": t.get("shortDisplayName") or t.get("school", ""),
            "conference": t.get("conference") or "",
            "color": f"#{t['primaryColor']}" if t.get("primaryColor") else "#0284c7",
            "logo": logo_light,
            "logoDark": logo_dark,
        }
        by_id[int(tid)] = info
        if src_id:
            by_espn[src_id] = info
    return by_id, by_espn


def build_h2h_index() -> dict[tuple[int, int], list[dict]]:
    """
    Index completed H2H games across 2023-2027 (5 seasons).
    Caches compact 2023-2026 historical H2H records in pipelines/cbb/artifacts/h2h_history.json
    so fresh GitHub Actions --daily runs retain full 5-year H2H history without re-downloading 2023-2026.
    """
    hist_path = ART_DIR / "h2h_history.json"
    hist_records: list[dict] = []
    hist_seasons = [s for s in ALL_H2H_SEASONS if s < CURRENT_SEASON]
    has_local_hist = all((CACHE_DIR / f"season_{s}" / "games.json").exists() for s in hist_seasons)

    if has_local_hist:
        for season in hist_seasons:
            games = _load_json(CACHE_DIR / f"season_{season}" / "games.json")
            for g in games:
                if g.get("status") != "final":
                    continue
                hid, aid = g.get("homeTeamId"), g.get("awayTeamId")
                hp, ap = g.get("homePoints"), g.get("awayPoints")
                if hid is None or aid is None or hp is None or ap is None:
                    continue
                h_per = g.get("homePeriodPoints") or []
                a_per = g.get("awayPeriodPoints") or []
                h1_str = f"{h_per[0]}-{a_per[0]}" if (len(h_per) >= 2 and len(a_per) >= 2) else None
                hist_records.append(
                    {
                        "date": str(g.get("startDate", ""))[:10],
                        "season": f"{season - 1}-{str(season)[-2:]}",
                        "homeTeamId": int(hid),
                        "awayTeamId": int(aid),
                        "homeTeam": g.get("homeTeam", ""),
                        "awayTeam": g.get("awayTeam", ""),
                        "homePoints": int(hp),
                        "awayPoints": int(ap),
                        "h1Score": h1_str,
                        "neutralSite": bool(g.get("neutralSite", False)),
                    }
                )
        with open(hist_path, "w", encoding="utf-8") as f:
            json.dump(hist_records, f, separators=(",", ":"))
    elif hist_path.exists():
        hist_records = _load_json(hist_path)

    # Merge current season completed games
    curr_games = _load_json(CACHE_DIR / f"season_{CURRENT_SEASON}" / "games.json")
    for g in curr_games:
        if g.get("status") != "final":
            continue
        hid, aid = g.get("homeTeamId"), g.get("awayTeamId")
        hp, ap = g.get("homePoints"), g.get("awayPoints")
        if hid is None or aid is None or hp is None or ap is None:
            continue
        h_per = g.get("homePeriodPoints") or []
        a_per = g.get("awayPeriodPoints") or []
        h1_str = f"{h_per[0]}-{a_per[0]}" if (len(h_per) >= 2 and len(a_per) >= 2) else None
        hist_records.append(
            {
                "date": str(g.get("startDate", ""))[:10],
                "season": f"{CURRENT_SEASON - 1}-{str(CURRENT_SEASON)[-2:]}",
                "homeTeamId": int(hid),
                "awayTeamId": int(aid),
                "homeTeam": g.get("homeTeam", ""),
                "awayTeam": g.get("awayTeam", ""),
                "homePoints": int(hp),
                "awayPoints": int(ap),
                "h1Score": h1_str,
                "neutralSite": bool(g.get("neutralSite", False)),
            }
        )

    h2h: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for rec in hist_records:
        key = (min(int(rec["homeTeamId"]), int(rec["awayTeamId"])), max(int(rec["homeTeamId"]), int(rec["awayTeamId"])))
        h2h[key].append(rec)
    for k in h2h:
        h2h[k].sort(key=lambda x: x["date"], reverse=True)
    return h2h


def _format_record_summary(team_id: int, games_log: list[dict], is_home_role: bool) -> dict:
    w = l = hw = hl = aw = al = cw = cl = 0
    ats_w = ats_l = ats_p = 0
    ou_o = ou_u = ou_p = 0
    for g in games_log:
        won = g["won"]
        if won:
            w += 1
        else:
            l += 1
        if g["isHome"]:
            if won:
                hw += 1
            else:
                hl += 1
        else:
            if won:
                aw += 1
            else:
                al += 1
        if g["conf"]:
            if won:
                cw += 1
            else:
                cl += 1
        if g["ats"] == "W":
            ats_w += 1
        elif g["ats"] == "L":
            ats_l += 1
        elif g["ats"] == "P":
            ats_p += 1
        if g["ou"] == "O":
            ou_o += 1
        elif g["ou"] == "U":
            ou_u += 1
        elif g["ou"] == "P":
            ou_p += 1

    l10 = games_log[-10:]
    l10_w = sum(1 for x in l10 if x["won"])
    l10_l = len(l10) - l10_w
    return {
        "overall": f"{w}-{l}",
        "splitLabel": "Home" if is_home_role else "Away",
        "split": f"{hw}-{hl}" if is_home_role else f"{aw}-{al}",
        "home": f"{hw}-{hl}",
        "away": f"{aw}-{al}",
        "conf": f"{cw}-{cl}",
        "last10": f"{l10_w}-{l10_l}",
        "ats": f"{ats_w}-{ats_l}" + (f"-{ats_p}" if ats_p else ""),
        "ou": f"{ou_o}-{ou_u}" + (f"-{ou_p}" if ou_p else ""),
    }


def _build_lineup_cards(
    team_id: int,
    team_gp: int,
    player_tracker: PlayerRollingTracker,
    official_porpag_map: dict[int, dict],
    injuries_list: list[dict],
) -> tuple[list[dict], dict[str, float], list[dict]]:
    """
    Build detailed Starting 5 + Top-8 Rotation player cards with official CBBD PORPAGATU + D-PORPAGATU,
    marking ESPN live injury statuses (OUT / GTD) and computing active vs missing lineup PORPAGATU.
    """
    inj_by_espn_id: dict[str, dict] = {}
    inj_by_name: dict[str, dict] = {}
    for inj in injuries_list:
        eid = str(inj.get("espnAthleteId") or "")
        nm = str(inj.get("name") or "").strip().lower()
        if eid:
            inj_by_espn_id[eid] = inj
        if nm:
            inj_by_name[nm] = inj

    tmap = player_tracker.team_players.get(team_id, {})
    raw_players: list[dict] = []
    for aid in tmap:
        snap = player_tracker.get_player_snapshot(team_id, team_gp, aid)
        off = official_porpag_map.get(aid) or {}
        # Use official CBBD season PORPAG when available (blended gently if games played)
        porpag = _safe_float(off.get("PORPAG"), snap["porpag"]) if off.get("PORPAG") is not None else snap["porpag"]
        usage = _safe_float(off.get("usage"), snap["usage"]) if off.get("usage") is not None else snap["usage"]
        ortg = _safe_float(off.get("offensiveRating"), snap["adj_ortg"]) if off.get("offensiveRating") is not None else snap["adj_ortg"]
        drtg = _safe_float(off.get("defensiveRating"), snap["adj_drtg"]) if off.get("defensiveRating") is not None else snap["adj_drtg"]
        efg = _safe_float(off.get("effectiveFieldGoalPct"), 50.0)
        ts = _safe_float(off.get("trueShootingPct"), 0.54)
        if ts <= 1.2:
            ts *= 100.0
        _, d_porpag, _ = compute_player_porpagatu(snap["min_share"], usage, ortg, drtg, snap["gamescore"])
        twoway = 0.62 * porpag + 0.38 * d_porpag + 0.08 * snap["gamescore"]

        espn_aid = str(snap.get("athleteSourceId") or off.get("athleteSourceId") or "")
        nm_lower = (snap.get("name") or off.get("name") or "").strip().lower()
        inj = inj_by_espn_id.get(espn_aid) or inj_by_name.get(nm_lower)
        inj_status = None
        inj_detail = ""
        is_out = False
        is_gtd = False
        if inj:
            st_raw = str(inj.get("status") or "").upper()
            inj_detail = str(inj.get("detail") or "")
            if "OUT" in st_raw or "SUSP" in st_raw or "INACTIVE" in st_raw:
                inj_status = "OUT"
                is_out = True
            elif any(k in st_raw for k in ("DOUBT", "QUEST", "DAY-TO-DAY", "GTD", "PROB")):
                inj_status = "GTD"
                is_gtd = True

        headshot = (
            f"https://a.espncdn.com/i/headshots/mens-college-basketball/players/full/{espn_aid}.png"
            if espn_aid
            else ""
        )

        raw_players.append(
            {
                "athleteId": aid,
                "espnId": espn_aid,
                "name": snap.get("name") or off.get("name") or "Player",
                "position": snap.get("position") or off.get("position") or "G",
                "headshot": headshot,
                "games": int(snap["games"]),
                "startRate": round(float(snap["start_rate"]), 2),
                "minShare": float(snap["min_share"]),
                "minPg": round(float(snap["min_pg"]), 1),
                "porpag": round(float(porpag), 2),
                "dPorpag": round(float(d_porpag), 2),
                "twoWay": round(float(twoway), 2),
                "usage": round(float(usage), 1),
                "ortg": round(float(ortg), 1),
                "drtg": round(float(drtg), 1),
                "netRtg": round(float(ortg - drtg), 1),
                "efgPct": round(float(efg), 1),
                "tsPct": round(float(ts), 1),
                "ppg": round(float(snap["ppg"]), 1),
                "rpg": round(float(snap["rpg"]), 1),
                "apg": round(float(snap["apg"]), 1),
                "gameScore": round(float(snap["gamescore"]), 1),
                "injuryStatus": inj_status,
                "injuryDetail": inj_detail,
                "_isOut": is_out,
                "_isGtd": is_gtd,
            }
        )

    # Sort rotation by start_rate + minutes share
    raw_players.sort(key=lambda x: (x["startRate"] * 0.55 + x["minShare"] * 0.45, x["porpag"]), reverse=True)
    active = [p for p in raw_players if not p["_isOut"]]
    missing = [p for p in raw_players if p["_isOut"] and p["minPg"] >= 10.0]

    for idx, p in enumerate(active):
        p["starter"] = idx < 5
    for p in missing:
        p["starter"] = False

    starters = active[:5]
    top8 = active[:8]
    bench68 = active[5:8]

    def gtd_mult(p: dict) -> float:
        return 0.60 if p["_isGtd"] else 1.0

    s5_porpag = sum(p["porpag"] * gtd_mult(p) for p in starters)
    top8_porpag = sum(p["porpag"] * gtd_mult(p) for p in top8)
    dporpag = sum(p["dPorpag"] * gtd_mult(p) for p in top8)
    twoway = sum(p["twoWay"] * gtd_mult(p) for p in top8)
    depth_porpag = sum(p["porpag"] * gtd_mult(p) for p in bench68)
    by_p = sorted(top8, key=lambda x: x["porpag"], reverse=True)
    star2_porpag = sum(p["porpag"] * gtd_mult(p) for p in by_p[:2])
    missing_porpag = sum(max(0.0, p["porpag"]) + 0.35 * max(0.0, p["dPorpag"]) for p in missing)

    w_usg = sum(max(0.05, p["minShare"]) * max(10.0, p["usage"]) * gtd_mult(p) for p in top8)
    usg_ortg = (
        sum(max(0.05, p["minShare"]) * max(10.0, p["usage"]) * p["ortg"] * gtd_mult(p) for p in top8)
        / max(1e-6, w_usg)
    )
    w_min = sum(max(0.05, p["minShare"]) * gtd_mult(p) for p in top8)
    min_netrtg = (
        sum(max(0.05, p["minShare"]) * p["netRtg"] * gtd_mult(p) for p in top8)
        / max(1e-6, w_min)
    )
    gamescore_tot = sum(p["gameScore"] * gtd_mult(p) for p in top8)

    lu_feats = {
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

    clean_cards = [
        {k: v for k, v in p.items() if not k.startswith("_")}
        for p in (top8 + missing[:3])
    ]
    missing_cards = [
        {
            "name": p["name"],
            "position": p["position"],
            "porpag": p["porpag"],
            "ppg": p["ppg"],
            "minPg": p["minPg"],
            "status": p["injuryStatus"],
            "detail": p["injuryDetail"],
        }
        for p in missing
    ]
    return clean_cards, lu_feats, missing_cards


def build_predictions() -> None:
    model_path = ART_DIR / "cbb_models.pkl"
    if not model_path.exists():
        raise FileNotFoundError(f"Run backtest_and_train_cbb.py first -> missing {model_path}")

    import backtest_and_train_cbb as _bt_mod

    class _CbbUnpickler(pickle.Unpickler):
        def find_class(self, module, name):
            if module == "__main__" and hasattr(_bt_mod, name):
                return getattr(_bt_mod, name)
            return super().find_class(module, name)

    with open(model_path, "rb") as f:
        bundle = _CbbUnpickler(f).load()
    markets = bundle["markets"]

    teams_by_id, teams_by_espn = build_team_maps()
    h2h_index = build_h2h_index()

    sdir = CACHE_DIR / f"season_{CURRENT_SEASON}"
    prior_dir = CACHE_DIR / f"season_{PRIOR_SEASON}"
    games = _load_json(sdir / "games.json")
    lines = _load_json(sdir / "lines.json")
    g_teams = _load_json(sdir / "games_teams.json")
    g_players = _load_json(sdir / "games_players.json")
    curr_player_season = _load_json(sdir / "player_season.json")
    curr_adj_ratings = _load_json(sdir / "ratings_adjusted.json")
    prior_players = _load_json(prior_dir / "player_season.json")
    prior_ratings_raw = _load_json(prior_dir / "ratings_adjusted.json")
    espn_slate = _load_json(CACHE_DIR / "espn_live_slate.json") or {}

    official_porpag_map = {
        int(p["athleteId"]): p for p in curr_player_season if p.get("athleteId") is not None
    }
    official_ranks = {
        int(r["teamId"]): {
            "adjO": _safe_float(r.get("offensiveRating"), 104.5),
            "adjD": _safe_float(r.get("defensiveRating"), 104.5),
            "adjEM": _safe_float(r.get("netRating"), 0.0),
            "rankNet": (r.get("rankings") or {}).get("net"),
            "rankOff": (r.get("rankings") or {}).get("offense"),
            "rankDef": (r.get("rankings") or {}).get("defense"),
        }
        for r in curr_adj_ratings
        if r.get("teamId") is not None
    }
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

    # Build 4-day window in Eastern Time: Yesterday, Today, Tomorrow, Day+2
    now_et = datetime.now(ET_TZ)
    slate_dates = [(now_et + timedelta(days=d)).strftime("%Y-%m-%d") for d in (-1, 0, 1, 2)]
    slate_date_set = set(slate_dates)
    yesterday_et = slate_dates[0]
    today_et = slate_dates[1]

    def game_et_date(start_iso: str) -> str:
        try:
            dt = datetime.fromisoformat(start_iso.replace("Z", "+00:00")).astimezone(ET_TZ)
            return dt.strftime("%Y-%m-%d")
        except Exception:
            return str(start_iso)[:10]

    def game_et_time(start_iso: str, tbd: bool = False) -> str:
        if tbd:
            return "TBD"
        try:
            dt = datetime.fromisoformat(start_iso.replace("Z", "+00:00")).astimezone(ET_TZ)
            return dt.strftime("%-I:%M %p ET")
        except Exception:
            return "TBD"

    # Build chronological state up to BEFORE yesterday, score yesterday pre-game, then update through today!
    completed_2027 = [
        g
        for g in games
        if g.get("status") == "final"
        and g.get("homePoints") is not None
        and g.get("awayPoints") is not None
        and g.get("homeTeamId") is not None
        and g.get("awayTeamId") is not None
    ]
    completed_2027.sort(key=lambda x: (str(x.get("startDate", "")), int(x.get("id", 0))))

    eff_solver = PreGameEfficiencySolver(prior_ratings=prior_ratings)
    player_tracker = PlayerRollingTracker(prior_players=prior_players)
    team_tracker = TeamRollingTracker()
    team_rich_logs: dict[int, list[dict]] = defaultdict(list)

    def ingest_completed_game(g: dict) -> None:
        gid = int(g["id"])
        hid = int(g["homeTeamId"])
        aid = int(g["awayTeamId"])
        day_str = game_et_date(str(g.get("startDate", "")))
        try:
            day_dt = datetime.strptime(day_str, "%Y-%m-%d")
        except Exception:
            day_dt = now_et.replace(tzinfo=None)

        htb = tbox_by_key.get((gid, hid))
        atb = tbox_by_key.get((gid, aid))
        team_tracker.add_game(hid, _extract_team_box_entry(g, htb, True, day_dt))
        team_tracker.add_game(aid, _extract_team_box_entry(g, atb, False, day_dt))

        h_o, h_d, _ = eff_solver.get_cached(hid)
        a_o, a_d, _ = eff_solver.get_cached(aid)

        h_ts = (htb or {}).get("teamStats") or {}
        a_ts = (atb or {}).get("teamStats") or {}
        h_rtg = _safe_float(h_ts.get("rating"), 0.0)
        a_rtg = _safe_float(a_ts.get("rating"), 0.0)
        pace = _safe_float((htb or {}).get("pace"), _safe_float((atb or {}).get("pace"), 68.5))
        if h_rtg > 30 and a_rtg > 30:
            eff_solver.add_game(hid, aid, h_rtg, a_rtg, pace, bool(g.get("neutralSite", False)))

        hp_box = pbox_by_key.get((gid, hid))
        ap_box = pbox_by_key.get((gid, aid))
        if hp_box and hp_box.get("players"):
            player_tracker.update_team_game(
                hid, hp_box["players"], _safe_float(hp_box.get("gameMinutes"), 40.0), a_d, a_o, eff_solver.avg_eff
            )
        if ap_box and ap_box.get("players"):
            player_tracker.update_team_game(
                aid, ap_box["players"], _safe_float(ap_box.get("gameMinutes"), 40.0), h_d, h_o, eff_solver.avg_eff
            )

        # Rich log entry for Last-10 & ATS/O-U splits
        hp = int(g["homePoints"])
        ap = int(g["awayPoints"])
        h_per = g.get("homePeriodPoints") or []
        a_per = g.get("awayPeriodPoints") or []
        h1_h = int(h_per[0]) if len(h_per) >= 2 and h_per[0] is not None else None
        h1_a = int(a_per[0]) if len(a_per) >= 2 and a_per[0] is not None else None
        ln = lines_by_gid.get(gid) or {}
        spr = ln.get("spread")
        tot = ln.get("overUnder")

        def ats_res(my_margin: float, my_spread: float | None) -> str:
            if my_spread is None:
                return ""
            v = my_margin + float(my_spread)
            if abs(v) < 1e-6:
                return "P"
            return "W" if v > 0 else "L"

        def ou_res(total_pts: float, line_tot: float | None) -> str:
            if line_tot is None:
                return ""
            v = total_pts - float(line_tot)
            if abs(v) < 1e-6:
                return "P"
            return "O" if v > 0 else "U"

        ou_flag = ou_res(hp + ap, tot)
        conf_g = bool(g.get("conferenceGame", False))
        team_rich_logs[hid].append(
            {
                "date": day_str,
                "opponent": g.get("awayTeam", ""),
                "isHome": True,
                "myPts": hp,
                "oppPts": ap,
                "h1": f"{h1_h}-{h1_a}" if (h1_h is not None and h1_a is not None) else None,
                "won": hp > ap,
                "margin": hp - ap,
                "ats": ats_res(hp - ap, spr),
                "ou": ou_flag,
                "conf": conf_g,
            }
        )
        team_rich_logs[aid].append(
            {
                "date": day_str,
                "opponent": g.get("homeTeam", ""),
                "isHome": False,
                "myPts": ap,
                "oppPts": hp,
                "h1": f"{h1_a}-{h1_h}" if (h1_h is not None and h1_a is not None) else None,
                "won": ap > hp,
                "margin": ap - hp,
                "ats": ats_res(ap - hp, -float(spr) if spr is not None else None),
                "ou": ou_flag,
                "conf": conf_g,
            }
        )

    # Split completed 2027 games into before-yesterday vs yesterday+
    before_yday = [g for g in completed_2027 if game_et_date(str(g.get("startDate", ""))) < yesterday_et]
    yday_and_after = [g for g in completed_2027 if game_et_date(str(g.get("startDate", ""))) >= yesterday_et]

    for g in before_yday:
        ingest_completed_game(g)
    eff_solver._solve(n_iter=10)

    espn_events_by_id = espn_slate.get("eventsById") or {}
    espn_injuries = espn_slate.get("injuriesByEvent") or {}

    # Score helper for a single game using current pre-game state
    def score_game(g: dict) -> dict | None:
        gid = int(g["id"])
        hid = g.get("homeTeamId")
        aid = g.get("awayTeamId")
        if hid is None or aid is None:
            return None
        hid, aid = int(hid), int(aid)
        # Keep D1 vs D1 matchups (at least one conference populated, skip obvious NAIA blowouts if both missing)
        if not g.get("homeConference") and not g.get("awayConference"):
            return None

        src_id = str(g.get("sourceId") or "")
        espn_ev = espn_events_by_id.get(src_id) or {}
        et_date = game_et_date(str(g.get("startDate", "")))
        try:
            day_dt = datetime.strptime(et_date, "%Y-%m-%d")
        except Exception:
            day_dt = now_et.replace(tzinfo=None)

        h_info = teams_by_id.get(hid) or {"id": hid, "espnId": "", "school": g.get("homeTeam", "Home"), "abbreviation": g.get("homeTeam", "HOM")[:4].upper(), "displayName": g.get("homeTeam", "Home"), "shortName": g.get("homeTeam", "Home"), "conference": g.get("homeConference") or "", "color": "#0284c7", "logo": "", "logoDark": ""}
        a_info = teams_by_id.get(aid) or {"id": aid, "espnId": "", "school": g.get("awayTeam", "Away"), "abbreviation": g.get("awayTeam", "AWY")[:4].upper(), "displayName": g.get("awayTeam", "Away"), "shortName": g.get("awayTeam", "Away"), "conference": g.get("awayConference") or "", "color": "#64748b", "logo": "", "logoDark": ""}

        # Prefer ESPN logos/abbrevs if CBBD logo missing
        if espn_ev:
            eh = espn_ev.get("home") or {}
            ea = espn_ev.get("away") or {}
            if eh.get("logo"):
                h_info = {**h_info, "logo": eh["logo"], "apRank": eh.get("rank")}
            if ea.get("logo"):
                a_info = {**a_info, "logo": ea["logo"], "apRank": ea.get("rank")}
            if eh.get("abbreviation"):
                h_info = {**h_info, "abbreviation": eh["abbreviation"]}
            if ea.get("abbreviation"):
                a_info = {**a_info, "abbreviation": ea["abbreviation"]}

        h_st = team_tracker.get_stats(hid, day_dt)
        a_st = team_tracker.get_stats(aid, day_dt)
        h_eff = eff_solver.get(hid)
        a_eff = eff_solver.get(aid)

        # Blend live official CBBD adjusted ratings gently for current upcoming slate
        if et_date >= today_et:
            if hid in official_ranks:
                h_eff = (0.55 * official_ranks[hid]["adjO"] + 0.45 * h_eff[0], 0.55 * official_ranks[hid]["adjD"] + 0.45 * h_eff[1], h_eff[2])
            if aid in official_ranks:
                a_eff = (0.55 * official_ranks[aid]["adjO"] + 0.45 * a_eff[0], 0.55 * official_ranks[aid]["adjD"] + 0.45 * a_eff[1], a_eff[2])

        ev_inj_map = espn_injuries.get(src_id) or {}
        h_inj_list = ev_inj_map.get(str(h_info.get("espnId", "")), [])
        a_inj_list = ev_inj_map.get(str(a_info.get("espnId", "")), [])

        h_lineup_cards, h_lu, h_missing = _build_lineup_cards(hid, int(h_st["gp"]), player_tracker, official_porpag_map, h_inj_list)
        a_lineup_cards, a_lu, a_missing = _build_lineup_cards(aid, int(a_st["gp"]), player_tracker, official_porpag_map, a_inj_list)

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
        X = np.array([[feats[c] for c in FEATURE_COLS]], dtype=float)

        # Predict ALL 6 Markets
        fg_home_win_p = predict_from_bundle(markets["fg_ml"], X, is_clf=True)
        fg_proj_margin = predict_from_bundle(markets["fg_spread"], X, is_clf=False)
        fg_proj_total = predict_from_bundle(markets["fg_total"], X, is_clf=False)

        h1_home_win_p = predict_from_bundle(markets["h1_ml"], X, is_clf=True)
        h1_proj_margin = predict_from_bundle(markets["h1_spread"], X, is_clf=False)
        h1_proj_total = predict_from_bundle(markets["h1_total"], X, is_clf=False)

        # Ensure score coherence
        fg_proj_total = max(108.0, min(188.0, fg_proj_total))
        h1_proj_total = max(48.0, min(92.0, h1_proj_total))
        fg_home_score = round((fg_proj_total + fg_proj_margin) / 2.0, 1)
        fg_away_score = round((fg_proj_total - fg_proj_margin) / 2.0, 1)
        h1_home_score = round((h1_proj_total + h1_proj_margin) / 2.0, 1)
        h1_away_score = round((h1_proj_total - h1_proj_margin) / 2.0, 1)

        # Market lines (merge CBBD + ESPN DraftKings live odds)
        cb_ln = lines_by_gid.get(gid) or {}
        espn_ln = espn_ev.get("odds") or {}
        provider = cb_ln.get("provider") or espn_ln.get("provider") or "DraftKings"
        if provider == "Draft Kings":
            provider = "DraftKings"

        book_spread = cb_ln.get("spread") if cb_ln.get("spread") is not None else espn_ln.get("spread")
        open_spread = cb_ln.get("spreadOpen") if cb_ln.get("spreadOpen") is not None else espn_ln.get("spreadOpen")
        book_total = cb_ln.get("overUnder") if cb_ln.get("overUnder") is not None else espn_ln.get("overUnder")
        open_total = cb_ln.get("overUnderOpen") if cb_ln.get("overUnderOpen") is not None else espn_ln.get("overUnderOpen")
        home_ml = cb_ln.get("homeMoneyline") if cb_ln.get("homeMoneyline") is not None else espn_ln.get("homeMoneyline")
        away_ml = cb_ln.get("awayMoneyline") if cb_ln.get("awayMoneyline") is not None else espn_ln.get("awayMoneyline")

        has_book_spread = book_spread is not None
        has_book_total = book_total is not None
        has_book_ml = home_ml is not None and away_ml is not None

        # If spread exists without ML, synthesize fair ML from spread (~Normal(0, 10.8))
        fg_sp_std = float(markets["fg_spread"].get("residStd", 10.6))
        fg_tot_std = float(markets["fg_total"].get("residStd", 12.6))
        h1_sp_std = float(markets["h1_spread"].get("residStd", 7.6))
        h1_tot_std = float(markets["h1_total"].get("residStd", 8.6))

        # Full Game Moneyline evaluation
        fg_ml_side = "home" if fg_home_win_p >= 0.5 else "away"
        fg_ml_prob = fg_home_win_p if fg_ml_side == "home" else (1.0 - fg_home_win_p)
        fg_ml_team = h_info["abbreviation"] if fg_ml_side == "home" else a_info["abbreviation"]
        fg_ml_book_odds = int(home_ml) if (fg_ml_side == "home" and home_ml is not None) else (int(away_ml) if (fg_ml_side == "away" and away_ml is not None) else None)
        if has_book_ml:
            mkt_home_p = devig_prob(home_ml, away_ml) or 0.5
            fg_ml_mkt_p = mkt_home_p if fg_ml_side == "home" else (1.0 - mkt_home_p)
            fg_ml_edge = (fg_ml_prob - fg_ml_mkt_p) * 100.0
        elif has_book_spread:
            mkt_home_p = float(norm.cdf(-float(book_spread) / fg_sp_std))
            fg_ml_mkt_p = mkt_home_p if fg_ml_side == "home" else (1.0 - mkt_home_p)
            fg_ml_edge = (fg_ml_prob - fg_ml_mkt_p) * 100.0
            fg_ml_book_odds = prob_to_american(fg_ml_mkt_p)
        else:
            fg_ml_mkt_p = 0.5
            fg_ml_edge = (fg_ml_prob - 0.5) * 100.0

        ml_conf, ml_grade, ml_units = confidence_rating(fg_ml_prob, fg_ml_edge)

        # Full Game Spread evaluation (book_spread is Home spread)
        eff_spread = float(book_spread) if has_book_spread else round_half(-fg_proj_margin)
        home_cover_p = float(norm.cdf((fg_proj_margin + eff_spread) / fg_sp_std))
        sp_side = "home" if home_cover_p >= 0.5 else "away"
        sp_prob = home_cover_p if sp_side == "home" else (1.0 - home_cover_p)
        sp_line_for_pick = eff_spread if sp_side == "home" else -eff_spread
        sp_team = h_info["abbreviation"] if sp_side == "home" else a_info["abbreviation"]
        sp_edge_pts = (fg_proj_margin + eff_spread) if sp_side == "home" else -(fg_proj_margin + eff_spread)
        sp_edge_pct = (sp_prob - 0.5238) * 100.0 if has_book_spread else 0.0
        sp_conf, sp_grade, sp_units = confidence_rating(sp_prob, sp_edge_pct)

        # Full Game Total evaluation
        eff_total = float(book_total) if has_book_total else round_half(fg_proj_total)
        over_p = float(norm.cdf((fg_proj_total - eff_total) / fg_tot_std))
        tot_side = "OVER" if over_p >= 0.5 else "UNDER"
        tot_prob = over_p if tot_side == "OVER" else (1.0 - over_p)
        tot_edge_pts = abs(fg_proj_total - eff_total)
        tot_edge_pct = (tot_prob - 0.5238) * 100.0 if has_book_total else 0.0
        tot_conf, tot_grade, tot_units = confidence_rating(tot_prob, tot_edge_pct)

        # 1st Half Moneyline / Spread / Total
        h1_ml_side = "home" if h1_home_win_p >= 0.5 else "away"
        h1_ml_prob = h1_home_win_p if h1_ml_side == "home" else (1.0 - h1_home_win_p)
        h1_ml_team = h_info["abbreviation"] if h1_ml_side == "home" else a_info["abbreviation"]

        h1_est_spread = round_half(eff_spread * 0.48) if has_book_spread else round_half(-h1_proj_margin)
        h1_mkt_home_p = float(norm.cdf(-h1_est_spread / h1_sp_std)) if has_book_spread else 0.5
        h1_ml_mkt_p = h1_mkt_home_p if h1_ml_side == "home" else (1.0 - h1_mkt_home_p)
        h1_ml_edge = (h1_ml_prob - h1_ml_mkt_p) * 100.0 if has_book_spread else 0.0

        h1_home_cover_p = float(norm.cdf((h1_proj_margin + h1_est_spread) / h1_sp_std))
        h1_sp_side = "home" if h1_home_cover_p >= 0.5 else "away"
        h1_sp_prob = h1_home_cover_p if h1_sp_side == "home" else (1.0 - h1_home_cover_p)
        h1_sp_line_pick = h1_est_spread if h1_sp_side == "home" else -h1_est_spread
        h1_sp_team = h_info["abbreviation"] if h1_sp_side == "home" else a_info["abbreviation"]
        h1_sp_edge_pts = abs(h1_proj_margin + h1_est_spread)
        h1_sp_edge_pct = (h1_sp_prob - 0.5238) * 100.0 if has_book_spread else 0.0

        h1_est_total = round_half(eff_total * 0.472) if has_book_total else round_half(h1_proj_total)
        h1_over_p = float(norm.cdf((h1_proj_total - h1_est_total) / h1_tot_std))
        h1_tot_side = "OVER" if h1_over_p >= 0.5 else "UNDER"
        h1_tot_prob = h1_over_p if h1_tot_side == "OVER" else (1.0 - h1_over_p)
        h1_tot_edge_pts = abs(h1_proj_total - h1_est_total)
        h1_tot_edge_pct = (h1_tot_prob - 0.5238) * 100.0 if has_book_total else 0.0

        # Choose BEST ANGLE across FG ML, Spread, Total (OddsSphere style)
        candidates = [
            {
                "market": "MONEYLINE",
                "title": f"{fg_ml_team} MONEYLINE",
                "pickLabel": f"{fg_ml_team} ML",
                "prob": round(fg_ml_prob * 100.0, 1),
                "marketProb": round(fg_ml_mkt_p * 100.0, 1),
                "edgePct": round(fg_ml_edge, 1),
                "odds": fg_ml_book_odds if fg_ml_book_odds is not None else prob_to_american(fg_ml_prob),
                "confidence": ml_conf,
                "grade": ml_grade,
                "units": ml_units,
                "score": fg_ml_edge * 1.4 + (fg_ml_prob - 0.5) * 35.0 if (has_book_ml or has_book_spread) else (fg_ml_prob - 0.5) * 40.0,
            },
            {
                "market": "SPREAD",
                "title": f"{sp_team} SPREAD",
                "pickLabel": f"{sp_team} {fmt_spread(sp_line_for_pick)}",
                "prob": round(sp_prob * 100.0, 1),
                "marketProb": 52.4,
                "edgePct": round(sp_edge_pct, 1),
                "odds": -110,
                "confidence": sp_conf,
                "grade": sp_grade,
                "units": sp_units,
                "score": sp_edge_pct * 1.65 + (sp_prob - 0.5) * 28.0 if has_book_spread else -10.0,
            },
            {
                "market": "TOTAL",
                "title": f"{tot_side} {eff_total:.1f}",
                "pickLabel": f"{tot_side.title()} {eff_total:.1f}",
                "prob": round(tot_prob * 100.0, 1),
                "marketProb": 52.4,
                "edgePct": round(tot_edge_pct, 1),
                "odds": -110,
                "confidence": tot_conf,
                "grade": tot_grade,
                "units": tot_units,
                "score": tot_edge_pct * 1.65 + (tot_prob - 0.5) * 28.0 if has_book_total else -10.0,
            },
        ]
        best_angle = max(candidates, key=lambda x: x["score"])

        # Assign OddsSphere tier badges
        ml_tier = "BEST ANGLE" if best_angle["market"] == "MONEYLINE" and best_angle["edgePct"] >= 2.0 else angle_tier(fg_ml_prob, fg_ml_edge)
        sp_tier = "BEST ANGLE" if best_angle["market"] == "SPREAD" and best_angle["edgePct"] >= 2.0 else angle_tier(sp_prob, sp_edge_pct)
        tot_tier = "BEST ANGLE" if best_angle["market"] == "TOTAL" and best_angle["edgePct"] >= 2.0 else angle_tier(tot_prob, tot_edge_pct)

        # Evidence / Key Stats Comparison (OddsSphere style + PORPAGATU core)
        def adv(av: float, hv: float, lower_better: bool = False, tol: float = 0.2) -> str:
            diff = (av - hv) if lower_better else (hv - av)
            if abs(diff) <= tol:
                return "even"
            return "home" if diff > 0 else "away"

        evidence = [
            {
                "label": "Starting 5 PORPAGATU",
                "awayDisplay": f"{a_lu['s5_porpag']:.2f}",
                "homeDisplay": f"{h_lu['s5_porpag']:.2f}",
                "advantage": adv(a_lu["s5_porpag"], h_lu["s5_porpag"], tol=0.35),
                "isCore": True,
            },
            {
                "label": "Top-8 Rotation PORPAGATU",
                "awayDisplay": f"{a_lu['top8_porpag']:.2f}",
                "homeDisplay": f"{h_lu['top8_porpag']:.2f}",
                "advantage": adv(a_lu["top8_porpag"], h_lu["top8_porpag"], tol=0.45),
                "isCore": True,
            },
            {
                "label": "Lineup D-PORPAGATU",
                "awayDisplay": f"{a_lu['dporpag']:.2f}",
                "homeDisplay": f"{h_lu['dporpag']:.2f}",
                "advantage": adv(a_lu["dporpag"], h_lu["dporpag"], tol=0.25),
                "isCore": True,
            },
            {
                "label": "Adj. Efficiency Margin",
                "awayDisplay": f"{(a_eff[0] - a_eff[1]):+.1f}",
                "homeDisplay": f"{(h_eff[0] - h_eff[1]):+.1f}",
                "advantage": adv(a_eff[0] - a_eff[1], h_eff[0] - h_eff[1], tol=0.8),
                "isCore": True,
            },
            {
                "label": "Adj. Offense / Defense",
                "awayDisplay": f"{a_eff[0]:.1f} / {a_eff[1]:.1f}",
                "homeDisplay": f"{h_eff[0]:.1f} / {h_eff[1]:.1f}",
                "advantage": adv(a_eff[0] - a_eff[1], h_eff[0] - h_eff[1], tol=0.8),
                "isCore": False,
            },
            {
                "label": "Effective FG% (eFG%)",
                "awayDisplay": f"{a_st['efg_off']:.1f}%",
                "homeDisplay": f"{h_st['efg_off']:.1f}%",
                "advantage": adv(a_st["efg_off"], h_st["efg_off"], tol=0.6),
                "isCore": False,
            },
            {
                "label": "Turnover Rate (TOV%)",
                "awayDisplay": f"{a_st['tov_off']:.1f}%",
                "homeDisplay": f"{h_st['tov_off']:.1f}%",
                "advantage": adv(a_st["tov_off"], h_st["tov_off"], lower_better=True, tol=0.5),
                "isCore": False,
            },
            {
                "label": "Off. Rebound % (ORB%)",
                "awayDisplay": f"{a_st['orb_off']:.1f}%",
                "homeDisplay": f"{h_st['orb_off']:.1f}%",
                "advantage": adv(a_st["orb_off"], h_st["orb_off"], tol=0.8),
                "isCore": False,
            },
            {
                "label": "Adjusted Tempo (Poss/40)",
                "awayDisplay": f"{a_eff[2]:.1f}",
                "homeDisplay": f"{h_eff[2]:.1f}",
                "advantage": "even",
                "isCore": False,
            },
            {
                "label": "1st-Half Avg Margin",
                "awayDisplay": f"{a_st['h1_margin']:+.1f}",
                "homeDisplay": f"{h_st['h1_margin']:+.1f}",
                "advantage": adv(a_st["h1_margin"], h_st["h1_margin"], tol=0.6),
                "isCore": False,
            },
        ]

        # Actual outcomes for completed (e.g. yesterday) games
        is_final = g.get("status") == "final" and g.get("homePoints") is not None and g.get("awayPoints") is not None
        actual = None
        if is_final:
            ah = int(g["homePoints"])
            aa = int(g["awayPoints"])
            h_per = g.get("homePeriodPoints") or []
            a_per = g.get("awayPeriodPoints") or []
            has_h1 = len(h_per) >= 2 and len(a_per) >= 2
            ah1 = int(h_per[0]) if has_h1 else None
            aa1 = int(a_per[0]) if has_h1 else None

            ml_hit = (fg_ml_side == "home" and ah > aa) or (fg_ml_side == "away" and aa > ah)
            sp_diff = (ah - aa) + eff_spread
            sp_hit = None if abs(sp_diff) < 1e-6 else ((sp_side == "home" and sp_diff > 0) or (sp_side == "away" and sp_diff < 0))
            tot_diff = (ah + aa) - eff_total
            tot_hit = None if abs(tot_diff) < 1e-6 else ((tot_side == "OVER" and tot_diff > 0) or (tot_side == "UNDER" and tot_diff < 0))

            h1_ml_hit = None
            h1_sp_hit = None
            h1_tot_hit = None
            if ah1 is not None and aa1 is not None:
                if ah1 != aa1:
                    h1_ml_hit = (h1_ml_side == "home" and ah1 > aa1) or (h1_ml_side == "away" and aa1 > ah1)
                h1_sd = (ah1 - aa1) + h1_est_spread
                if abs(h1_sd) > 1e-6:
                    h1_sp_hit = (h1_sp_side == "home" and h1_sd > 0) or (h1_sp_side == "away" and h1_sd < 0)
                h1_td = (ah1 + aa1) - h1_est_total
                if abs(h1_td) > 1e-6:
                    h1_tot_hit = (h1_tot_side == "OVER" and h1_td > 0) or (h1_tot_side == "UNDER" and h1_td < 0)

            actual = {
                "homeScore": ah,
                "awayScore": aa,
                "h1HomeScore": ah1,
                "h1AwayScore": aa1,
                "fgMlHit": ml_hit,
                "fgSpreadHit": sp_hit,
                "fgTotalHit": tot_hit,
                "h1MlHit": h1_ml_hit,
                "h1SpreadHit": h1_sp_hit,
                "h1TotalHit": h1_tot_hit,
            }

        # H2H & Last 10
        h2h_key = (min(hid, aid), max(hid, aid))
        h2h_games = [x for x in h2h_index.get(h2h_key, []) if x["date"] < et_date][:10]
        away_l10 = list(reversed(team_rich_logs.get(aid, [])[-10:]))
        home_l10 = list(reversed(team_rich_logs.get(hid, [])[-10:]))
        away_rec = _format_record_summary(aid, team_rich_logs.get(aid, []), is_home_role=False)
        home_rec = _format_record_summary(hid, team_rich_logs.get(hid, []), is_home_role=True)
        away_rec["adjEmRank"] = (official_ranks.get(aid) or {}).get("rankNet")
        home_rec["adjEmRank"] = (official_ranks.get(hid) or {}).get("rankNet")
        away_rec["apRank"] = a_info.get("apRank")
        home_rec["apRank"] = h_info.get("apRank")

        # Line movement summary text
        move_parts = []
        if open_spread is not None and book_spread is not None and abs(float(open_spread) - float(book_spread)) >= 0.5:
            move_parts.append(f"{h_info['abbreviation']} spread: open {fmt_spread(float(open_spread))} → current {fmt_spread(float(book_spread))}")
        elif has_book_spread:
            move_parts.append(f"{h_info['abbreviation']} spread: {fmt_spread(float(book_spread))} ({provider})")
        if open_total is not None and book_total is not None and abs(float(open_total) - float(book_total)) >= 0.5:
            move_parts.append(f"Total: open {float(open_total):.1f} → current {float(book_total):.1f}")
        elif has_book_total:
            move_parts.append(f"Total: {float(book_total):.1f}")

        # Importance rank for sorting games (ranked / power conference / high-edge matchups first!)
        power_confs = {"SEC", "Big Ten", "Big 12", "ACC", "Big East"}
        rank_boost = (30 if h_info.get("apRank") else 0) + (30 if a_info.get("apRank") else 0)
        conf_boost = (12 if h_info["conference"] in power_confs else 0) + (12 if a_info["conference"] in power_confs else 0)
        line_boost = 15 if has_book_spread else 0
        sort_score = rank_boost + conf_boost + line_boost + max(0.0, best_angle["edgePct"]) * 2.0

        return {
            "gameId": gid,
            "espnId": src_id,
            "date": et_date,
            "startTimeEt": game_et_time(str(g.get("startDate", "")), bool(g.get("startTimeTbd", False))),
            "startDateIso": str(g.get("startDate", "")),
            "status": "final" if is_final else ("live" if espn_ev.get("statusState") == "in" else "scheduled"),
            "neutralSite": bool(g.get("neutralSite", False)),
            "conferenceGame": bool(g.get("conferenceGame", False)),
            "venue": g.get("venue") or espn_ev.get("venue") or "",
            "provider": provider,
            "hasBookOdds": bool(has_book_spread or has_book_total or has_book_ml),
            "sortScore": round(sort_score, 2),
            "awayTeam": {
                "id": aid,
                "abbrev": a_info["abbreviation"],
                "name": a_info["school"],
                "displayName": a_info["displayName"],
                "conference": a_info["conference"],
                "logo": a_info["logo"],
                "color": a_info["color"],
                "apRank": a_info.get("apRank"),
                "adjEmRank": away_rec["adjEmRank"],
                "adjO": round(a_eff[0], 1),
                "adjD": round(a_eff[1], 1),
                "adjEM": round(a_eff[0] - a_eff[1], 1),
                "tempo": round(a_eff[2], 1),
                "restDays": int(a_st["rest_days"]),
                "isB2B": bool(a_st["is_b2b"] >= 1.0),
                "s5Porpag": round(a_lu["s5_porpag"], 2),
                "top8Porpag": round(a_lu["top8_porpag"], 2),
                "dPorpag": round(a_lu["dporpag"], 2),
                "missingPorpag": round(a_lu["missing_porpag"], 2),
                "record": away_rec,
            },
            "homeTeam": {
                "id": hid,
                "abbrev": h_info["abbreviation"],
                "name": h_info["school"],
                "displayName": h_info["displayName"],
                "conference": h_info["conference"],
                "logo": h_info["logo"],
                "color": h_info["color"],
                "apRank": h_info.get("apRank"),
                "adjEmRank": home_rec["adjEmRank"],
                "adjO": round(h_eff[0], 1),
                "adjD": round(h_eff[1], 1),
                "adjEM": round(h_eff[0] - h_eff[1], 1),
                "tempo": round(h_eff[2], 1),
                "restDays": int(h_st["rest_days"]),
                "isB2B": bool(h_st["is_b2b"] >= 1.0),
                "s5Porpag": round(h_lu["s5_porpag"], 2),
                "top8Porpag": round(h_lu["top8_porpag"], 2),
                "dPorpag": round(h_lu["dporpag"], 2),
                "missingPorpag": round(h_lu["missing_porpag"], 2),
                "record": home_rec,
            },
            "fullGame": {
                "projAwayScore": fg_away_score,
                "projHomeScore": fg_home_score,
                "projMargin": round(fg_proj_margin, 1),
                "projTotal": round(fg_proj_total, 1),
                "moneyline": {
                    "pickSide": fg_ml_side,
                    "pickTeam": fg_ml_team,
                    "pickLabel": f"{fg_ml_team} ML",
                    "homeWinProb": round(fg_home_win_p * 100.0, 1),
                    "awayWinProb": round((1.0 - fg_home_win_p) * 100.0, 1),
                    "pickProb": round(fg_ml_prob * 100.0, 1),
                    "marketProb": round(fg_ml_mkt_p * 100.0, 1),
                    "homeOdds": int(home_ml) if home_ml is not None else None,
                    "awayOdds": int(away_ml) if away_ml is not None else None,
                    "pickOdds": fg_ml_book_odds if fg_ml_book_odds is not None else prob_to_american(fg_ml_prob),
                    "edgePct": round(fg_ml_edge, 1),
                    "tier": ml_tier,
                    "confidence": ml_conf,
                    "grade": ml_grade,
                    "units": ml_units,
                },
                "spread": {
                    "pickSide": sp_side,
                    "pickTeam": sp_team,
                    "pickLabel": f"{sp_team} {fmt_spread(sp_line_for_pick)}",
                    "bookHomeSpread": round(float(book_spread), 1) if has_book_spread else None,
                    "openHomeSpread": round(float(open_spread), 1) if open_spread is not None else None,
                    "evalSpread": round(eff_spread, 1),
                    "pickLine": round(sp_line_for_pick, 1),
                    "pickProb": round(sp_prob * 100.0, 1),
                    "edgePts": round(sp_edge_pts, 1),
                    "edgePct": round(sp_edge_pct, 1),
                    "tier": sp_tier,
                    "confidence": sp_conf,
                    "grade": sp_grade,
                    "units": sp_units,
                },
                "total": {
                    "pickSide": tot_side,
                    "pickLabel": f"{tot_side.title()} {eff_total:.1f}",
                    "bookTotal": round(float(book_total), 1) if has_book_total else None,
                    "openTotal": round(float(open_total), 1) if open_total is not None else None,
                    "evalTotal": round(eff_total, 1),
                    "pickProb": round(tot_prob * 100.0, 1),
                    "edgePts": round(tot_edge_pts, 1),
                    "edgePct": round(tot_edge_pct, 1),
                    "tier": tot_tier,
                    "confidence": tot_conf,
                    "grade": tot_grade,
                    "units": tot_units,
                },
            },
            "firstHalf": {
                "projAwayScore": h1_away_score,
                "projHomeScore": h1_home_score,
                "projMargin": round(h1_proj_margin, 1),
                "projTotal": round(h1_proj_total, 1),
                "moneyline": {
                    "pickSide": h1_ml_side,
                    "pickTeam": h1_ml_team,
                    "pickLabel": f"{h1_ml_team} 1H ML",
                    "homeWinProb": round(h1_home_win_p * 100.0, 1),
                    "awayWinProb": round((1.0 - h1_home_win_p) * 100.0, 1),
                    "pickProb": round(h1_ml_prob * 100.0, 1),
                    "marketProb": round(h1_ml_mkt_p * 100.0, 1),
                    "pickOdds": prob_to_american(h1_ml_mkt_p),
                    "edgePct": round(h1_ml_edge, 1),
                    "tier": angle_tier(h1_ml_prob, h1_ml_edge),
                },
                "spread": {
                    "pickSide": h1_sp_side,
                    "pickTeam": h1_sp_team,
                    "pickLabel": f"{h1_sp_team} 1H {fmt_spread(h1_sp_line_pick)}",
                    "estHomeSpread": round(h1_est_spread, 1),
                    "pickLine": round(h1_sp_line_pick, 1),
                    "pickProb": round(h1_sp_prob * 100.0, 1),
                    "edgePts": round(h1_sp_edge_pts, 1),
                    "edgePct": round(h1_sp_edge_pct, 1),
                    "tier": angle_tier(h1_sp_prob, h1_sp_edge_pct),
                },
                "total": {
                    "pickSide": h1_tot_side,
                    "pickLabel": f"1H {h1_tot_side.title()} {h1_est_total:.1f}",
                    "estTotal": round(h1_est_total, 1),
                    "pickProb": round(h1_tot_prob * 100.0, 1),
                    "edgePts": round(h1_tot_edge_pts, 1),
                    "edgePct": round(h1_tot_edge_pct, 1),
                    "tier": angle_tier(h1_tot_prob, h1_tot_edge_pct),
                },
            },
            "bestAngle": best_angle,
            "lineMovementText": " · ".join(move_parts) if move_parts else "Model projection line (sportsbook odds pending)",
            "evidenceStats": evidence,
            "lineups": {
                "away": h_lineup_cards if False else a_lineup_cards,
                "home": h_lineup_cards,
                "awayMissing": a_missing,
                "homeMissing": h_missing,
            },
            "awayLast10": away_l10,
            "homeLast10": home_l10,
            "h2h": h2h_games,
            "actual": actual,
        }

    # 1) Score yesterday's games strictly pre-game, then ingest yesterday's results!
    yday_games = [g for g in games if game_et_date(str(g.get("startDate", ""))) == yesterday_et]
    slate_scored: list[dict] = []
    for g in yday_games:
        card = score_game(g)
        if card:
            slate_scored.append(card)

    for g in yday_and_after:
        ingest_completed_game(g)
    eff_solver._solve(n_iter=10)

    # 2) Score today, tomorrow, and day+2 games using freshest 2026-27 YTD state!
    future_dates = set(slate_dates[1:])
    upcoming_games = [g for g in games if game_et_date(str(g.get("startDate", ""))) in future_dates]
    for g in upcoming_games:
        card = score_game(g)
        if card:
            slate_scored.append(card)

    # Sort each day's games by importance (ranked/power/best edges first), then start time
    slate_scored.sort(key=lambda x: (x["date"], -x["sortScore"], x["startDateIso"]))

    # Summarize counts by date
    date_tabs = []
    for d in slate_dates:
        dg = [x for x in slate_scored if x["date"] == d]
        dt_obj = datetime.strptime(d, "%Y-%m-%d")
        if d == yesterday_et:
            ml_w = sum(1 for x in dg if x["actual"] and x["actual"]["fgMlHit"] is True)
            ml_l = sum(1 for x in dg if x["actual"] and x["actual"]["fgMlHit"] is False)
            lbl = f"Yesterday ({ml_w}-{ml_l} ML) · {dt_obj.strftime('%a, %b %-d')}"
        elif d == today_et:
            lbl = f"Today · {dt_obj.strftime('%a, %b %-d')}"
        else:
            lbl = dt_obj.strftime("%a, %b %-d")
        date_tabs.append({"date": d, "label": lbl, "count": len(dg), "isToday": d == today_et, "isYesterday": d == yesterday_et})

    predictions_payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "season": "2026-27",
        "todayDate": today_et,
        "yesterdayDate": yesterday_et,
        "dates": date_tabs,
        "games": slate_scored,
    }
    with open(WEB_DATA_DIR / "predictions.json", "w", encoding="utf-8") as f:
        json.dump(predictions_payload, f, separators=(",", ":"))

    # Build Snapshot payload from backtest 2026-27 YTD + yesterday graded results
    bt = _load_json(WEB_DATA_DIR / "backtest.json") or {}
    bt_markets = bt.get("markets") or {}

    def season_27(mkey: str) -> dict:
        m = bt_markets.get(mkey) or {}
        by_s = m.get("bySeason") or []
        return next((x for x in by_s if x.get("season") == "2026-27"), by_s[-1] if by_s else {})

    s27_ml = season_27("fg_ml")
    s27_sp = season_27("fg_spread")
    s27_tot = season_27("fg_total")
    s27_h1_ml = season_27("h1_ml")
    s27_h1_sp = season_27("h1_spread")
    s27_h1_tot = season_27("h1_total")

    y_cards = [x for x in slate_scored if x["date"] == yesterday_et and x["actual"]]
    def tally(flag_key: str) -> dict:
        w = sum(1 for x in y_cards if x["actual"].get(flag_key) is True)
        l = sum(1 for x in y_cards if x["actual"].get(flag_key) is False)
        n = w + l
        return {"wins": w, "losses": l, "winPct": round(100.0 * w / n, 1) if n else 0.0}

    snapshot_payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "season": "2026-27",
        "yesterdayDate": yesterday_et,
        "yesterday": {
            "games": len(y_cards),
            "fgMl": tally("fgMlHit"),
            "fgSpread": tally("fgSpreadHit"),
            "fgTotal": tally("fgTotalHit"),
            "h1Ml": tally("h1MlHit"),
            "h1Spread": tally("h1SpreadHit"),
            "h1Total": tally("h1TotalHit"),
        },
        "seasonYtd": {
            "fgMl": s27_ml,
            "fgSpread": s27_sp,
            "fgTotal": s27_tot,
            "h1Ml": s27_h1_ml,
            "h1Spread": s27_h1_sp,
            "h1Total": s27_h1_tot,
        },
    }
    with open(WEB_DATA_DIR / "snapshot.json", "w", encoding="utf-8") as f:
        json.dump(snapshot_payload, f, indent=2)

    print(
        f"Generated {len(slate_scored)} CBB games across {len(date_tabs)} days "
        f"(Today: {sum(1 for x in slate_scored if x['date'] == today_et)}, Yesterday: {len(y_cards)}) -> {WEB_DATA_DIR / 'predictions.json'}",
        flush=True,
    )


if __name__ == "__main__":
    build_predictions()
