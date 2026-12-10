"""
Data acquisition module for NHLML.
Fetches and caches:
  1. MoneyPuck team game-by-game advanced analytics (all_teams.csv)
  2. MoneyPuck regular-season individual goalie summaries (2018-19 through 2026-27)
  3. Official NHL API per-game goalie logs (2019-20 through 2026-27)
  4. Official NHL API per-game team results (2019-20 through 2026-27) for exact shootout/OT winners
  5. Official NHL API live standings and upcoming game schedule
"""

from __future__ import annotations

import argparse
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

ROOT_DIR = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT_DIR / "data" / "nhl" / "raw"
RAW_DIR.mkdir(parents=True, exist_ok=True)

HEADERS = {
    "User-Agent": "NHLML-Pipeline/1.0 (https://github.com/lgdsbrand/NHLML)",
    "Accept": "application/json, text/csv, */*",
}

CURRENT_SEASON_START = 2026  # 2026-27 season
HISTORICAL_SEASONS = list(range(2019, CURRENT_SEASON_START + 1))  # 2019..2026
GOALIE_SUMMARY_SEASONS = list(range(2018, CURRENT_SEASON_START + 1))  # 2018..2026 (2018 = prior for 2019)

TEAM_ABBREV_MAP: dict[str, str] = {
    "T.B": "TBL",
    "N.J": "NJD",
    "S.J": "SJS",
    "L.A": "LAK",
    "PHX": "ARI",
    "ATL": "WPG",
}


def normalize_team(abbrev: str | None) -> str:
    if not abbrev:
        return ""
    s = str(abbrev).strip().upper()
    return TEAM_ABBREV_MAP.get(s, s)


def _is_fresh(path: Path, max_age_hours: float) -> bool:
    if not path.exists() or path.stat().st_size == 0:
        return False
    age_hours = (time.time() - path.stat().st_mtime) / 3600.0
    return age_hours < max_age_hours


def _download_file(url: str, dest: Path, max_age_hours: float, force: bool = False) -> Path:
    if not force and _is_fresh(dest, max_age_hours):
        print(f"  [cache] {dest.name}")
        return dest
    print(f"  [fetch] {url} -> {dest.name}")
    resp = requests.get(url, headers=HEADERS, timeout=60)
    resp.raise_for_status()
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_bytes(resp.content)
    tmp.replace(dest)
    return dest


def _fetch_nhl_paginated(
    endpoint: str,
    season_id: int,
    sort_spec: list[dict[str, str]],
    page_size: int = 100,
) -> list[dict[str, Any]]:
    """Fetch all regular-season per-game rows from NHL stats REST API with deterministic pagination."""
    base_url = f"https://api.nhle.com/stats/rest/en/{endpoint}"
    cayenne = f"seasonId={season_id} and gameTypeId=2"
    sort_json = json.dumps(sort_spec)

    def fetch_page(start: int) -> dict[str, Any]:
        params = {
            "isAggregate": "false",
            "isGame": "true",
            "start": start,
            "limit": page_size,
            "sort": sort_json,
            "cayenneExp": cayenne,
        }
        for attempt in range(4):
            try:
                r = requests.get(base_url, params=params, headers=HEADERS, timeout=30)
                r.raise_for_status()
                return r.json()
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(0.8 * (attempt + 1))
        return {"data": [], "total": 0}

    first = fetch_page(0)
    total = int(first.get("total", 0))
    rows = list(first.get("data", []))
    if total <= len(rows):
        return rows

    starts = list(range(page_size, total, page_size))
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(fetch_page, s): s for s in starts}
        for fut in as_completed(futures):
            rows.extend(fut.result().get("data", []))
    return rows


def fetch_moneypuck_teams(force: bool = False) -> Path:
    url = "https://moneypuck.com/moneypuck/playerData/careers/gameByGame/all_teams.csv"
    return _download_file(url, RAW_DIR / "all_teams.csv", max_age_hours=6.0, force=force)


def fetch_moneypuck_goalies(force: bool = False) -> dict[int, Path]:
    paths: dict[int, Path] = {}
    for yr in GOALIE_SUMMARY_SEASONS:
        url = f"https://moneypuck.com/moneypuck/playerData/seasonSummary/{yr}/regular/goalies.csv"
        max_age = 6.0 if yr == CURRENT_SEASON_START else 24.0 * 365.0
        paths[yr] = _download_file(url, RAW_DIR / f"mp_goalies_{yr}.csv", max_age_hours=max_age, force=force)
    return paths


def fetch_nhl_goalie_logs(force: bool = False) -> dict[int, Path]:
    paths: dict[int, Path] = {}
    for yr in HISTORICAL_SEASONS:
        season_id = int(f"{yr}{yr + 1}")
        dest = RAW_DIR / f"nhl_goalie_logs_{season_id}.json"
        max_age = 4.0 if yr == CURRENT_SEASON_START else 24.0 * 365.0
        if not force and _is_fresh(dest, max_age):
            print(f"  [cache] {dest.name}")
            paths[yr] = dest
            continue
        print(f"  [fetch] NHL goalie game logs {season_id}...")
        rows = _fetch_nhl_paginated(
            "goalie/summary",
            season_id,
            sort_spec=[
                {"property": "gameId", "direction": "ASC"},
                {"property": "playerId", "direction": "ASC"},
            ],
        )
        dest.write_text(json.dumps(rows))
        print(f"    -> {len(rows):,} goalie game rows saved")
        paths[yr] = dest
    return paths


def fetch_nhl_team_logs(force: bool = False) -> dict[int, Path]:
    paths: dict[int, Path] = {}
    for yr in HISTORICAL_SEASONS:
        season_id = int(f"{yr}{yr + 1}")
        dest = RAW_DIR / f"nhl_team_logs_{season_id}.json"
        max_age = 4.0 if yr == CURRENT_SEASON_START else 24.0 * 365.0
        if not force and _is_fresh(dest, max_age):
            print(f"  [cache] {dest.name}")
            paths[yr] = dest
            continue
        print(f"  [fetch] NHL team game logs {season_id}...")
        rows = _fetch_nhl_paginated(
            "team/summary",
            season_id,
            sort_spec=[
                {"property": "gameId", "direction": "ASC"},
                {"property": "teamId", "direction": "ASC"},
            ],
        )
        dest.write_text(json.dumps(rows))
        print(f"    -> {len(rows):,} team game rows saved")
        paths[yr] = dest
    return paths


def fetch_live_nhl_context(force: bool = False) -> tuple[Path, Path]:
    today_et = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    standings_path = _download_file(
        "https://api-web.nhle.com/v1/standings/now",
        RAW_DIR / "nhl_standings.json",
        max_age_hours=1.0,
        force=force,
    )
    schedule_path = _download_file(
        f"https://api-web.nhle.com/v1/schedule/{today_et}",
        RAW_DIR / "nhl_schedule.json",
        max_age_hours=1.0,
        force=force,
    )
    return standings_path, schedule_path


def fetch_all(force: bool = False) -> None:
    print("=== Fetching MoneyPuck team game-by-game CSV ===")
    fetch_moneypuck_teams(force=force)
    print("=== Fetching MoneyPuck goalie seasonal CSVs (2018-2026) ===")
    fetch_moneypuck_goalies(force=force)
    print("=== Fetching NHL API goalie per-game logs (2019-2026) ===")
    fetch_nhl_goalie_logs(force=force)
    print("=== Fetching NHL API team per-game logs (2019-2026) ===")
    fetch_nhl_team_logs(force=force)
    print("=== Fetching NHL API live standings & schedule ===")
    fetch_live_nhl_context(force=force)
    print("=== Data fetch complete ===")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch NHLML raw datasets.")
    parser.add_argument("--force", action="store_true", help="Force re-download of all cached files.")
    args = parser.parse_args()
    fetch_all(force=args.force)
