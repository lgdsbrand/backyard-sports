"""
Production model training (Moneyline + Over/Under Totals), live ESPN DraftKings odds
integration, B2B-aware goalie projection, 4-day schedule (Yesterday outcomes + Today +
2 days ahead), matchup details (Last 10, H2H, ATS & O/U betting splits), Snapshot records,
and 32-team power rankings export for NHLML.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests

from backtest_and_select import (
    _make_lgbm,
    _make_logreg,
    _make_totals_lgbm,
    _make_totals_ridge,
    totals_line_probs,
)
from espn_odds import american_to_implied_prob, fetch_season_and_upcoming_odds
from fetch_data import CURRENT_SEASON_START, HEADERS, RAW_DIR, ROOT_DIR, normalize_team
from features import (
    BTTS2_FEATURE_COLS,
    FEATURE_COLS,
    FEATURE_META,
    TOTAL_FEATURE_COLS,
    _franchise_key,
    extract_live_matchup_features,
)
from goalie_features import project_upcoming_starter

OUTPUT_DIR = ROOT_DIR / "data" / "nhl" / "outputs"
WEB_DATA_DIR = ROOT_DIR / "web" / "public" / "data" / "nhl"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)

# Default Suggested Plays rules (also customizable live in the UI!)
DEFAULT_RULES = {
    "minConfidence": 68,
    "minEdge": 2.5,
    "minOdds": -220,
    "maxOdds": 165,
}


def _prob_to_american_odds(prob: float) -> str:
    p = float(np.clip(prob, 0.02, 0.98))
    if p >= 0.5:
        odds = -round((p / (1.0 - p)) * 100.0)
        return f"{odds}"
    odds = round(((1.0 - p) / p) * 100.0)
    return f"+{odds}"


def _format_american(odds: int | None) -> str:
    if odds is None:
        return "—"
    return f"+{odds}" if odds > 0 else f"{odds}"


def _profit_for_unit_bet(odds: int | None, won: bool, units: float = 1.0) -> float:
    """Standard flat-risk grading: risk `units`, win `units * decimal_profit`."""
    if not won:
        return -units
    o = odds if (odds is not None and odds != 0) else -110
    if o > 0:
        return units * (o / 100.0)
    return units * (100.0 / (-o))


def _confidence_tier(conf_pct: float) -> str:
    if conf_pct >= 65.0:
        return "High Conviction"
    if conf_pct >= 60.0:
        return "Strong"
    if conf_pct >= 55.0:
        return "Lean"
    return "Toss-Up"


def _grade_from_score(score: int) -> str:
    if score >= 85:
        return "A+"
    if score >= 78:
        return "A"
    if score >= 72:
        return "A-"
    if score >= 66:
        return "B+"
    if score >= 60:
        return "B"
    if score >= 54:
        return "B-"
    if score >= 48:
        return "C+"
    return "C"


def _compute_ml_rating_and_units(
    pick_prob: float,
    sub_probs: list[float],
    edge_pct: float | None,
) -> tuple[int, str, float]:
    """
    Compute 0-100 Confidence Score, Letter Grade, and Recommended Units (0.5u - 2.5u)
    combining win probability strength, sub-model agreement, and Vegas edge.
    """
    prob_strength = float(np.clip((pick_prob - 0.50) / 0.24, 0.0, 1.0))
    spread_std = float(np.std(sub_probs)) if sub_probs else 0.03
    agreement = 1.0 - float(np.clip(spread_std / 0.08, 0.0, 1.0))
    edge_val = edge_pct if edge_pct is not None else 0.0
    edge_bonus = float(np.clip(edge_val / 10.0, -0.15, 0.35))

    score = int(round(np.clip(40.0 + 42.0 * prob_strength + 10.0 * agreement + 18.0 * edge_bonus, 35.0, 98.0)))
    grade = _grade_from_score(score)

    if score >= 80 and edge_val >= 4.0:
        units = 2.5
    elif score >= 72 and edge_val >= 2.5:
        units = 2.0
    elif score >= 65 and edge_val >= 1.5:
        units = 1.5
    elif score >= 58:
        units = 1.0
    else:
        units = 0.5
    return score, grade, units


def _compute_ou_rating_and_units(
    ou_pick_prob: float,
    ou_edge_pct: float | None,
    proj_diff_from_line: float,
) -> tuple[int, str, float]:
    prob_strength = float(np.clip((ou_pick_prob - 0.50) / 0.16, 0.0, 1.0))
    line_gap = float(np.clip(abs(proj_diff_from_line) / 0.9, 0.0, 1.0))
    edge_val = ou_edge_pct if ou_edge_pct is not None else 0.0
    edge_bonus = float(np.clip(edge_val / 9.0, -0.15, 0.35))

    score = int(round(np.clip(42.0 + 34.0 * prob_strength + 12.0 * line_gap + 18.0 * edge_bonus, 35.0, 96.0)))
    grade = _grade_from_score(score)

    if score >= 78 and edge_val >= 4.5:
        units = 2.0
    elif score >= 68 and edge_val >= 2.5:
        units = 1.5
    elif score >= 58:
        units = 1.0
    else:
        units = 0.5
    return score, grade, units


def _is_suggested_play(
    conf_score: int,
    edge_pct: float | None,
    odds: int | None,
    rules: dict[str, Any] = DEFAULT_RULES,
) -> bool:
    if edge_pct is None or odds is None:
        return False
    if conf_score < rules["minConfidence"]:
        return False
    if edge_pct < rules["minEdge"]:
        return False
    if odds < rules["minOdds"] or odds > rules["maxOdds"]:
        return False
    return True


def _fetch_game_landing(game_id: int) -> dict[str, Any]:
    url = f"https://api-web.nhle.com/v1/gamecenter/{game_id}/landing"
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        r.raise_for_status()
        return r.json()
    except Exception:
        return {}


def _load_standings_map() -> dict[str, dict[str, Any]]:
    path = RAW_DIR / "nhl_standings.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text())
    out: dict[str, dict[str, Any]] = {}
    for row in raw.get("standings", []):
        abbrev = normalize_team((row.get("teamAbbrev") or {}).get("default", ""))
        if not abbrev:
            continue
        out[abbrev] = {
            "teamAbbrev": abbrev,
            "teamName": (row.get("teamName") or {}).get("default", abbrev),
            "teamCommonName": (row.get("teamCommonName") or {}).get("default", abbrev),
            "teamLogo": row.get("teamLogo", f"https://assets.nhle.com/logos/nhl/svg/{abbrev}_light.svg"),
            "conference": row.get("conferenceName", ""),
            "division": row.get("divisionName", ""),
            "gamesPlayed": int(row.get("gamesPlayed", 0)),
            "wins": int(row.get("wins", 0)),
            "losses": int(row.get("losses", 0)),
            "otLosses": int(row.get("otLosses", 0)),
            "points": int(row.get("points", 0)),
            "pointPctg": round(float(row.get("pointPctg", 0.5)) * 100.0, 1),
            "goalDifferential": int(row.get("goalDifferential", 0)),
            "goalFor": int(row.get("goalFor", 0)),
            "goalAgainst": int(row.get("goalAgainst", 0)),
            "record": f"{row.get('wins', 0)}-{row.get('losses', 0)}-{row.get('otLosses', 0)}",
            "homeRecord": f"{row.get('homeWins', 0)}-{row.get('homeLosses', 0)}-{row.get('homeOtLosses', 0)}",
            "roadRecord": f"{row.get('roadWins', 0)}-{row.get('roadLosses', 0)}-{row.get('roadOtLosses', 0)}",
            "l10Record": f"{row.get('l10Wins', 0)}-{row.get('l10Losses', 0)}-{row.get('l10OtLosses', 0)}",
            "streak": f"{row.get('streakCode', '')}{row.get('streakCount', '')}",
        }
    return out


def _build_team_betting_splits_and_last10(
    oof_2026: list[dict[str, Any]],
    odds_map: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """
    Compute 2026-27 YTD ATS, O/U, and BTTS 2+ betting splits and rich Last-10 game logs
    (including HSOG/ASOG, HPP/APP, closing DK ML & O/U) for every NHL team.
    """
    per_team_games: dict[str, list[dict[str, Any]]] = {}

    for g in sorted(oof_2026, key=lambda x: (x["date"], x["gameId"])):
        key = f"{g['date']}|{g['awayTeam']}|{g['homeTeam']}"
        od = odds_map.get(key)
        home_spread = od["homeSpread"] if (od and od.get("homeSpread") is not None) else -1.5
        ou_line = od["overUnder"] if (od and od.get("overUnder") is not None) else 6.0

        tot = g["totalGoals"]
        if tot > ou_line:
            ou_res = "O"
            ou_disp = f"o{ou_line}"
        elif tot < ou_line:
            ou_res = "U"
            ou_disp = f"u{ou_line}"
        else:
            ou_res = "P"
            ou_disp = f"p{ou_line}"

        winner = g["homeTeam"] if g["homeWin"] == 1 else g["awayTeam"]
        ml_disp = "—"
        if od:
            win_ml = od["homeML"] if g["homeWin"] == 1 else od["awayML"]
            if win_ml is not None:
                ml_disp = f"{winner} {_format_american(win_ml)}"

        margin_h = g["homeGoals"] - g["awayGoals"]
        home_ats = "W" if (margin_h + home_spread) > 0 else "L"
        away_spread = -home_spread
        away_ats = "W" if ((-margin_h) + away_spread) > 0 else "L"
        btts2_hit = bool(g["homeGoals"] >= 2 and g["awayGoals"] >= 2)

        common = {
            "gameId": g["gameId"],
            "date": g["date"],
            "homeTeam": g["homeTeam"],
            "awayTeam": g["awayTeam"],
            "homeGoals": g["homeGoals"],
            "awayGoals": g["awayGoals"],
            "winner": winner,
            "winnerLogo": f"https://assets.nhle.com/logos/nhl/svg/{winner}_light.svg",
            "totalGoals": tot,
            "btts2Hit": btts2_hit,
            "ouLine": ou_line,
            "ouResult": ou_res,
            "ouDisplay": ou_disp,
            "mlDisplay": ml_disp,
            "hsog": g.get("homeSog", 0),
            "asog": g.get("awaySog", 0),
            "hpp": g.get("homePp", "0-0"),
            "app": g.get("awayPp", "0-0"),
        }

        per_team_games.setdefault(g["homeTeam"], []).append(
            {
                **common,
                "opponent": g["awayTeam"],
                "isHome": True,
                "teamGoals": g["homeGoals"],
                "oppGoals": g["awayGoals"],
                "won": bool(g["homeWin"] == 1),
                "spread": home_spread,
                "atsResult": home_ats,
                "goalieName": g["homeGoalie"],
                "goalieBackup": g["homeGoalieBackup"],
            }
        )
        per_team_games.setdefault(g["awayTeam"], []).append(
            {
                **common,
                "opponent": g["homeTeam"],
                "isHome": False,
                "teamGoals": g["awayGoals"],
                "oppGoals": g["homeGoals"],
                "won": bool(g["homeWin"] == 0),
                "spread": away_spread,
                "atsResult": away_ats,
                "goalieName": g["awayGoalie"],
                "goalieBackup": g["awayGoalieBackup"],
            }
        )

    def _fmt_ats(lst: list[dict[str, Any]]) -> str:
        w = sum(1 for x in lst if x["atsResult"] == "W")
        l = sum(1 for x in lst if x["atsResult"] == "L")
        return f"{w}-{l}"

    def _fmt_ou(lst: list[dict[str, Any]]) -> str:
        o = sum(1 for x in lst if x["ouResult"] == "O")
        u = sum(1 for x in lst if x["ouResult"] == "U")
        p = sum(1 for x in lst if x["ouResult"] == "P")
        return f"{o}-{u}-{p}" if p > 0 else f"{o}-{u}"

    splits_map: dict[str, dict[str, Any]] = {}
    last10_map: dict[str, list[dict[str, Any]]] = {}

    for team, glist in per_team_games.items():
        home_g = [x for x in glist if x["isHome"]]
        away_g = [x for x in glist if not x["isHome"]]
        l10 = glist[-10:]
        n10 = max(len(l10), 1)
        avg_tot = round(float(np.mean([x["totalGoals"] for x in glist])), 2) if glist else 6.0
        avg_gf = round(float(np.mean([x["teamGoals"] for x in glist])), 2) if glist else 3.0
        avg_ga = round(float(np.mean([x["oppGoals"] for x in glist])), 2) if glist else 3.0

        scored2_l10 = sum(1 for x in l10 if x["teamGoals"] >= 2)
        allowed2_l10 = sum(1 for x in l10 if x["oppGoals"] >= 2)
        btts2_l10 = sum(1 for x in l10 if x["btts2Hit"])

        splits_map[team] = {
            "atsOverall": _fmt_ats(glist),
            "atsHome": _fmt_ats(home_g),
            "atsAway": _fmt_ats(away_g),
            "atsL10": _fmt_ats(l10),
            "ouOverall": _fmt_ou(glist),
            "ouHome": _fmt_ou(home_g),
            "ouAway": _fmt_ou(away_g),
            "ouL10": _fmt_ou(l10),
            "avgTotalGoals": avg_tot,
            "avgGF": avg_gf,
            "avgGA": avg_ga,
            "scored2L10": scored2_l10,
            "allowed2L10": allowed2_l10,
            "btts2L10": btts2_l10,
            "l10Games": len(l10),
            "scored2L10Pct": round((scored2_l10 / n10) * 100.0, 0),
            "btts2L10Pct": round((btts2_l10 / n10) * 100.0, 0),
        }
        last10_map[team] = list(reversed(l10))

    return splits_map, last10_map


def _build_h2h_lookup(
    df: pd.DataFrame,
    odds_map: dict[str, dict[str, Any]],
) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Index all historical games (2019-2026) by sorted franchise pair for fast Last-10 H2H lookup."""
    h2h: dict[tuple[str, str], list[dict[str, Any]]] = {}
    ordered = df.sort_values(["gameDate_dt", "gameId"], ascending=[False, False])
    for row in ordered.itertuples(index=False):
        ht = str(row.home_team)
        at = str(row.away_team)
        fk_pair = tuple(sorted((_franchise_key(ht), _franchise_key(at))))
        bucket = h2h.setdefault(fk_pair, [])
        if len(bucket) >= 10:
            continue
        winner = ht if int(row.home_win) == 1 else at
        d_str = str(row.game_date)
        od = odds_map.get(f"{d_str}|{at}|{ht}")
        ou_line = od["overUnder"] if (od and od.get("overUnder") is not None) else 6.0
        tot = int(row.total_goals)
        ou_disp = f"o{ou_line}" if tot > ou_line else (f"u{ou_line}" if tot < ou_line else f"p{ou_line}")
        ml_disp = "—"
        if od:
            win_ml = od["homeML"] if int(row.home_win) == 1 else od["awayML"]
            if win_ml is not None:
                ml_disp = f"{winner} {_format_american(win_ml)}"

        bucket.append(
            {
                "gameId": int(row.gameId),
                "date": d_str,
                "awayTeam": at,
                "homeTeam": ht,
                "awayGoals": int(row.away_goals),
                "homeGoals": int(row.home_goals),
                "totalGoals": tot,
                "btts2Hit": bool(int(row.home_goals) >= 2 and int(row.away_goals) >= 2),
                "winner": winner,
                "winnerLogo": f"https://assets.nhle.com/logos/nhl/svg/{winner}_light.svg",
                "mlDisplay": ml_disp,
                "ouDisplay": ou_disp,
                "ouLine": ou_line,
                "hsog": int(row.home_sog),
                "asog": int(row.away_sog),
                "hpp": f"{int(row.home_pp_goals)}-{int(row.home_pp_opp)}",
                "app": f"{int(row.away_pp_goals)}-{int(row.away_pp_opp)}",
                "awayGoalie": str(row.goalie_name_a),
                "homeGoalie": str(row.goalie_name_h),
            }
        )
    return h2h


def _summarize_h2h(games_h2h: list[dict[str, Any]], away_team: str, home_team: str) -> dict[str, Any]:
    if not games_h2h:
        return {
            "games": 0,
            "awayWins": 0,
            "homeWins": 0,
            "avgTotal": 6.0,
            "overs6": 0,
            "unders6": 0,
            "pushes6": 0,
            "btts2Hits": 0,
        }
    away_fk = _franchise_key(away_team)
    home_fk = _franchise_key(home_team)
    away_wins = sum(1 for g in games_h2h if _franchise_key(g["winner"]) == away_fk)
    home_wins = sum(1 for g in games_h2h if _franchise_key(g["winner"]) == home_fk)
    avg_tot = round(float(np.mean([g["totalGoals"] for g in games_h2h])), 2)
    overs6 = sum(1 for g in games_h2h if g["ouDisplay"].startswith("o"))
    unders6 = sum(1 for g in games_h2h if g["ouDisplay"].startswith("u"))
    pushes6 = sum(1 for g in games_h2h if g["ouDisplay"].startswith("p"))
    btts2_hits = sum(1 for g in games_h2h if g.get("btts2Hit"))
    return {
        "games": len(games_h2h),
        "awayWins": away_wins,
        "homeWins": home_wins,
        "avgTotal": avg_tot,
        "overs6": overs6,
        "unders6": unders6,
        "pushes6": pushes6,
        "btts2Hits": btts2_hits,
    }


def _build_snapshot_and_graded_2026(
    oof_2026: list[dict[str, Any]],
    odds_map: dict[str, dict[str, Any]],
    totals_residuals: list[float] | None,
    now_iso: str,
) -> tuple[dict[str, Any], dict[int, dict[str, Any]]]:
    """
    Grade every 2026-27 completed game out-of-sample against real DraftKings closing lines
    for Moneyline, Over/Under, and Suggested Plays to power the Snapshot tab and Yesterday's outcomes.
    """
    graded_by_id: dict[int, dict[str, Any]] = {}

    ml_w = ml_l = 0
    ml_units = 0.0
    ml_fav_w = ml_fav_l = 0
    ml_fav_u = 0.0
    ml_dog_w = ml_dog_l = 0
    ml_dog_u = 0.0

    ou_w = ou_l = ou_p = 0
    ou_units = 0.0
    over_w = over_l = over_p = 0
    over_u = 0.0
    under_w = under_l = under_p = 0
    under_u = 0.0

    sug_w = sug_l = sug_p = 0
    sug_units = 0.0
    sug_risked = 0.0
    sug_ml_w = sug_ml_l = 0
    sug_ml_u = 0.0
    sug_ml_risk = 0.0
    sug_ou_w = sug_ou_l = sug_ou_p = 0
    sug_ou_u = 0.0
    sug_ou_risk = 0.0

    daily_deltas: dict[str, dict[str, float]] = {}
    suggested_ledger: list[dict[str, Any]] = []

    ordered = sorted(oof_2026, key=lambda x: (x["date"], x["gameId"]))

    for g in ordered:
        key = f"{g['date']}|{g['awayTeam']}|{g['homeTeam']}"
        od = odds_map.get(key)

        p_home = float(g["homeWinProb"])
        p_away = 1.0 - p_home
        pick_home = p_home >= 0.5
        pred_winner = g["homeTeam"] if pick_home else g["awayTeam"]
        pick_prob = p_home if pick_home else p_away
        ml_hit = bool((pick_home and g["homeWin"] == 1) or ((not pick_home) and g["homeWin"] == 0))

        # Determine ML odds & edge vs Vegas
        pick_ml_odds: int | None = None
        ml_edge: float | None = None
        if od and od.get("homeML") is not None and od.get("awayML") is not None:
            pick_ml_odds = od["homeML"] if pick_home else od["awayML"]
            vegas_novig = (od["homeNoVigProb"] if pick_home else od["awayNoVigProb"])
            if vegas_novig is not None:
                ml_edge = round((pick_prob * 100.0) - vegas_novig, 1)

        ml_score, ml_grade, ml_rec_units = _compute_ml_rating_and_units(
            pick_prob,
            [g["lrSelProb"], g["lrAllProb"], g["lgbProb"]],
            ml_edge,
        )

        # Totals O/U grading vs real DraftKings closing line (fallback 6.0 only if missing)
        proj_tot = float(g["projectedTotal"])
        ou_line = od["overUnder"] if (od and od.get("overUnder") is not None) else 6.0
        t_probs = totals_line_probs(proj_tot, ou_line, totals_residuals)
        pick_over = t_probs["overProb"] >= 0.5
        ou_pick_side = "OVER" if pick_over else "UNDER"
        ou_pick_prob = t_probs["overProb"] if pick_over else t_probs["underProb"]

        ou_odds = (od["overOdds"] if pick_over else od["underOdds"]) if od else -110
        ou_novig = (od["overNoVigProb"] if pick_over else od["underNoVigProb"]) if od else 50.0
        ou_edge = round((ou_pick_prob * 100.0) - (ou_novig or 50.0), 1) if od and od.get("overUnder") is not None else None
        ou_score, ou_grade, ou_rec_units = _compute_ou_rating_and_units(
            ou_pick_prob, ou_edge, proj_tot - ou_line
        )

        tot_actual = int(g["totalGoals"])
        if tot_actual == ou_line:
            ou_res = "PUSH"
            ou_u_delta = 0.0
        elif (pick_over and tot_actual > ou_line) or ((not pick_over) and tot_actual < ou_line):
            ou_res = "HIT"
            ou_u_delta = _profit_for_unit_bet(ou_odds, True, 1.0)
        else:
            ou_res = "MISS"
            ou_u_delta = -1.0

        ml_u_delta = _profit_for_unit_bet(pick_ml_odds, ml_hit, 1.0) if pick_ml_odds is not None else (0.91 if ml_hit else -1.0)

        # Accumulate ML totals (only real Vegas lines for ROI accuracy, or all games for W-L)
        if ml_hit:
            ml_w += 1
        else:
            ml_l += 1
        ml_units += ml_u_delta

        if pick_ml_odds is not None:
            if pick_ml_odds < 0:
                if ml_hit:
                    ml_fav_w += 1
                else:
                    ml_fav_l += 1
                ml_fav_u += ml_u_delta
            else:
                if ml_hit:
                    ml_dog_w += 1
                else:
                    ml_dog_l += 1
                ml_dog_u += ml_u_delta

        # Accumulate O/U totals (only when real DraftKings total line existed)
        has_dk_ou = bool(od and od.get("overUnder") is not None)
        if has_dk_ou:
            if ou_res == "HIT":
                ou_w += 1
            elif ou_res == "MISS":
                ou_l += 1
            else:
                ou_p += 1
            ou_units += ou_u_delta

            if pick_over:
                if ou_res == "HIT":
                    over_w += 1
                elif ou_res == "MISS":
                    over_l += 1
                else:
                    over_p += 1
                over_u += ou_u_delta
            else:
                if ou_res == "HIT":
                    under_w += 1
                elif ou_res == "MISS":
                    under_l += 1
                else:
                    under_p += 1
                under_u += ou_u_delta

        day_d = daily_deltas.setdefault(g["date"], {"ml": 0.0, "ou": 0.0, "sug": 0.0})
        day_d["ml"] += ml_u_delta
        if has_dk_ou:
            day_d["ou"] += ou_u_delta

        # Check Suggested Plays (both ML and O/U under default rules)
        ml_is_sug = _is_suggested_play(ml_score, ml_edge, pick_ml_odds, DEFAULT_RULES)
        if ml_is_sug:
            u_res = _profit_for_unit_bet(pick_ml_odds, ml_hit, ml_rec_units)
            sug_risked += ml_rec_units
            sug_ml_risk += ml_rec_units
            sug_units += u_res
            sug_ml_u += u_res
            day_d["sug"] += u_res
            if ml_hit:
                sug_w += 1
                sug_ml_w += 1
            else:
                sug_l += 1
                sug_ml_l += 1
            suggested_ledger.append(
                {
                    "gameId": g["gameId"],
                    "date": g["date"],
                    "matchup": f"{g['awayTeam']} @ {g['homeTeam']}",
                    "score": f"{g['awayGoals']}-{g['homeGoals']}",
                    "market": "Moneyline",
                    "play": f"{pred_winner} ML",
                    "odds": _format_american(pick_ml_odds),
                    "modelProb": round(pick_prob * 100.0, 1),
                    "edge": ml_edge,
                    "confidenceScore": ml_score,
                    "grade": ml_grade,
                    "units": ml_rec_units,
                    "result": "WIN" if ml_hit else "LOSS",
                    "netUnits": round(u_res, 2),
                }
            )

        ou_is_sug = has_dk_ou and _is_suggested_play(ou_score, ou_edge, ou_odds, DEFAULT_RULES)
        if ou_is_sug:
            u_res = 0.0 if ou_res == "PUSH" else _profit_for_unit_bet(ou_odds, ou_res == "HIT", ou_rec_units)
            sug_risked += ou_rec_units
            sug_ou_risk += ou_rec_units
            sug_units += u_res
            sug_ou_u += u_res
            day_d["sug"] += u_res
            if ou_res == "HIT":
                sug_w += 1
                sug_ou_w += 1
            elif ou_res == "MISS":
                sug_l += 1
                sug_ou_l += 1
            else:
                sug_p += 1
                sug_ou_p += 1
            suggested_ledger.append(
                {
                    "gameId": g["gameId"],
                    "date": g["date"],
                    "matchup": f"{g['awayTeam']} @ {g['homeTeam']}",
                    "score": f"{g['awayGoals']}-{g['homeGoals']}",
                    "market": "Over/Under",
                    "play": f"{ou_pick_side} {ou_line}",
                    "odds": _format_american(ou_odds),
                    "modelProb": round(ou_pick_prob * 100.0, 1),
                    "edge": ou_edge,
                    "confidenceScore": ou_score,
                    "grade": ou_grade,
                    "units": ou_rec_units,
                    "result": "WIN" if ou_res == "HIT" else ("PUSH" if ou_res == "PUSH" else "LOSS"),
                    "netUnits": round(u_res, 2),
                }
            )

        graded_by_id[g["gameId"]] = {
            "vegas": od,
            "mlHit": ml_hit,
            "mlResult": "HIT" if ml_hit else "MISS",
            "mlUnits": round(ml_u_delta, 2),
            "mlEdge": ml_edge,
            "confidenceScore": ml_score,
            "confidenceGrade": ml_grade,
            "recommendedUnits": ml_rec_units,
            "mlIsSuggested": ml_is_sug,
            "projectedTotal": round(proj_tot, 2),
            "ouLine": ou_line,
            "ouPick": ou_pick_side,
            "overProb": round(t_probs["overProb"] * 100.0, 1),
            "underProb": round(t_probs["underProb"] * 100.0, 1),
            "ouEdge": ou_edge,
            "ouConfidenceScore": ou_score,
            "ouGrade": ou_grade,
            "ouRecommendedUnits": ou_rec_units,
            "ouResult": ou_res,
            "ouUnits": round(ou_u_delta, 2),
            "ouIsSuggested": ou_is_sug,
        }

    # Build cumulative net units curve
    cum_ml = cum_ou = cum_sug = 0.0
    cum_curve: list[dict[str, Any]] = []
    for d in sorted(daily_deltas.keys()):
        cum_ml += daily_deltas[d]["ml"]
        cum_ou += daily_deltas[d]["ou"]
        cum_sug += daily_deltas[d]["sug"]
        cum_curve.append(
            {
                "date": d,
                "mlUnits": round(cum_ml, 2),
                "ouUnits": round(cum_ou, 2),
                "suggestedUnits": round(cum_sug, 2),
            }
        )

    # Yesterday's recap (most recent completed date)
    last_date = ordered[-1]["date"] if ordered else ""
    yest_games = [g for g in ordered if g["date"] == last_date]
    y_ml_w = sum(1 for g in yest_games if graded_by_id[g["gameId"]]["mlHit"])
    y_ml_l = len(yest_games) - y_ml_w
    y_ml_u = sum(graded_by_id[g["gameId"]]["mlUnits"] for g in yest_games)
    y_ou_w = sum(1 for g in yest_games if graded_by_id[g["gameId"]]["ouResult"] == "HIT")
    y_ou_l = sum(1 for g in yest_games if graded_by_id[g["gameId"]]["ouResult"] == "MISS")
    y_ou_p = sum(1 for g in yest_games if graded_by_id[g["gameId"]]["ouResult"] == "PUSH")
    y_ou_u = sum(graded_by_id[g["gameId"]]["ouUnits"] for g in yest_games)
    y_sug = [s for s in suggested_ledger if s["date"] == last_date]
    y_sug_w = sum(1 for s in y_sug if s["result"] == "WIN")
    y_sug_l = sum(1 for s in y_sug if s["result"] == "LOSS")
    y_sug_u = sum(s["netUnits"] for s in y_sug)

    def _mkt_row(name: str, w: int, l: int, p: int, net_u: float, risk_u: float) -> dict[str, Any]:
        dec = max(w + l, 1)
        return {
            "market": name,
            "wins": w,
            "losses": l,
            "pushes": p,
            "winPct": round((w / dec) * 100.0, 1) if (w + l) > 0 else 0.0,
            "netUnits": round(net_u, 2),
            "roiPct": round((net_u / max(risk_u, 1.0)) * 100.0, 1) if risk_u > 0 else 0.0,
        }

    # BTTS 2+ (65%+ probability) YTD hit rate
    btts_65_games = [g for g in ordered if float(g.get("btts2Prob", 0.0)) >= 0.65]
    btts_65_w = sum(1 for g in btts_65_games if g.get("btts2Actual"))
    btts_65_l = len(btts_65_games) - btts_65_w

    snapshot = {
        "generatedAt": now_iso,
        "season": f"{CURRENT_SEASON_START}-{str(CURRENT_SEASON_START + 1)[-2:]}",
        "oddsProvider": "DraftKings (via ESPN)",
        "defaultRules": DEFAULT_RULES,
        "moneyline": _mkt_row("Moneyline (All Games)", ml_w, ml_l, 0, ml_units, float(ml_w + ml_l)),
        "overUnder": _mkt_row("Over/Under (All Games)", ou_w, ou_l, ou_p, ou_units, float(ou_w + ou_l + ou_p)),
        "suggestedPlays": {
            **_mkt_row("Suggested Plays (Combined)", sug_w, sug_l, sug_p, sug_units, sug_risked),
            "totalUnitsRisked": round(sug_risked, 1),
        },
        "btts2HighConf": {
            "wins": btts_65_w,
            "losses": btts_65_l,
            "winPct": round((btts_65_w / max(len(btts_65_games), 1)) * 100.0, 1) if btts_65_games else 0.0,
            "games": len(btts_65_games),
        },
        "yesterdayRecap": {
            "date": last_date,
            "games": len(yest_games),
            "mlWins": y_ml_w,
            "mlLosses": y_ml_l,
            "mlNetUnits": round(y_ml_u, 2),
            "ouWins": y_ou_w,
            "ouLosses": y_ou_l,
            "ouPushes": y_ou_p,
            "ouNetUnits": round(y_ou_u, 2),
            "suggestedWins": y_sug_w,
            "suggestedLosses": y_sug_l,
            "suggestedNetUnits": round(y_sug_u, 2),
        },
        "marketBreakdown": [
            _mkt_row("All Moneyline Picks", ml_w, ml_l, 0, ml_units, float(ml_w + ml_l)),
            _mkt_row("Moneyline Favorites", ml_fav_w, ml_fav_l, 0, ml_fav_u, float(ml_fav_w + ml_fav_l)),
            _mkt_row("Moneyline Underdogs", ml_dog_w, ml_dog_l, 0, ml_dog_u, float(ml_dog_w + ml_dog_l)),
            _mkt_row("All Over/Under Picks", ou_w, ou_l, ou_p, ou_units, float(ou_w + ou_l + ou_p)),
            _mkt_row("Over Picks", over_w, over_l, over_p, over_u, float(over_w + over_l + over_p)),
            _mkt_row("Under Picks", under_w, under_l, under_p, under_u, float(under_w + under_l + under_p)),
            _mkt_row("Suggested ML Plays", sug_ml_w, sug_ml_l, 0, sug_ml_u, sug_ml_risk),
            _mkt_row("Suggested O/U Plays", sug_ou_w, sug_ou_l, sug_ou_p, sug_ou_u, sug_ou_risk),
        ],
        "cumulativeUnitsCurve": cum_curve,
        "recentSuggestedLedger": list(reversed(suggested_ledger))[:45],
    }

    print(
        f"  Snapshot 2026-27 YTD: ML {ml_w}-{ml_l} ({ml_units:+.2f}u) | "
        f"O/U {ou_w}-{ou_l}-{ou_p} ({ou_units:+.2f}u) | "
        f"Suggested {sug_w}-{sug_l}-{sug_p} ({sug_units:+.2f}u) | "
        f"BTTS 2+ (65%+) {btts_65_w}-{btts_65_l} ({snapshot['btts2HighConf']['winPct']}%)"
    )
    return snapshot, graded_by_id


def generate_live_predictions_and_rankings(
    df: pd.DataFrame,
    live_context: dict[str, Any],
    analysis_out: dict[str, Any],
) -> None:
    """Train final production ML + Totals + BTTS 2+ models, fetch DraftKings odds, and export JSONs."""
    selected_features: list[str] = analysis_out["selectedFeatures"]
    best_c_all: float = float(analysis_out["bestCAll56"])
    totals_residuals: list[float] | None = analysis_out.get("totalsResiduals5yr")
    ens_w = analysis_out["ensembleWeights"]
    w_lr_sel = float(ens_w["logreg_selected"])
    w_lr_all = float(ens_w["logreg_all56"])
    w_lgb = float(ens_w["lgbm_selected"])

    print("=== Training Final Production Ensemble (Moneyline + O/U Totals + BTTS 2+) ===")
    y_all = df["home_win"].to_numpy()
    lr_sel = _make_logreg(c_val=0.12)
    lr_sel.fit(df[selected_features].to_numpy(), y_all)

    lr_all = _make_logreg(c_val=best_c_all)
    lr_all.fit(df[FEATURE_COLS].to_numpy(), y_all)

    lgbm_sel = _make_lgbm()
    lgbm_sel.fit(df[selected_features].to_numpy(), y_all)

    # Final O/U Total Goals ensemble
    y_tot = df["total_goals"].to_numpy()
    tot_ridge = _make_totals_ridge()
    tot_ridge.fit(df[TOTAL_FEATURE_COLS].to_numpy(), y_tot)
    tot_lgb = _make_totals_lgbm()
    tot_lgb.fit(df[TOTAL_FEATURE_COLS].to_numpy(), y_tot)

    # Final BTTS 2+ Goals ensemble
    y_btts = df["btts_2plus"].to_numpy()
    btts_lr = _make_logreg(c_val=0.08)
    btts_lr.fit(df[BTTS2_FEATURE_COLS].to_numpy(), y_btts)
    btts_lgb = _make_lgbm()
    btts_lgb.fit(df[BTTS2_FEATURE_COLS].to_numpy(), y_btts)

    sel_scaler = lr_sel.named_steps["scaler"]
    sel_coefs = lr_sel.named_steps["clf"].coef_[0]

    standings_map = _load_standings_map()
    schedule_path = RAW_DIR / "nhl_schedule.json"
    sched = json.loads(schedule_path.read_text()) if schedule_path.exists() else {}

    # Collect Today + Tomorrow + 2 Days Ahead anchored to Eastern Time (America/New_York)
    today_et = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    upcoming_raw: list[tuple[str, dict[str, Any]]] = []
    upcoming_dates_seen: list[str] = []
    for day in sched.get("gameWeek", []):
        date_str = str(day.get("date", ""))
        if date_str and date_str < today_et:
            continue
        day_games = [
            g
            for g in day.get("games", [])
            if int(g.get("gameType", 0)) == 2
            and str(g.get("gameState", "")) in {"FUT", "PRE", "LIVE", "CRIT"}
        ]
        if day_games:
            if date_str not in upcoming_dates_seen:
                if len(upcoming_dates_seen) >= 3:
                    break
                upcoming_dates_seen.append(date_str)
            for g in day_games:
                upcoming_raw.append((date_str, g))

    oof_2026: list[dict[str, Any]] = analysis_out.get("oof2026", [])
    hist_2026_dates = sorted({g["date"] for g in oof_2026})

    # Fetch real ESPN DraftKings odds for ALL 2026-27 completed dates + upcoming 3 days!
    odds_map = fetch_season_and_upcoming_odds(hist_2026_dates, upcoming_dates_seen)

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Build Snapshot + graded 2026-27 map + team betting splits + Last 10 + H2H index
    snapshot_payload, graded_by_id = _build_snapshot_and_graded_2026(oof_2026, odds_map, totals_residuals, now_iso)
    splits_map, last10_map = _build_team_betting_splits_and_last10(oof_2026, odds_map)
    h2h_index = _build_h2h_lookup(df, odds_map)

    print(f"Fetching NHL gamecenter landings for {len(upcoming_raw)} upcoming games...")
    landings: dict[int, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(_fetch_game_landing, int(g["id"])): int(g["id"]) for _, g in upcoming_raw}
        for fut in as_completed(futs):
            gid = futs[fut]
            landings[gid] = fut.result()

    team_state = live_context["team_state"]
    goalie_state = live_context["goalie_state"]
    predicted_games: list[dict[str, Any]] = []

    # 1. Add YESTERDAY'S (most recent completed date) games with full pre-game model picks & actual outcomes!
    yesterday_date = hist_2026_dates[-1] if hist_2026_dates else ""
    if yesterday_date:
        for g in sorted([x for x in oof_2026 if x["date"] == yesterday_date], key=lambda x: x["gameId"]):
            gid = int(g["gameId"])
            home_abbrev = g["homeTeam"]
            away_abbrev = g["awayTeam"]
            gr = graded_by_id[gid]
            od = gr["vegas"]
            h_st = standings_map.get(home_abbrev, {})
            a_st = standings_map.get(away_abbrev, {})

            p_home = g["homeWinProb"]
            p_away = 1.0 - p_home
            pick_home = p_home >= 0.5
            pred_winner = home_abbrev if pick_home else away_abbrev
            conf = max(p_home, p_away) * 100.0

            fk_pair = tuple(sorted((_franchise_key(home_abbrev), _franchise_key(away_abbrev))))
            h2h_games = h2h_index.get(fk_pair, [])
            h2h_sum = _summarize_h2h(h2h_games, away_abbrev, home_abbrev)
            a_sp = splits_map.get(away_abbrev) or {}
            h_sp = splits_map.get(home_abbrev) or {}
            y_btts_prob = round(float(g.get("btts2Prob", 0.62)) * 100.0, 1)

            predicted_games.append(
                {
                    "gameId": gid,
                    "date": yesterday_date,
                    "startTimeUTC": "",
                    "gameState": "FINAL",
                    "isCompleted": True,
                    "venue": "Final",
                    "awayTeam": away_abbrev,
                    "awayTeamName": a_st.get("teamCommonName", away_abbrev),
                    "awayLogo": a_st.get("teamLogo", f"https://assets.nhle.com/logos/nhl/svg/{away_abbrev}_light.svg"),
                    "awayRecord": a_st.get("record", ""),
                    "awaySplitRecord": a_st.get("roadRecord", ""),
                    "awayL10": a_st.get("l10Record", ""),
                    "homeTeam": home_abbrev,
                    "homeTeamName": h_st.get("teamCommonName", home_abbrev),
                    "homeLogo": h_st.get("teamLogo", f"https://assets.nhle.com/logos/nhl/svg/{home_abbrev}_light.svg"),
                    "homeRecord": h_st.get("record", ""),
                    "homeSplitRecord": h_st.get("homeRecord", ""),
                    "homeL10": h_st.get("l10Record", ""),
                    "homeWinProb": round(p_home * 100.0, 1),
                    "awayWinProb": round(p_away * 100.0, 1),
                    "homeFairOdds": _prob_to_american_odds(p_home),
                    "awayFairOdds": _prob_to_american_odds(p_away),
                    "predictedWinner": pred_winner,
                    "confidence": round(conf, 1),
                    "confidenceTier": _confidence_tier(conf),
                    "confidenceScore": gr["confidenceScore"],
                    "confidenceGrade": gr["confidenceGrade"],
                    "recommendedUnits": gr["recommendedUnits"],
                    "mlEdge": gr["mlEdge"],
                    "subModels": {
                        "logregSelected": round(g["lrSelProb"] * 100.0, 1),
                        "logregAll56": round(g["lrAllProb"] * 100.0, 1),
                        "lgbm": round(g["lgbProb"] * 100.0, 1),
                    },
                    "vegas": od,
                    "totals": {
                        "projectedTotal": gr["projectedTotal"],
                        "line": gr["ouLine"],
                        "pick": gr["ouPick"],
                        "overProb": gr["overProb"],
                        "underProb": gr["underProb"],
                        "edge": gr["ouEdge"],
                        "confidenceScore": gr["ouConfidenceScore"],
                        "grade": gr["ouGrade"],
                        "recommendedUnits": gr["ouRecommendedUnits"],
                    },
                    "btts2": {
                        "prob": y_btts_prob,
                        "isHighlight": bool(y_btts_prob >= 65.0),
                        "awayScored2L10": int(a_sp.get("scored2L10", 0)),
                        "awayAllowed2L10": int(a_sp.get("allowed2L10", 0)),
                        "awayBtts2L10": int(a_sp.get("btts2L10", 0)),
                        "awayL10Games": int(a_sp.get("l10Games", 10)),
                        "homeScored2L10": int(h_sp.get("scored2L10", 0)),
                        "homeAllowed2L10": int(h_sp.get("allowed2L10", 0)),
                        "homeBtts2L10": int(h_sp.get("btts2L10", 0)),
                        "homeL10Games": int(h_sp.get("l10Games", 10)),
                        "h2hBtts2Hits": int(h2h_sum.get("btts2Hits", 0)),
                        "h2hGames": int(h2h_sum.get("games", 0)),
                    },
                    "outcome": {
                        "awayGoals": g["awayGoals"],
                        "homeGoals": g["homeGoals"],
                        "totalGoals": g["totalGoals"],
                        "actualWinner": home_abbrev if g["homeWin"] == 1 else away_abbrev,
                        "mlResult": gr["mlResult"],
                        "mlUnits": gr["mlUnits"],
                        "ouResult": gr["ouResult"],
                        "ouUnits": gr["ouUnits"],
                        "btts2Actual": bool(g.get("btts2Actual", False)),
                    },
                    "homeGoalie": {
                        "playerId": g["homeGoalieId"],
                        "name": g["homeGoalie"],
                        "headshot": f"https://assets.nhle.com/mugs/nhl/{CURRENT_SEASON_START}{CURRENT_SEASON_START + 1}/{home_abbrev}/{g['homeGoalieId']}.png",
                        "isBackup": g["homeGoalieBackup"],
                        "projectionNote": "Actual Starter",
                        "record": "",
                        "startsThisSeason": 0,
                        "savePct2Yr": g["homeGoalieSvPct2Yr"],
                        "gsax60ThisYr": g["homeGoalieGsax2Yr"],
                        "gsax602Yr": g["homeGoalieGsax2Yr"],
                        "gsax60PrevYr": 0.0,
                    },
                    "awayGoalie": {
                        "playerId": g["awayGoalieId"],
                        "name": g["awayGoalie"],
                        "headshot": f"https://assets.nhle.com/mugs/nhl/{CURRENT_SEASON_START}{CURRENT_SEASON_START + 1}/{away_abbrev}/{g['awayGoalieId']}.png",
                        "isBackup": g["awayGoalieBackup"],
                        "projectionNote": "Actual Starter",
                        "record": "",
                        "startsThisSeason": 0,
                        "savePct2Yr": g["awayGoalieSvPct2Yr"],
                        "gsax60ThisYr": g["awayGoalieGsax2Yr"],
                        "gsax602Yr": g["awayGoalieGsax2Yr"],
                        "gsax60PrevYr": 0.0,
                    },
                    "context": {
                        "homeElo": g["homeElo"],
                        "awayElo": g["awayElo"],
                        "homeRestDays": g["homeRestDays"],
                        "awayRestDays": g["awayRestDays"],
                        "homeB2B": g["homeB2B"],
                        "awayB2B": g["awayB2B"],
                        "homeXgPct": round(team_state.get(home_abbrev, {}).get("xg_pct_5on5_20", 0.5) * 100.0, 1),
                        "awayXgPct": round(team_state.get(away_abbrev, {}).get("xg_pct_5on5_20", 0.5) * 100.0, 1),
                        "homeCorsiPct": round(team_state.get(home_abbrev, {}).get("corsi_pct_5on5_20", 0.5) * 100.0, 1),
                        "awayCorsiPct": round(team_state.get(away_abbrev, {}).get("corsi_pct_5on5_20", 0.5) * 100.0, 1),
                        "homeL10": h_st.get("l10Record", ""),
                        "awayL10": a_st.get("l10Record", ""),
                    },
                    "keyFactors": [],
                    "details": {
                        "awayBettingSplits": splits_map.get(away_abbrev),
                        "homeBettingSplits": splits_map.get(home_abbrev),
                        "awayLast10": last10_map.get(away_abbrev, []),
                        "homeLast10": last10_map.get(home_abbrev, []),
                        "headToHead": h2h_games,
                        "h2hSummary": _summarize_h2h(h2h_games, away_abbrev, home_abbrev),
                    },
                }
            )

    # 2. Predict UPCOMING games (Today, Tomorrow, +2 Days Ahead) with live DraftKings odds!
    for date_str, g in upcoming_raw:
        gid = int(g["id"])
        home_abbrev = normalize_team((g.get("homeTeam") or {}).get("abbrev", ""))
        away_abbrev = normalize_team((g.get("awayTeam") or {}).get("abbrev", ""))
        if home_abbrev not in team_state or away_abbrev not in team_state:
            continue

        land = landings.get(gid, {})
        gcomp = ((land.get("matchup") or {}).get("goalieComparison")) or {}
        home_leaders = (gcomp.get("homeTeam") or {}).get("leaders") or []
        away_leaders = (gcomp.get("awayTeam") or {}).get("leaders") or []

        home_goalie_snap, home_goalie_feats = project_upcoming_starter(
            home_abbrev, date_str, home_leaders, goalie_state
        )
        away_goalie_snap, away_goalie_feats = project_upcoming_starter(
            away_abbrev, date_str, away_leaders, goalie_state
        )

        feats, ctx = extract_live_matchup_features(
            home_abbrev, away_abbrev, date_str, home_goalie_feats, away_goalie_feats, live_context
        )

        x_sel = np.array([[feats[c] for c in selected_features]], dtype=float)
        x_all = np.array([[feats[c] for c in FEATURE_COLS]], dtype=float)
        x_tot = np.array([[feats[c] for c in TOTAL_FEATURE_COLS]], dtype=float)
        x_btts = np.array([[feats[c] for c in BTTS2_FEATURE_COLS]], dtype=float)

        p_sel = float(lr_sel.predict_proba(x_sel)[0, 1])
        p_all = float(lr_all.predict_proba(x_all)[0, 1])
        p_lgb = float(lgbm_sel.predict_proba(x_sel)[0, 1])
        p_home = float(np.clip(w_lr_sel * p_sel + w_lr_all * p_all + w_lgb * p_lgb, 0.03, 0.97))
        p_away = 1.0 - p_home

        pick_home = p_home >= 0.5
        pred_winner = home_abbrev if pick_home else away_abbrev
        pick_prob = p_home if pick_home else p_away
        conf = pick_prob * 100.0

        # Over/Under projection
        proj_tot = float(
            np.clip(0.70 * tot_ridge.predict(x_tot)[0] + 0.30 * tot_lgb.predict(x_tot)[0], 4.5, 8.0)
        )

        # Both Teams to Score 2+ Goals probability
        p_btts2 = float(
            np.clip(
                0.70 * btts_lr.predict_proba(x_btts)[0, 1] + 0.30 * btts_lgb.predict_proba(x_btts)[0, 1],
                0.15,
                0.92,
            )
        )
        btts2_pct = round(p_btts2 * 100.0, 1)

        # Match live DraftKings odds
        od = odds_map.get(f"{date_str}|{away_abbrev}|{home_abbrev}")
        ml_edge: float | None = None
        if od and od.get("homeNoVigProb") is not None and od.get("awayNoVigProb") is not None:
            vegas_novig = od["homeNoVigProb"] if pick_home else od["awayNoVigProb"]
            ml_edge = round(conf - vegas_novig, 1)

        conf_score, conf_grade, rec_units = _compute_ml_rating_and_units(
            pick_prob, [p_sel, p_all, p_lgb], ml_edge
        )

        ou_line = od["overUnder"] if (od and od.get("overUnder") is not None) else 6.0
        t_probs = totals_line_probs(proj_tot, ou_line, totals_residuals)
        pick_over = t_probs["overProb"] >= 0.5
        ou_pick_side = "OVER" if pick_over else "UNDER"
        ou_pick_prob = t_probs["overProb"] if pick_over else t_probs["underProb"]
        ou_novig = (od["overNoVigProb"] if pick_over else od["underNoVigProb"]) if (od and od.get("overUnder") is not None) else None
        ou_edge = round((ou_pick_prob * 100.0) - ou_novig, 1) if ou_novig is not None else None
        ou_score, ou_grade, ou_units = _compute_ou_rating_and_units(ou_pick_prob, ou_edge, proj_tot - ou_line)

        # Per-game key drivers
        z_sel = sel_scaler.transform(x_sel)[0]
        contribs = z_sel * sel_coefs
        key_factors = []
        for idx in np.argsort(np.abs(contribs))[::-1][:4]:
            col = selected_features[idx]
            val = float(contribs[idx])
            favors = home_abbrev if val >= 0 else away_abbrev
            key_factors.append(
                {
                    "feature": col,
                    "label": FEATURE_META[col]["label"],
                    "category": FEATURE_META[col]["category"],
                    "favors": favors,
                    "impact": round(abs(val), 3),
                    "signedHomeImpact": round(val, 3),
                }
            )

        h_st = standings_map.get(home_abbrev, {})
        a_st = standings_map.get(away_abbrev, {})
        fk_pair = tuple(sorted((_franchise_key(home_abbrev), _franchise_key(away_abbrev))))
        h2h_games = h2h_index.get(fk_pair, [])
        h2h_sum = _summarize_h2h(h2h_games, away_abbrev, home_abbrev)
        a_sp = splits_map.get(away_abbrev) or {}
        h_sp = splits_map.get(home_abbrev) or {}

        predicted_games.append(
            {
                "gameId": gid,
                "date": date_str,
                "startTimeUTC": g.get("startTimeUTC", ""),
                "gameState": g.get("gameState", "FUT"),
                "isCompleted": False,
                "venue": (g.get("venue") or {}).get("default", ""),
                "awayTeam": away_abbrev,
                "awayTeamName": a_st.get("teamCommonName", away_abbrev),
                "awayLogo": (g.get("awayTeam") or {}).get(
                    "logo", a_st.get("teamLogo", f"https://assets.nhle.com/logos/nhl/svg/{away_abbrev}_light.svg")
                ),
                "awayRecord": a_st.get("record", ""),
                "awaySplitRecord": a_st.get("roadRecord", ""),
                "awayL10": a_st.get("l10Record", ctx["awayL10"]),
                "homeTeam": home_abbrev,
                "homeTeamName": h_st.get("teamCommonName", home_abbrev),
                "homeLogo": (g.get("homeTeam") or {}).get(
                    "logo", h_st.get("teamLogo", f"https://assets.nhle.com/logos/nhl/svg/{home_abbrev}_light.svg")
                ),
                "homeRecord": h_st.get("record", ""),
                "homeSplitRecord": h_st.get("homeRecord", ""),
                "homeL10": h_st.get("l10Record", ctx["homeL10"]),
                "homeWinProb": round(p_home * 100.0, 1),
                "awayWinProb": round(p_away * 100.0, 1),
                "homeFairOdds": _prob_to_american_odds(p_home),
                "awayFairOdds": _prob_to_american_odds(p_away),
                "predictedWinner": pred_winner,
                "confidence": round(conf, 1),
                "confidenceTier": _confidence_tier(conf),
                "confidenceScore": conf_score,
                "confidenceGrade": conf_grade,
                "recommendedUnits": rec_units,
                "mlEdge": ml_edge,
                "subModels": {
                    "logregSelected": round(p_sel * 100.0, 1),
                    "logregAll56": round(p_all * 100.0, 1),
                    "lgbm": round(p_lgb * 100.0, 1),
                },
                "vegas": od,
                "totals": {
                    "projectedTotal": round(proj_tot, 2),
                    "line": ou_line,
                    "pick": ou_pick_side,
                    "overProb": round(t_probs["overProb"] * 100.0, 1),
                    "underProb": round(t_probs["underProb"] * 100.0, 1),
                    "edge": ou_edge,
                    "confidenceScore": ou_score,
                    "grade": ou_grade,
                    "recommendedUnits": ou_units,
                },
                "btts2": {
                    "prob": btts2_pct,
                    "isHighlight": bool(btts2_pct >= 65.0),
                    "awayScored2L10": int(a_sp.get("scored2L10", 0)),
                    "awayAllowed2L10": int(a_sp.get("allowed2L10", 0)),
                    "awayBtts2L10": int(a_sp.get("btts2L10", 0)),
                    "awayL10Games": int(a_sp.get("l10Games", 10)),
                    "homeScored2L10": int(h_sp.get("scored2L10", 0)),
                    "homeAllowed2L10": int(h_sp.get("allowed2L10", 0)),
                    "homeBtts2L10": int(h_sp.get("btts2L10", 0)),
                    "homeL10Games": int(h_sp.get("l10Games", 10)),
                    "h2hBtts2Hits": int(h2h_sum.get("btts2Hits", 0)),
                    "h2hGames": int(h2h_sum.get("games", 0)),
                },
                "outcome": None,
                "homeGoalie": home_goalie_snap,
                "awayGoalie": away_goalie_snap,
                "context": ctx,
                "keyFactors": key_factors,
                "details": {
                    "awayBettingSplits": splits_map.get(away_abbrev),
                    "homeBettingSplits": splits_map.get(home_abbrev),
                    "awayLast10": last10_map.get(away_abbrev, []),
                    "homeLast10": last10_map.get(home_abbrev, []),
                    "headToHead": h2h_games,
                    "h2hSummary": _summarize_h2h(h2h_games, away_abbrev, home_abbrev),
                },
            }
        )

    predicted_games.sort(key=lambda x: (x["date"], x["startTimeUTC"], x["gameId"]))

    today_date = upcoming_dates_seen[0] if upcoming_dates_seen else datetime.now(timezone.utc).strftime("%Y-%m-%d")

    predictions_payload = {
        "generatedAt": now_iso,
        "season": f"{CURRENT_SEASON_START}-{str(CURRENT_SEASON_START + 1)[-2:]}",
        "slateDate": today_date,
        "yesterdayDate": yesterday_date,
        "upcomingDates": upcoming_dates_seen,
        "totalHistoricalGames": int(len(df)),
        "historicalTeamGamesMatched": int(live_context["team_games_matched"]),
        "defaultRules": DEFAULT_RULES,
        "games": predicted_games,
    }

    # Build 32-Team Power Rankings
    elo_map = live_context["latest_elo"]
    rankings_rows: list[dict[str, Any]] = []
    for team, ts in team_state.items():
        st = standings_map.get(team, {})
        e_info = elo_map.get(_franchise_key(team), {"elo": 1500.0, "elo_margin": 1500.0})
        elo_val = float(e_info["elo"])
        roster_g = goalie_state["team_goalies"].get(team, [])
        g1 = roster_g[0] if roster_g else None
        g1_gsax2yr = float(g1["g_gsax60_2yr_shrunk"]) if g1 else 0.0

        power_score = (
            (elo_val - 1500.0) * 0.55
            + (ts["xg_pct_5on5_20"] - 0.50) * 600.0
            + (ts["hd_xg_pct_20"] - 0.50) * 220.0
            + g1_gsax2yr * 18.0
        )

        rankings_rows.append(
            {
                "team": team,
                "teamName": st.get("teamName", team),
                "teamLogo": st.get("teamLogo", f"https://assets.nhle.com/logos/nhl/svg/{team}_light.svg"),
                "conference": st.get("conference", ""),
                "division": st.get("division", ""),
                "record": st.get("record", f"{ts['wins']}-{ts['gp_season'] - ts['wins']}-0"),
                "homeRecord": st.get("homeRecord", ""),
                "roadRecord": st.get("roadRecord", ""),
                "points": st.get("points", ts["points"]),
                "pointPctg": st.get("pointPctg", round(ts["pts_pct_season"] * 100.0, 1)),
                "goalDiff": st.get("goalDifferential", 0),
                "l10": st.get("l10Record", ts["l10_record"]),
                "streak": st.get("streak", ""),
                "elo": round(elo_val, 1),
                "powerScore": round(power_score, 1),
                "xgPct5v5": round(ts["xg_pct_5on5_20"] * 100.0, 1),
                "corsiPct5v5": round(ts["corsi_pct_5on5_20"] * 100.0, 1),
                "hdXgPct": round(ts["hd_xg_pct_20"] * 100.0, 1),
                "ppPct": round(ts["pp_pct_season"] * 100.0, 1),
                "pkPct": round(ts["pk_pct_season"] * 100.0, 1),
                "teamGsax60": round(ts["team_gsax60_season"], 2),
                "atsOverall": (splits_map.get(team) or {}).get("atsOverall", "—"),
                "ouOverall": (splits_map.get(team) or {}).get("ouOverall", "—"),
                "primaryGoalie": {
                    "playerId": int(g1["playerId"]) if g1 else 0,
                    "name": g1["name"] if g1 else "TBD",
                    "headshot": f"https://assets.nhle.com/mugs/nhl/{CURRENT_SEASON_START}{CURRENT_SEASON_START + 1}/{team}/{g1['playerId']}.png"
                    if g1
                    else "",
                    "starts": int(g1["ytd_starts"]) if g1 else 0,
                    "savePct2Yr": round(float(g1["g_svpct_2yr_shrunk"]), 3) if g1 else 0.904,
                    "gsax602Yr": round(g1_gsax2yr, 2),
                    "gsax60ThisYr": round(float(g1["g_gsax60_this_yr_shrunk"]), 2) if g1 else 0.0,
                },
            }
        )

    rankings_rows.sort(key=lambda r: r["powerScore"], reverse=True)
    for rank_idx, r in enumerate(rankings_rows, start=1):
        r["rank"] = rank_idx

    power_rankings_payload = {
        "generatedAt": now_iso,
        "season": f"{CURRENT_SEASON_START}-{str(CURRENT_SEASON_START + 1)[-2:]}",
        "teams": rankings_rows,
        "recentGamesLog": analysis_out["recentGamesLog"],
    }

    backtest_payload = {
        "generatedAt": now_iso,
        **analysis_out["backtest"],
    }

    feature_analysis_payload = {
        "generatedAt": now_iso,
        **analysis_out["featureAnalysis"],
    }

    payloads = {
        "predictions.json": predictions_payload,
        "snapshot.json": snapshot_payload,
        "backtest.json": backtest_payload,
        "feature_analysis.json": feature_analysis_payload,
        "power_rankings.json": power_rankings_payload,
    }

    for fname, obj in payloads.items():
        text = json.dumps(obj, indent=2)
        (OUTPUT_DIR / fname).write_text(text)
        (WEB_DATA_DIR / fname).write_text(text)
        print(f"  [saved] data/outputs/{fname} & web/public/data/{fname}")

    print(
        f"=== Exported {len(predicted_games)} games (Yesterday + Today + 2 Days Ahead), "
        f"Snapshot YTD records & {len(rankings_rows)} team power rankings ==="
    )
