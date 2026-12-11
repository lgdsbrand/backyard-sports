"""End-to-end Europe (Champions League + Top 5 Leagues) Prediction & Trend Pipeline."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from .config import CURRENT_SEASON, LEAGUES, SNAPSHOT_PATH, WEB_SNAPSHOT_PATH
from .context_engine import (
    analyze_stakes_and_rotation,
    build_trend_radar,
    compute_team_profile,
    evaluate_recommended_plays,
    generate_scouting_brief,
)
from .data_loader import (
    load_espn_standings,
    load_espn_ucl_completed_matches,
    load_football_data_matches,
    load_recent_results,
    load_upcoming_fixtures,
)
from .features import build_feature_dataset
from .models import SoccerModelSuite


def _enrich_league_tables(standings_by_league: dict[str, list[dict]], tracker) -> dict[str, list[dict]]:
    enriched: dict[str, list[dict]] = {}
    for lg_key, table in standings_by_league.items():
        rows = []
        for entry in table:
            prof = compute_team_profile(entry["team"], lg_key, tracker, standings_by_league)
            rows.append({
                **entry,
                "elo": prof["elo"],
                "home_record": prof["home_record"]["record"],
                "away_record": prof["away_record"]["record"],
                "last5": prof["last5"],
                "o25_pct": prof["metrics"]["o25_10"]["pct"],
                "btts_pct": prof["metrics"]["btts_10"]["pct"],
                "avg_xg5": prof["metrics"]["avg_xg5"],
                "avg_xga5": prof["metrics"]["avg_xga5"],
            })
        enriched[lg_key] = rows
    return enriched


def snapshot_age_seconds() -> float | None:
    if not SNAPSHOT_PATH.exists():
        return None
    return time.time() - SNAPSHOT_PATH.stat().st_mtime


def load_cached_snapshot() -> dict[str, Any] | None:
    if not SNAPSHOT_PATH.exists():
        return None
    try:
        return json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    except Exception:
        return None


def run_euro_pipeline(force_refresh: bool = False) -> dict[str, Any]:
    """Ingest 4 seasons, run backtest tournament, predict upcoming slate, and save JSON snapshot."""
    print("[Euro 1/5] Loading 4 seasons of matches (football-data.co.uk + ESPN UCL)...")
    fd_df = load_football_data_matches(force=force_refresh)
    ucl_df = load_espn_ucl_completed_matches(force=force_refresh)
    matches_df = pd.concat([fd_df, ucl_df], ignore_index=True) if not ucl_df.empty else fd_df.copy()
    matches_df = matches_df.sort_values(["date", "league", "home_team"]).reset_index(drop=True)

    print(f"[Euro 2/5] Building rolling features & Elo across {len(matches_df)} matches...")
    feat_df, tracker = build_feature_dataset(matches_df)

    print("[Euro 3/5] Running multi-model tournament & chronological walk-forward backtest...")
    suite = SoccerModelSuite()
    backtest_report = suite.run_tournament_and_fit(feat_df)

    print("[Euro 4/5] Fetching live standings, upcoming fixtures, recent results, formations/lineups & Vegas lines...")
    standings_raw = load_espn_standings(force=force_refresh)
    upcoming_raw, team_schedule_map = load_upcoming_fixtures(days_ahead=8, force=force_refresh)
    recent_raw = load_recent_results(days_back=4, force=force_refresh)
    league_tables = _enrich_league_tables(standings_raw, tracker)

    print(f"[Euro 5/5] Predicting {len(upcoming_raw)} upcoming + {len(recent_raw)} recent completed fixtures...")
    matchups: list[dict[str, Any]] = []
    recent_results: list[dict[str, Any]] = []
    all_plays: list[dict[str, Any]] = []

    def _build_entry(fx: dict, is_completed: bool) -> dict[str, Any]:
        vegas = fx.get("vegas") or {}
        try:
            ko_dt = pd.Timestamp(fx["kickoff"]).tz_localize(None)
        except Exception:
            ko_dt = pd.Timestamp.utcnow().tz_localize(None)

        feat_dict = tracker.get_match_features(
            home=fx["home_team"],
            away=fx["away_team"],
            league=fx["league"],
            match_date=ko_dt,
            season=CURRENT_SEASON,
            odds_h=vegas.get("home_dec"),
            odds_d=vegas.get("draw_dec"),
            odds_a=vegas.get("away_dec"),
            odds_o25=vegas.get("over_dec") if vegas.get("ou_line") == 2.5 else None,
            odds_u25=vegas.get("under_dec") if vegas.get("ou_line") == 2.5 else None,
        )

        pred = suite.predict_fixture(fx["home_team"], fx["away_team"], feat_dict)
        home_prof = compute_team_profile(fx["home_team"], fx["league"], tracker, standings_raw, espn_last5=fx.get("espn_home_last5"))
        away_prof = compute_team_profile(fx["away_team"], fx["league"], tracker, standings_raw, espn_last5=fx.get("espn_away_last5"))
        home_stakes = analyze_stakes_and_rotation(fx["home_team"], fx["league"], fx["kickoff"], standings_raw, team_schedule_map, tracker)
        away_stakes = analyze_stakes_and_rotation(fx["away_team"], fx["league"], fx["kickoff"], standings_raw, team_schedule_map, tracker)
        brief = generate_scouting_brief(home_prof, away_prof, home_stakes, away_stakes, pred, vegas)
        plays = [] if is_completed else evaluate_recommended_plays(fx, pred, backtest_report, home_stakes, away_stakes)
        if not is_completed:
            all_plays.extend(plays)

        return {
            "event_id": fx["event_id"],
            "league": fx["league"],
            "league_name": fx["league_name"],
            "kickoff": fx["kickoff"],
            "status": fx["status"],
            "completed": is_completed,
            "home_score": fx.get("home_score"),
            "away_score": fx.get("away_score"),
            "venue": fx["venue"],
            "home_team": fx["home_team"],
            "away_team": fx["away_team"],
            "home_abbr": fx["home_abbr"],
            "away_abbr": fx["away_abbr"],
            "home_logo": fx["home_logo"],
            "away_logo": fx["away_logo"],
            "vegas": vegas,
            "prediction": pred,
            "home_profile": home_prof,
            "away_profile": away_prof,
            "home_stakes": home_stakes,
            "away_stakes": away_stakes,
            "home_lineup": fx["home_lineup"],
            "away_lineup": fx["away_lineup"],
            "weather": fx.get("weather"),
            "injuries": fx.get("injuries") or {"home": [], "away": []},
            "scouting_brief": brief,
            "plays": plays,
        }

    for fx in upcoming_raw:
        matchups.append(_build_entry(fx, is_completed=False))
    for fx in recent_raw:
        recent_results.append(_build_entry(fx, is_completed=True))

    tier_order = {"A+ Strong Play": 0, "A Value Play": 1, "B Lean": 2, "Model Spotlight": 3}
    all_plays.sort(key=lambda p: (tier_order.get(p["tier"], 9), -(p.get("ev_pct") or p.get("edge_pct") or 0)))

    snapshot = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "leagues": LEAGUES,
        "summary": {
            "total_historical_matches": int(len(matches_df)),
            "upcoming_fixtures": len(matchups),
            "recommended_plays": len(all_plays),
            "strong_plays": sum(1 for p in all_plays if p["tier"] in ("A+ Strong Play", "A Value Play")),
            "leagues_covered": len(LEAGUES),
        },
        "recommended_plays": all_plays,
        "matchups": matchups,
        "recent_results": recent_results,
        "trend_radar": build_trend_radar(standings_raw, tracker),
        "league_tables": league_tables,
        "backtest": backtest_report,
    }

    out_json = json.dumps(snapshot)
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_PATH.write_text(out_json, encoding="utf-8")
    WEB_SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    WEB_SNAPSHOT_PATH.write_text(out_json, encoding="utf-8")
    print(f"[Euro] Snapshot saved ({len(matchups)} upcoming, {len(recent_results)} recent results, {len(all_plays)} plays).")
    return snapshot
