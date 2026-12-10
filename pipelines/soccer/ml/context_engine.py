"""Trend Engine, Team Records, Stakes/Rotation Risk Analyzer, Scouting Briefs, and Recommended Plays."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import numpy as np

from .config import CURRENT_SEASON, LEAGUES
from .data_loader import decimal_to_american
from .features import TeamTracker


def compute_team_profile(
    team: str,
    league: str,
    tracker: TeamTracker,
    standings_by_league: dict[str, list[dict]],
    espn_last5: list[str] | None = None,
) -> dict[str, Any]:
    hist_all = tracker.history.get(team, [])
    cur_lg = [m for m in hist_all if m["season"] == CURRENT_SEASON and m["league"] == league]

    def split_record(matches: list[dict]) -> dict[str, Any]:
        w = sum(1 for m in matches if m["result"] == "W")
        d = sum(1 for m in matches if m["result"] == "D")
        l = sum(1 for m in matches if m["result"] == "L")
        gf = sum(m["gf"] for m in matches)
        ga = sum(m["ga"] for m in matches)
        return {
            "gp": len(matches), "w": w, "d": d, "l": l,
            "record": f"{w}-{d}-{l}", "pts": 3 * w + d, "gf": gf, "ga": ga, "gd": gf - ga,
        }

    home_rec = split_record([m for m in cur_lg if m["is_home"]])
    away_rec = split_record([m for m in cur_lg if not m["is_home"]])
    overall_rec = split_record(cur_lg)

    standing_entry = next((r for r in standings_by_league.get(league, []) if r["team"] == team), None)
    if standing_entry:
        overall_rec = {
            "gp": standing_entry["played"],
            "w": standing_entry["wins"],
            "d": standing_entry["draws"],
            "l": standing_entry["losses"],
            "record": standing_entry["record"],
            "pts": standing_entry["points"],
            "gf": standing_entry["gf"],
            "ga": standing_entry["ga"],
            "gd": standing_entry["gd"],
        }

    hist_last5 = [m["result"] for m in hist_all[-5:]]
    last5 = list(reversed(espn_last5[:5])) if (espn_last5 and len(espn_last5) >= 3) else hist_last5

    l5 = hist_all[-5:]
    l10 = hist_all[-10:]

    def rate(arr: list[dict], fn) -> dict[str, Any]:
        if not arr:
            return {"hits": 0, "n": 0, "pct": 0.0}
        hits = sum(1 for m in arr if fn(m))
        return {"hits": hits, "n": len(arr), "pct": round(100.0 * hits / len(arr), 1)}

    o15_5 = rate(l5, lambda m: m["gf"] + m["ga"] > 1.5)
    o25_5 = rate(l5, lambda m: m["gf"] + m["ga"] > 2.5)
    o25_10 = rate(l10, lambda m: m["gf"] + m["ga"] > 2.5)
    o35_10 = rate(l10, lambda m: m["gf"] + m["ga"] > 3.5)
    u25_10 = rate(l10, lambda m: m["gf"] + m["ga"] < 2.5)
    btts_5 = rate(l5, lambda m: m["gf"] > 0 and m["ga"] > 0)
    btts_10 = rate(l10, lambda m: m["gf"] > 0 and m["ga"] > 0)
    cs_10 = rate(l10, lambda m: m["ga"] == 0)
    scored_5 = rate(l5, lambda m: m["gf"] > 0)
    conceded_5 = rate(l5, lambda m: m["ga"] > 0)

    def streak_len(fn) -> int:
        cnt = 0
        for m in reversed(hist_all):
            if fn(m):
                cnt += 1
            else:
                break
        return cnt

    streaks = {
        "over25": streak_len(lambda m: m["gf"] + m["ga"] > 2.5),
        "under25": streak_len(lambda m: m["gf"] + m["ga"] < 2.5),
        "btts": streak_len(lambda m: m["gf"] > 0 and m["ga"] > 0),
        "win": streak_len(lambda m: m["result"] == "W"),
        "unbeaten": streak_len(lambda m: m["result"] in ("W", "D")),
        "winless": streak_len(lambda m: m["result"] in ("D", "L")),
        "clean_sheet": streak_len(lambda m: m["ga"] == 0),
        "conceding": streak_len(lambda m: m["ga"] > 0),
    }

    avg_gf5 = round(float(np.mean([m["gf"] for m in l5])), 2) if l5 else 0.0
    avg_ga5 = round(float(np.mean([m["ga"] for m in l5])), 2) if l5 else 0.0
    avg_xg5 = round(float(np.mean([m["xg"] for m in l5])), 2) if l5 else 0.0
    avg_xga5 = round(float(np.mean([m["xga"] for m in l5])), 2) if l5 else 0.0
    avg_tot10 = round(float(np.mean([m["gf"] + m["ga"] for m in l10])), 2) if l10 else 0.0

    trend_tags: list[dict[str, str]] = []
    if o25_10["n"] >= 6 and o25_10["pct"] >= 70:
        trend_tags.append({"type": "over", "text": f"Over 2.5 in {o25_10['hits']}/{o25_10['n']} ({o25_10['pct']:.0f}%) — avg {avg_tot10:.2f} goals"})
    elif u25_10["n"] >= 6 and u25_10["pct"] >= 70:
        trend_tags.append({"type": "under", "text": f"Under 2.5 in {u25_10['hits']}/{u25_10['n']} ({u25_10['pct']:.0f}%) — avg {avg_tot10:.2f} goals"})

    if o25_5["n"] == 5 and o25_5["hits"] >= 4 and streaks["over25"] >= 3:
        trend_tags.append({"type": "over", "text": f"Over 2.5 streak: {streaks['over25']} straight games"})
    elif streaks["under25"] >= 3:
        trend_tags.append({"type": "under", "text": f"Under 2.5 streak: {streaks['under25']} straight games"})

    if btts_10["n"] >= 6 and btts_10["pct"] >= 70:
        trend_tags.append({"type": "btts", "text": f"BTTS Yes in {btts_10['hits']}/{btts_10['n']} ({btts_10['pct']:.0f}%)"})
    elif streaks["btts"] >= 4:
        trend_tags.append({"type": "btts", "text": f"BTTS streak: {streaks['btts']} straight games"})

    if streaks["win"] >= 3:
        trend_tags.append({"type": "hot", "text": f"Won {streaks['win']} straight matches"})
    elif streaks["unbeaten"] >= 5:
        trend_tags.append({"type": "hot", "text": f"Unbeaten in {streaks['unbeaten']} straight"})
    elif streaks["winless"] >= 4:
        trend_tags.append({"type": "cold", "text": f"Winless in {streaks['winless']} straight"})

    if avg_xga5 >= 1.65 and l5:
        trend_tags.append({"type": "defense_weak", "text": f"Leaky defense: {avg_xga5:.2f} xGA & {avg_ga5:.2f} GA/g (L5)"})
    elif avg_xga5 <= 0.90 and l5:
        trend_tags.append({"type": "defense_strong", "text": f"Elite defense: {avg_xga5:.2f} xGA/g (L5), {cs_10['hits']}/{cs_10['n']} CS"})

    return {
        "team": team,
        "league": league,
        "rank": standing_entry["rank"] if standing_entry else None,
        "zone": standing_entry["zone"] if standing_entry else "",
        "zone_color": standing_entry["zone_color"] if standing_entry else "",
        "elo": round(tracker.elo.get(team, 1500.0), 1),
        "overall": overall_rec,
        "home_record": home_rec,
        "away_record": away_rec,
        "last5": last5,
        "metrics": {
            "avg_gf5": avg_gf5, "avg_ga5": avg_ga5, "avg_xg5": avg_xg5, "avg_xga5": avg_xga5,
            "avg_total_goals_10": avg_tot10,
            "o15_5": o15_5, "o25_5": o25_5, "o25_10": o25_10, "o35_10": o35_10, "u25_10": u25_10,
            "btts_5": btts_5, "btts_10": btts_10, "cs_10": cs_10, "scored_5": scored_5, "conceded_5": conceded_5,
        },
        "streaks": streaks,
        "trends": trend_tags[:5],
    }


def analyze_stakes_and_rotation(
    team: str,
    league: str,
    kickoff_iso: str,
    standings_by_league: dict[str, list[dict]],
    team_schedule_map: dict[str, list[dict]],
    tracker: TeamTracker,
) -> dict[str, Any]:
    table = standings_by_league.get(league, [])
    cfg = LEAGUES[league]
    entry = next((r for r in table if r["team"] == team), None)

    stakes_level = "Standard"
    stakes_reason = "Regular league fixture."
    stakes_badge = "neutral"
    rotation_risk = "Low"
    rotation_reasons: list[str] = []

    if entry and table:
        rank = entry["rank"]
        pts = entry["points"]
        played = entry["played"]
        rem = max(0, cfg["total_games"] - played)
        pts_1st = table[0]["points"]

        if league in ("UCL", "UEL"):
            comp_label = "UCL" if league == "UCL" else "Europa"
            pts_top8 = table[min(7, len(table) - 1)]["points"]
            pts_9th = table[min(8, len(table) - 1)]["points"]
            pts_24th = table[min(23, len(table) - 1)]["points"]
            max_possible = pts + rem * 3

            if rank <= 8 and (pts - pts_9th) > rem * 3:
                stakes_level = "Clinched Top 8"
                stakes_badge = "clinched"
                stakes_reason = f"#{rank} ({pts} pts) — already locked into automatic Round of 16. High chance of rotating starters."
                rotation_risk = "High"
                rotation_reasons.append(f"Already clinched {comp_label} Top 8 automatic qualification")
            elif max_possible < pts_24th and rem <= 2:
                stakes_level = "Eliminated"
                stakes_badge = "eliminated"
                stakes_reason = f"#{rank} ({pts} pts) — mathematically out of Top 24 playoff race. Likely to rotate squad."
                rotation_risk = "High"
                rotation_reasons.append(f"Eliminated from {comp_label} knockouts — dead rubber")
            elif rank <= 12 and abs(pts - pts_top8) <= 4:
                stakes_level = f"{comp_label} Top 8 Push"
                stakes_badge = "high"
                stakes_reason = f"#{rank} ({pts} pts, {rem} left) — fighting directly for Top 8 auto-R16 bye (8th has {pts_top8} pts)."
            elif 18 <= rank <= 30 and abs(pts - pts_24th) <= 4:
                stakes_level = f"{comp_label} Survival Bubble"
                stakes_badge = "urgent"
                stakes_reason = f"#{rank} ({pts} pts, {rem} left) — must-win points to finish Top 24 for knockout playoffs (24th has {pts_24th} pts)."
            else:
                stakes_level = "Playoff Seeding"
                stakes_badge = "medium"
                stakes_reason = f"#{rank} ({pts} pts, {rem} left) — playing for knockout seeding in the 36-team {comp_label} table."
        else:
            pts_ucl = table[min(cfg["ucl_spots"] - 1, len(table) - 1)]["points"]
            pts_uel = table[min(cfg["uel_spots"] - 1, len(table) - 1)]["points"]
            pts_rel = table[min(cfg["rel_start"] - 1, len(table) - 1)]["points"]

            if rank <= 3 and (pts_1st - pts) <= 6:
                stakes_level = "Title Race"
                stakes_badge = "urgent"
                gap = pts_1st - pts
                stakes_reason = f"#{rank} ({pts} pts) — {'leading the title race' if rank == 1 else f'{gap} pts off 1st place'}."
            elif rank <= cfg["ucl_spots"] + 3 and abs(pts - pts_ucl) <= 5:
                stakes_level = "Top 4 / UCL Race"
                stakes_badge = "high"
                stakes_reason = f"#{rank} ({pts} pts) — in a tight Champions League qualification battle (cutoff: {pts_ucl} pts)."
            elif rank >= cfg["rel_start"] - 3 and abs(pts - pts_rel) <= 5:
                stakes_level = "Relegation Battle"
                stakes_badge = "urgent"
                stakes_reason = f"#{rank} ({pts} pts) — desperate for points near the relegation zone (cutoff: {pts_rel} pts)."
            elif rank <= cfg["uel_spots"] + 2 and abs(pts - pts_uel) <= 4:
                stakes_level = "European Push"
                stakes_badge = "medium"
                stakes_reason = f"#{rank} ({pts} pts) — chasing European spots (cutoff: {pts_uel} pts)."
            elif rem <= 6 and (pts - pts_rel) >= 12 and (pts_uel - pts) >= 10:
                stakes_level = "Safe Mid-Table"
                stakes_badge = "clinched"
                stakes_reason = f"#{rank} ({pts} pts) — safe from relegation and out of Europe; may rest regular starters."
                rotation_risk = "Medium"
                rotation_reasons.append("Safe mid-table with little table movement at stake")
            else:
                stakes_level = "Mid-Table Climb"
                stakes_badge = "neutral"
                stakes_reason = f"#{rank} ({pts} pts, {rem} matches remaining)."

    try:
        ko_dt = datetime.fromisoformat(kickoff_iso.replace("Z", "+00:00"))
    except Exception:
        ko_dt = datetime.now(timezone.utc)

    hist = tracker.history.get(team, [])
    rest_days = None
    if hist:
        rest_days = round((ko_dt.replace(tzinfo=None) - hist[-1]["date"]).total_seconds() / 86400.0, 1)
        if 0 < rest_days <= 3.5:
            rotation_reasons.append(f"Short turnaround ({rest_days:.0f} days since last match)")
            if rotation_risk == "Low":
                rotation_risk = "Medium"

    for other in team_schedule_map.get(team, []):
        try:
            o_dt = datetime.fromisoformat(other["kickoff"].replace("Z", "+00:00"))
        except Exception:
            continue
        diff_days = (o_dt - ko_dt).total_seconds() / 86400.0
        if 0.5 < diff_days <= 4.5:
            if other["league"] in ("UCL", "UEL") and league not in ("UCL", "UEL"):
                comp_name = "Champions League" if other["league"] == "UCL" else "Europa League"
                rotation_risk = "High"
                rotation_reasons.append(f"{comp_name} clash vs {other['opponent']} in {diff_days:.0f} days — heavy rotation watch")
            elif other["league"] != league:
                if rotation_risk == "Low":
                    rotation_risk = "Medium"
                rotation_reasons.append(f"Another fixture vs {other['opponent']} in {diff_days:.0f} days")
        elif -4.5 <= diff_days < -0.5 and other["league"] in ("UCL", "UEL") and league not in ("UCL", "UEL"):
            comp_name = "Champions League" if other["league"] == "UCL" else "Europa League"
            if rotation_risk == "Low":
                rotation_risk = "Medium"
            rotation_reasons.append(f"Coming off {comp_name} match vs {other['opponent']} ({abs(diff_days):.0f}d ago)")

    if league not in ("UCL", "UEL"):
        for u_key, u_lbl in [("UCL", "UCL"), ("UEL", "Europa League")]:
            u_entry = next((r for r in standings_by_league.get(u_key, []) if r["team"] == team), None)
            if u_entry and rest_days is not None and rest_days <= 4.0:
                if not any(u_lbl in r or "Champions League" in r or "Europa League" in r for r in rotation_reasons):
                    rotation_reasons.append(f"Active {u_lbl} club (#{u_entry['rank']}) on {rest_days:.0f}-day turnaround")
                    if rotation_risk == "Low":
                        rotation_risk = "Medium"

    return {
        "stakes_level": stakes_level,
        "stakes_badge": stakes_badge,
        "stakes_reason": stakes_reason,
        "rotation_risk": rotation_risk,
        "rotation_reasons": rotation_reasons,
        "rest_days": rest_days,
    }


def generate_scouting_brief(
    home_profile: dict,
    away_profile: dict,
    home_stakes: dict,
    away_stakes: dict,
    pred: dict,
    vegas: dict,
) -> dict[str, Any]:
    hm = home_profile["metrics"]
    am = away_profile["metrics"]
    ht, at = home_profile["team"], away_profile["team"]

    exp_goals = pred["expected_total_goals"]
    p_btts = pred["btts_prob"] * 100
    p_o25 = pred["over_25_prob"] * 100
    p_h = pred["home_win_prob"] * 100
    p_d = pred["draw_prob"] * 100
    p_a = pred["away_win_prob"] * 100

    bullets: list[str] = []

    if exp_goals >= 3.05 or (hm["avg_xga5"] >= 1.55 and am["avg_xga5"] >= 1.55):
        headline = "High-Scoring Shootout Expected"
        bullets.append(
            f"Expect goals ({exp_goals:.2f} proj. total, {p_o25:.0f}% Over 2.5, {p_btts:.0f}% BTTS). "
            f"{ht} allows {hm['avg_xga5']:.2f} xGA/g and {at} allows {am['avg_xga5']:.2f} xGA/g over their last 5."
        )
    elif exp_goals <= 2.25 or (hm["avg_xga5"] <= 1.0 and am["avg_xga5"] <= 1.0):
        headline = "Tight Defensive Grind Expected"
        bullets.append(
            f"Low-scoring profile ({exp_goals:.2f} proj. total, {100 - p_o25:.0f}% Under 2.5). "
            f"Both sides have been disciplined defensively ({ht} {hm['avg_xga5']:.2f} xGA, {at} {am['avg_xga5']:.2f} xGA in L5)."
        )
    elif p_h >= 58:
        headline = f"{ht} Strong Home Control"
        bullets.append(
            f"{ht} carries a {p_h:.0f}% win projection ({exp_goals:.2f} proj. goals) backed by superior Elo "
            f"({home_profile['elo']:.0f} vs {away_profile['elo']:.0f}) and {hm['avg_xg5']:.2f} xG/g attack."
        )
    elif p_a >= 52:
        headline = f"{at} Road Edge"
        bullets.append(
            f"{at} projects as the stronger side even away ({p_a:.0f}% win chance) with {am['avg_xg5']:.2f} xG/g vs "
            f"{ht}'s {hm['avg_xga5']:.2f} xGA/g."
        )
    elif p_d >= 29:
        headline = "Evenly Matched — High Draw Risk"
        bullets.append(
            f"Tightly balanced matchup ({p_h:.0f}% / {p_d:.0f}% / {p_a:.0f}%). Neither team separates strongly on recent xG."
        )
    else:
        headline = "Balanced Tactical Contest"
        bullets.append(
            f"Projected {exp_goals:.2f} total goals ({p_o25:.0f}% O2.5, {p_btts:.0f}% BTTS). "
            f"Win odds lean {ht if p_h >= p_a else at} ({max(p_h, p_a):.0f}%)."
        )

    if hm["avg_xg5"] >= 1.8 and am["avg_xga5"] >= 1.5:
        bullets.append(f"Mismatch: {ht}'s attack ({hm['avg_xg5']:.2f} xG/g L5) targets {at}'s vulnerable backline ({am['avg_xga5']:.2f} xGA/g).")
    elif am["avg_xg5"] >= 1.8 and hm["avg_xga5"] >= 1.5:
        bullets.append(f"Mismatch: {at}'s attack ({am['avg_xg5']:.2f} xG/g L5) can exploit {ht}'s defense ({hm['avg_xga5']:.2f} xGA/g).")

    if home_stakes["rotation_risk"] == "High":
        bullets.append(f"Rotation Alert ({ht}): {'; '.join(home_stakes['rotation_reasons'])}.")
    if away_stakes["rotation_risk"] == "High":
        bullets.append(f"Rotation Alert ({at}): {'; '.join(away_stakes['rotation_reasons'])}.")
    if home_stakes["stakes_badge"] in ("urgent", "high") and away_stakes["stakes_badge"] not in ("urgent", "high"):
        bullets.append(f"Motivation Edge ({ht}): {home_stakes['stakes_level']} — {home_stakes['stakes_reason']}")
    elif away_stakes["stakes_badge"] in ("urgent", "high") and home_stakes["stakes_badge"] not in ("urgent", "high"):
        bullets.append(f"Motivation Edge ({at}): {away_stakes['stakes_level']} — {away_stakes['stakes_reason']}")

    if vegas and vegas.get("implied_home"):
        mkt_fav = ht if vegas["implied_home"] >= (vegas.get("implied_away") or 0) else at
        ou = vegas.get("ou_line")
        ou_str = f" | Total {ou}" if ou else ""
        bullets.append(f"Vegas ({vegas.get('provider', 'DraftKings')}): {mkt_fav} favored ({vegas.get('details', '')}){ou_str}.")

    return {"headline": headline, "bullets": bullets[:4]}


def evaluate_recommended_plays(
    fixture: dict,
    pred: dict,
    backtest_summary: dict,
    home_stakes: dict,
    away_stakes: dict,
) -> list[dict[str, Any]]:
    vegas = fixture.get("vegas") or {}
    plays: list[dict[str, Any]] = []

    best_1x2 = backtest_summary.get("best_models", {}).get("winner", {})
    best_ou = backtest_summary.get("best_models", {}).get("totals", {})
    best_btts = backtest_summary.get("best_models", {}).get("btts", {})

    def add_if_value(
        market: str, selection: str, model_prob: float,
        vegas_dec: float | None, vegas_ml: int | None, implied_prob: float | None,
        min_edge: float, model_info: dict, rationale: str,
    ) -> None:
        if not vegas_dec or vegas_dec <= 1.05 or not implied_prob:
            return
        edge = model_prob - implied_prob
        ev = (model_prob * vegas_dec) - 1.0
        if edge < min_edge or ev <= 0.02:
            return
        b = vegas_dec - 1.0
        kelly = max(0.0, (model_prob * b - (1.0 - model_prob)) / b)
        units = round(min(2.5, max(0.5, kelly * 10.0)), 2)

        caution = ""
        if market == "1X2":
            if fixture["home_team"] in selection and home_stakes["rotation_risk"] == "High":
                caution = "Monitor starting XI (rotation risk)"
            elif fixture["away_team"] in selection and away_stakes["rotation_risk"] == "High":
                caution = "Monitor starting XI (rotation risk)"

        if edge >= 0.085 and ev >= 0.12 and not caution:
            tier = "A+ Strong Play"
        elif edge >= 0.06 and ev >= 0.07:
            tier = "A Value Play"
        else:
            tier = "B Lean"

        fair_dec = round(1.0 / max(0.02, model_prob), 2)
        plays.append({
            "event_id": fixture["event_id"],
            "league": fixture["league"],
            "league_name": fixture["league_name"],
            "kickoff": fixture["kickoff"],
            "matchup": f"{fixture['home_team']} vs {fixture['away_team']}",
            "home_team": fixture["home_team"],
            "away_team": fixture["away_team"],
            "home_logo": fixture.get("home_logo", ""),
            "away_logo": fixture.get("away_logo", ""),
            "market": market,
            "selection": selection,
            "tier": tier,
            "model_prob": round(model_prob * 100, 1),
            "implied_prob": round(implied_prob * 100, 1),
            "edge_pct": round(edge * 100, 1),
            "ev_pct": round(ev * 100, 1),
            "vegas_odds_american": vegas_ml if vegas_ml is not None else decimal_to_american(vegas_dec),
            "vegas_odds_dec": round(vegas_dec, 2),
            "fair_odds_american": decimal_to_american(fair_dec),
            "units": units,
            "best_model_used": model_info.get("model_name", "Blended Ensemble"),
            "backtest_market_roi": model_info.get("roi_edge5_pct"),
            "provider": vegas.get("provider", "DraftKings"),
            "rationale": rationale,
            "caution": caution,
        })

    add_if_value(
        "1X2", f"{fixture['home_team']} ML", pred["home_win_prob"],
        vegas.get("home_dec"), vegas.get("home_ml"), vegas.get("implied_home"),
        0.045, best_1x2,
        f"Model gives {fixture['home_team']} {pred['home_win_prob']*100:.1f}% vs Vegas {((vegas.get('implied_home') or 0)*100):.1f}%.",
    )
    add_if_value(
        "1X2", "Draw ML", pred["draw_prob"],
        vegas.get("draw_dec"), vegas.get("draw_ml"), vegas.get("implied_draw"),
        0.055, best_1x2,
        f"Tightly rated matchup; model projects {pred['draw_prob']*100:.1f}% draw probability.",
    )
    add_if_value(
        "1X2", f"{fixture['away_team']} ML", pred["away_win_prob"],
        vegas.get("away_dec"), vegas.get("away_ml"), vegas.get("implied_away"),
        0.045, best_1x2,
        f"Road value: model gives {fixture['away_team']} {pred['away_win_prob']*100:.1f}% vs Vegas {((vegas.get('implied_away') or 0)*100):.1f}%.",
    )

    ou_line = vegas.get("ou_line")
    if ou_line in (1.5, 2.5, 3.5):
        key_map = {1.5: "over_15_prob", 2.5: "over_25_prob", 3.5: "over_35_prob"}
        p_over = pred[key_map[ou_line]]
        p_under = 1.0 - p_over
        add_if_value(
            "Total Goals", f"Over {ou_line}", p_over,
            vegas.get("over_dec"), vegas.get("over_ml"), vegas.get("implied_over"),
            0.045, best_ou,
            f"Proj. {pred['expected_total_goals']:.2f} total goals ({p_over*100:.1f}% Over {ou_line}).",
        )
        add_if_value(
            "Total Goals", f"Under {ou_line}", p_under,
            vegas.get("under_dec"), vegas.get("under_ml"), vegas.get("implied_under"),
            0.045, best_ou,
            f"Proj. {pred['expected_total_goals']:.2f} total goals ({p_under*100:.1f}% Under {ou_line}).",
        )

    if vegas.get("btts_yes_dec") and vegas.get("implied_btts_yes"):
        add_if_value(
            "BTTS", "BTTS Yes", pred["btts_prob"],
            vegas.get("btts_yes_dec"), vegas.get("btts_yes_ml"), vegas.get("implied_btts_yes"),
            0.055, best_btts,
            f"Model projects {pred['btts_prob']*100:.1f}% chance both teams score.",
        )
        add_if_value(
            "BTTS", "BTTS No", 1.0 - pred["btts_prob"],
            vegas.get("btts_no_dec"), vegas.get("btts_no_ml"), 1.0 - vegas["implied_btts_yes"],
            0.055, best_btts,
            f"Model projects {(1-pred['btts_prob'])*100:.1f}% chance at least one side keeps a clean sheet.",
        )
    elif pred["btts_prob"] >= 0.64:
        fair_dec = round(1.0 / pred["btts_prob"], 2)
        plays.append({
            "event_id": fixture["event_id"], "league": fixture["league"], "league_name": fixture["league_name"],
            "kickoff": fixture["kickoff"], "matchup": f"{fixture['home_team']} vs {fixture['away_team']}",
            "home_team": fixture["home_team"], "away_team": fixture["away_team"],
            "home_logo": fixture.get("home_logo", ""), "away_logo": fixture.get("away_logo", ""),
            "market": "BTTS", "selection": "BTTS Yes", "tier": "Model Spotlight",
            "model_prob": round(pred["btts_prob"] * 100, 1), "implied_prob": None,
            "edge_pct": round((pred["btts_prob"] - 0.54) * 100, 1), "ev_pct": None,
            "vegas_odds_american": None, "vegas_odds_dec": None,
            "fair_odds_american": decimal_to_american(fair_dec), "units": 1.0,
            "best_model_used": best_btts.get("model_name", "Blended Ensemble"),
            "backtest_market_roi": best_btts.get("roi_edge5_pct"),
            "provider": "Model Fair Line",
            "rationale": f"Strong BTTS Yes projection ({pred['btts_prob']*100:.1f}%); playable up to {decimal_to_american(fair_dec)} or better.",
            "caution": "",
        })
    elif pred["btts_prob"] <= 0.35:
        p_no = 1.0 - pred["btts_prob"]
        fair_dec = round(1.0 / p_no, 2)
        plays.append({
            "event_id": fixture["event_id"], "league": fixture["league"], "league_name": fixture["league_name"],
            "kickoff": fixture["kickoff"], "matchup": f"{fixture['home_team']} vs {fixture['away_team']}",
            "home_team": fixture["home_team"], "away_team": fixture["away_team"],
            "home_logo": fixture.get("home_logo", ""), "away_logo": fixture.get("away_logo", ""),
            "market": "BTTS", "selection": "BTTS No", "tier": "Model Spotlight",
            "model_prob": round(p_no * 100, 1), "implied_prob": None,
            "edge_pct": round((p_no - 0.50) * 100, 1), "ev_pct": None,
            "vegas_odds_american": None, "vegas_odds_dec": None,
            "fair_odds_american": decimal_to_american(fair_dec), "units": 1.0,
            "best_model_used": best_btts.get("model_name", "Blended Ensemble"),
            "backtest_market_roi": best_btts.get("roi_edge5_pct"),
            "provider": "Model Fair Line",
            "rationale": f"Strong BTTS No projection ({p_no*100:.1f}%); playable up to {decimal_to_american(fair_dec)} or better.",
            "caution": "",
        })

    return plays


def build_trend_radar(standings_by_league: dict[str, list[dict]], tracker: TeamTracker) -> list[dict[str, Any]]:
    radar: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for lg_key, table in standings_by_league.items():
        for row in table:
            tm = row["team"]
            if (lg_key, tm) in seen:
                continue
            seen.add((lg_key, tm))
            prof = compute_team_profile(tm, lg_key, tracker, standings_by_league)
            m = prof["metrics"]
            st = prof["streaks"]
            if m["o25_10"]["n"] < 6:
                continue
            if m["o25_10"]["pct"] >= 70:
                radar.append({
                    "league": lg_key, "league_name": LEAGUES[lg_key]["name"], "team": tm,
                    "logo": row.get("logo", ""), "rank": prof["rank"],
                    "category": "Over 2.5 Goals",
                    "stat": f"{m['o25_10']['hits']}/{m['o25_10']['n']} ({m['o25_10']['pct']:.0f}%)",
                    "detail": f"Avg {m['avg_total_goals_10']:.2f} total goals in last 10 (L5 xG: {m['avg_xg5']:.2f} / xGA: {m['avg_xga5']:.2f})",
                    "score": m["o25_10"]["pct"] + st["over25"] * 3,
                    "last5": prof["last5"], "record": prof["overall"]["record"],
                })
            if m["u25_10"]["pct"] >= 70:
                radar.append({
                    "league": lg_key, "league_name": LEAGUES[lg_key]["name"], "team": tm,
                    "logo": row.get("logo", ""), "rank": prof["rank"],
                    "category": "Under 2.5 Goals",
                    "stat": f"{m['u25_10']['hits']}/{m['u25_10']['n']} ({m['u25_10']['pct']:.0f}%)",
                    "detail": f"Avg {m['avg_total_goals_10']:.2f} total goals in last 10 ({m['cs_10']['hits']}/10 clean sheets)",
                    "score": m["u25_10"]["pct"] + st["under25"] * 3,
                    "last5": prof["last5"], "record": prof["overall"]["record"],
                })
            if m["btts_10"]["pct"] >= 70:
                radar.append({
                    "league": lg_key, "league_name": LEAGUES[lg_key]["name"], "team": tm,
                    "logo": row.get("logo", ""), "rank": prof["rank"],
                    "category": "BTTS Yes",
                    "stat": f"{m['btts_10']['hits']}/{m['btts_10']['n']} ({m['btts_10']['pct']:.0f}%)",
                    "detail": f"Scored in {m['scored_5']['hits']}/5, conceded in {m['conceded_5']['hits']}/5 (streak: {st['btts']})",
                    "score": m["btts_10"]["pct"] + st["btts"] * 4,
                    "last5": prof["last5"], "record": prof["overall"]["record"],
                })
            if st["win"] >= 3 or st["unbeaten"] >= 6:
                lbl = f"{st['win']}W Streak" if st["win"] >= 3 else f"{st['unbeaten']} Unbeaten"
                radar.append({
                    "league": lg_key, "league_name": LEAGUES[lg_key]["name"], "team": tm,
                    "logo": row.get("logo", ""), "rank": prof["rank"],
                    "category": "Hot Form", "stat": lbl,
                    "detail": f"#{prof['rank']} ({prof['overall']['pts']} pts, GD {prof['overall']['gd']:+d}) — {m['avg_gf5']:.2f} GF / {m['avg_ga5']:.2f} GA (L5)",
                    "score": 70 + st["win"] * 6 + st["unbeaten"] * 2,
                    "last5": prof["last5"], "record": prof["overall"]["record"],
                })
    radar.sort(key=lambda x: x["score"], reverse=True)
    return radar[:60]
