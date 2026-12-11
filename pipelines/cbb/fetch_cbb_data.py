#!/usr/bin/env python3
"""
Fetch & cache 5 seasons of NCAA Men's Basketball data from CollegeBasketballData.com (CBBD)
plus live daily schedules, DraftKings odds, and injury reports from ESPN CBB API.

Historical seasons (2023-2026 + 2022 player PORPAG priors) are cached once in pipelines/cbb/cache/
and never re-fetched unless --force-history is passed.
Current season (2027 = 2026-27) and ESPN live slate refresh cleanly on every run (~15 CBBD calls).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = ROOT / "pipelines" / "cbb" / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

CBBD_BASE = "https://api.collegebasketballdata.com"
ESPN_SCOREBOARD = (
    "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard"
)
ESPN_SUMMARY = (
    "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/summary"
)

# 5 seasons: 2022-23 (2023) through 2026-27 (2027), plus 2022 player PORPAG priors
HISTORICAL_SEASONS = [2023, 2024, 2025, 2026]
CURRENT_SEASON = 2027
PRIOR_PLAYER_SEASON = 2022

ET_TZ = ZoneInfo("America/New_York")


def _api_key() -> str:
    key = os.environ.get("CBBD_API_KEY", "").strip()
    if not key:
        raise RuntimeError(
            "CBBD_API_KEY environment variable is missing. Set CBBD_API_KEY before running."
        )
    return key


def cbbd_get(path: str, retries: int = 4) -> list | dict:
    url = f"{CBBD_BASE}{path}"
    headers = {
        "Authorization": f"Bearer {_api_key()}",
        "Accept": "application/json",
        "User-Agent": "BackyardSports-CBB/1.0",
    }
    last_err = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code == 429:
                wait = 2.0 * (attempt + 1)
                print(f"  [429 rate limit] {path} -> sleeping {wait:.1f}s", flush=True)
                time.sleep(wait)
                continue
            if exc.code >= 500:
                time.sleep(1.5 * (attempt + 1))
                continue
            body = exc.read().decode("utf-8", errors="ignore")[:300]
            raise RuntimeError(f"CBBD HTTP {exc.code} for {path}: {body}") from exc
        except Exception as exc:
            last_err = exc
            time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"CBBD request failed after {retries} retries for {path}: {last_err}")


def espn_get(url: str, retries: int = 3) -> dict:
    headers = {"User-Agent": "Mozilla/5.0 (BackyardSports-CBB/1.0)"}
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            if attempt == retries - 1:
                return {}
            time.sleep(1.0 * (attempt + 1))
    return {}


def season_date_windows(season: int, step_days: int, end_cap: datetime | None = None) -> list[tuple[str, str]]:
    """
    Generate non-overlapping [start, end] ISO date windows covering a CBB season
    (Nov 1 of season-1 through Apr 15 of season) so no single request hits CBBD's 3,000-row cap.
    """
    start = datetime(season - 1, 11, 1)
    end_limit = datetime(season, 4, 15)
    if end_cap is not None and end_cap < end_limit:
        end_limit = end_cap
    if start > end_limit:
        return []

    windows: list[tuple[str, str]] = []
    cur = start
    while cur <= end_limit:
        nxt = min(cur + timedelta(days=step_days), end_limit + timedelta(days=1))
        windows.append((cur.strftime("%Y-%m-%d"), nxt.strftime("%Y-%m-%d")))
        cur = nxt
    return windows


def fetch_windowed(
    endpoint: str,
    season: int,
    step_days: int,
    dedup_key,
    end_cap: datetime | None = None,
    max_workers: int = 3,
) -> list[dict]:
    """Fetch a full season across date windows, recursively splitting if any chunk hits >= 2950 rows."""
    windows = season_date_windows(season, step_days, end_cap=end_cap)

    def fetch_one(win: tuple[str, str]) -> list[dict]:
        s, e = win
        path = f"{endpoint}?season={season}&startDateRange={s}&endDateRange={e}"
        rows = cbbd_get(path)
        if not isinstance(rows, list):
            return []
        if len(rows) >= 2950:
            d0 = datetime.strptime(s, "%Y-%m-%d")
            d1 = datetime.strptime(e, "%Y-%m-%d")
            span = (d1 - d0).days
            if span > 1:
                mid = (d0 + timedelta(days=span // 2)).strftime("%Y-%m-%d")
                return fetch_one((s, mid)) + fetch_one((mid, e))
        return rows

    all_rows: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        for chunk in pool.map(fetch_one, windows):
            all_rows.extend(chunk)

    seen = {}
    for row in all_rows:
        k = dedup_key(row)
        seen[k] = row
    return list(seen.values())


def save_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    tmp.replace(path)


def fetch_season_bundle(season: int, force: bool = False, is_current: bool = False) -> None:
    sdir = CACHE_DIR / f"season_{season}"
    sdir.mkdir(parents=True, exist_ok=True)
    now_et = datetime.now(ET_TZ)
    end_cap = (now_et + timedelta(days=5)).replace(tzinfo=None) if is_current else None

    targets = [
        (
            "games.json",
            lambda: fetch_windowed(
                "/games",
                season,
                step_days=20,
                dedup_key=lambda r: r.get("id"),
                end_cap=end_cap,
            ),
        ),
        (
            "lines.json",
            lambda: fetch_windowed(
                "/lines",
                season,
                step_days=20,
                dedup_key=lambda r: r.get("gameId"),
                end_cap=end_cap,
            ),
        ),
        (
            "games_teams.json",
            lambda: fetch_windowed(
                "/games/teams",
                season,
                step_days=10,
                dedup_key=lambda r: (r.get("gameId"), r.get("teamId")),
                end_cap=end_cap,
            ),
        ),
        (
            "games_players.json",
            lambda: fetch_windowed(
                "/games/players",
                season,
                step_days=8,
                dedup_key=lambda r: (r.get("gameId"), r.get("teamId")),
                end_cap=end_cap,
            ),
        ),
        (
            "player_season.json",
            lambda: cbbd_get(f"/stats/player/season?season={season}"),
        ),
        (
            "ratings_adjusted.json",
            lambda: cbbd_get(f"/ratings/adjusted?season={season}"),
        ),
    ]

    print(f"\n=== Fetching CBB Season {season} ({'CURRENT' if is_current else 'HISTORICAL'}) ===", flush=True)
    for fname, loader in targets:
        fpath = sdir / fname
        if fpath.exists() and not force and not is_current:
            print(f"  [cache hit] {fpath.relative_to(ROOT)}", flush=True)
            continue
        t0 = time.time()
        data = loader()
        save_json(fpath, data)
        print(
            f"  [saved] {fname:22s} -> {len(data):6d} rows ({time.time() - t0:.1f}s)",
            flush=True,
        )


def fetch_teams(force: bool = False) -> None:
    fpath = CACHE_DIR / "teams.json"
    if fpath.exists() and not force:
        print(f"[cache hit] {fpath.relative_to(ROOT)}", flush=True)
        return
    t0 = time.time()
    teams = cbbd_get("/teams")
    save_json(fpath, teams)
    print(f"[saved] teams.json -> {len(teams)} rows ({time.time() - t0:.1f}s)", flush=True)


def fetch_prior_players(season: int = PRIOR_PLAYER_SEASON, force: bool = False) -> None:
    sdir = CACHE_DIR / f"season_{season}"
    sdir.mkdir(parents=True, exist_ok=True)
    fpath = sdir / "player_season.json"
    if fpath.exists() and not force:
        print(f"[cache hit] {fpath.relative_to(ROOT)}", flush=True)
        return
    t0 = time.time()
    data = cbbd_get(f"/stats/player/season?season={season}")
    save_json(fpath, data)
    print(f"[saved] prior player_season {season} -> {len(data)} rows ({time.time() - t0:.1f}s)", flush=True)


def fetch_espn_live_slate() -> None:
    """
    Fetch ESPN CBB scoreboard for yesterday, today, tomorrow, and day+2 (4-day window)
    plus live injury reports from ESPN game summaries for today & tomorrow's games.
    """
    now_et = datetime.now(ET_TZ)
    dates = [(now_et + timedelta(days=d)).strftime("%Y%m%d") for d in (-1, 0, 1, 2)]
    slate_events: dict[str, dict] = {}
    by_date: dict[str, list[dict]] = {}

    print("\n=== Fetching ESPN Live CBB Scoreboard & Injuries ===", flush=True)
    for ymd in dates:
        url = f"{ESPN_SCOREBOARD}?dates={ymd}&groups=50&limit=300"
        data = espn_get(url)
        events = data.get("events", [])
        iso_date = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
        parsed_events = []
        for ev in events:
            ev_id = str(ev.get("id", ""))
            comp = (ev.get("competitions") or [{}])[0]
            comps = comp.get("competitors") or []
            home = next((c for c in comps if c.get("homeAway") == "home"), None)
            away = next((c for c in comps if c.get("homeAway") == "away"), None)
            if not home or not away:
                continue

            odds_list = comp.get("odds") or []
            best_odds = odds_list[0] if odds_list else {}
            spread_val = best_odds.get("spread")
            ou_val = best_odds.get("overUnder")
            home_ml = (best_odds.get("homeTeamOdds") or {}).get("moneyLine")
            away_ml = (best_odds.get("awayTeamOdds") or {}).get("moneyLine")
            provider_name = (best_odds.get("provider") or {}).get("name") or "DraftKings"

            # Opening odds if ESPN provides them
            open_spread = None
            open_ou = None
            point_spread = best_odds.get("pointSpread") or {}
            total_obj = best_odds.get("total") or {}
            try:
                os_raw = (point_spread.get("home") or {}).get("open", {}).get("line")
                if os_raw is not None:
                    open_spread = float(os_raw)
            except Exception:
                pass
            try:
                ou_raw = (total_obj.get("over") or {}).get("open", {}).get("line")
                if ou_raw is not None:
                    open_ou = float(str(ou_raw).replace("o", "").replace("u", ""))
            except Exception:
                pass

            def team_pack(c: dict) -> dict:
                t = c.get("team") or {}
                recs = c.get("records") or []
                rec_map = {r.get("type", r.get("name", "")): r.get("summary", "") for r in recs}
                linescores = [int(float(ls.get("value", 0))) for ls in (c.get("linescores") or []) if ls.get("value") is not None]
                rank = (c.get("curatedRank") or {}).get("current")
                if isinstance(rank, int) and rank > 25:
                    rank = None
                return {
                    "espnId": str(t.get("id", "")),
                    "abbreviation": t.get("abbreviation", ""),
                    "displayName": t.get("displayName", ""),
                    "shortDisplayName": t.get("shortDisplayName", ""),
                    "location": t.get("location", ""),
                    "logo": t.get("logo", ""),
                    "color": t.get("color", ""),
                    "score": int(c["score"]) if str(c.get("score", "")).isdigit() else None,
                    "linescores": linescores,
                    "rank": rank,
                    "records": rec_map,
                }

            status_type = (comp.get("status") or {}).get("type") or {}
            item = {
                "espnId": ev_id,
                "dateEt": iso_date,
                "startDate": ev.get("date", ""),
                "statusState": status_type.get("state", "pre"),
                "statusDetail": status_type.get("shortDetail", ""),
                "neutralSite": bool(comp.get("neutralSite", False)),
                "conferenceCompetition": bool(comp.get("conferenceCompetition", False)),
                "venue": (comp.get("venue") or {}).get("fullName", ""),
                "home": team_pack(home),
                "away": team_pack(away),
                "odds": {
                    "provider": provider_name,
                    "spread": float(spread_val) if spread_val is not None else None,
                    "spreadOpen": open_spread,
                    "overUnder": float(ou_val) if ou_val is not None else None,
                    "overUnderOpen": open_ou,
                    "homeMoneyline": int(home_ml) if home_ml is not None else None,
                    "awayMoneyline": int(away_ml) if away_ml is not None else None,
                    "details": best_odds.get("details", ""),
                },
            }
            parsed_events.append(item)
            slate_events[ev_id] = item
        by_date[iso_date] = parsed_events
        print(f"  ESPN {iso_date}: {len(parsed_events)} games", flush=True)

    # Pull live injury lists from ESPN game summaries for today + tomorrow games (cap 90 concurrent calls)
    today_iso = now_et.strftime("%Y-%m-%d")
    tmrw_iso = (now_et + timedelta(days=1)).strftime("%Y-%m-%d")
    inj_targets = [
        ev["espnId"]
        for d in (today_iso, tmrw_iso)
        for ev in by_date.get(d, [])
        if ev.get("statusState") != "post"
    ][:120]

    injuries_by_event: dict[str, dict[str, list[dict]]] = {}

    def fetch_inj(eid: str) -> tuple[str, dict[str, list[dict]]]:
        summary = espn_get(f"{ESPN_SUMMARY}?event={eid}")
        out: dict[str, list[dict]] = {}
        for team_blk in summary.get("injuries") or []:
            t_obj = team_blk.get("team") or {}
            tid = str(t_obj.get("id", ""))
            inj_list = []
            for inj in team_blk.get("injuries") or []:
                ath = inj.get("athlete") or {}
                inj_list.append(
                    {
                        "espnAthleteId": str(ath.get("id", "")),
                        "name": ath.get("displayName") or ath.get("shortName") or "",
                        "position": (ath.get("position") or {}).get("abbreviation", ""),
                        "status": inj.get("status") or "",
                        "detail": (inj.get("details") or {}).get("detail")
                        or inj.get("shortComment")
                        or "",
                    }
                )
            if tid and inj_list:
                out[tid] = inj_list
        return eid, out

    if inj_targets:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            for eid, inj_map in pool.map(fetch_inj, inj_targets):
                if inj_map:
                    injuries_by_event[eid] = inj_map

    payload = {
        "fetchedAt": datetime.now(timezone.utc).isoformat(),
        "dates": sorted(by_date.keys()),
        "byDate": by_date,
        "eventsById": slate_events,
        "injuriesByEvent": injuries_by_event,
    }
    save_json(CACHE_DIR / "espn_live_slate.json", payload)
    print(
        f"  [saved] espn_live_slate.json -> {len(slate_events)} games, {len(injuries_by_event)} injury reports",
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch 5-year CBB dataset from CBBD + ESPN.")
    parser.add_argument(
        "--daily",
        action="store_true",
        help="Refresh only current season (2027) + ESPN live slate/injuries (skip cached historical seasons).",
    )
    parser.add_argument(
        "--force-history",
        action="store_true",
        help="Re-download historical seasons even if already cached.",
    )
    args = parser.parse_args()

    info = cbbd_get("/info")
    print(
        f"CBBD Connected | Tier: {info.get('tierName')} | Remaining Calls: {info.get('remainingCalls')}/{info.get('monthlyLimit')}",
        flush=True,
    )

    fetch_teams(force=args.force_history)

    if not args.daily:
        fetch_prior_players(PRIOR_PLAYER_SEASON, force=args.force_history)
        for yr in HISTORICAL_SEASONS:
            fetch_season_bundle(yr, force=args.force_history, is_current=False)
    else:
        # Daily CI mode: only need prior season (2026) player PORPAG & adjusted ratings (2 calls!)
        # instead of re-downloading 4 full historical seasons on fresh GitHub Actions runners.
        prior_dir = CACHE_DIR / f"season_{CURRENT_SEASON - 1}"
        prior_dir.mkdir(parents=True, exist_ok=True)
        for fname, ep in [
            ("player_season.json", f"/stats/player/season?season={CURRENT_SEASON - 1}"),
            ("ratings_adjusted.json", f"/ratings/adjusted?season={CURRENT_SEASON - 1}"),
        ]:
            fp = prior_dir / fname
            if not fp.exists():
                save_json(fp, cbbd_get(ep))
                print(f"  [saved prior] {fname}", flush=True)

    fetch_season_bundle(CURRENT_SEASON, force=True, is_current=True)
    fetch_espn_live_slate()

    info_after = cbbd_get("/info")
    print(
        f"\nDone! CBBD Remaining Calls: {info_after.get('remainingCalls')}/{info_after.get('monthlyLimit')}",
        flush=True,
    )


if __name__ == "__main__":
    main()
