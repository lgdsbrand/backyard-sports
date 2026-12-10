"""
ESPN NHL DraftKings Sportsbook Odds fetcher & normalizer.

Fetches:
  - Live DraftKings Moneylines, Puck Line Spreads (-1.5/+1.5), and Over/Under Totals
    for upcoming games (today + next 2 days) directly from ESPN scoreboard API.
  - Historical 2026-27 closing DraftKings odds (for yesterday's outcomes, Snapshot
    W-L/Units tracking, and team ATS & O/U betting splits) from ESPN scoreboard +
    core odds API, cached cleanly in data/raw/espn_odds_20262027.json.
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from fetch_data import HEADERS, RAW_DIR, normalize_team

ESPN_ABBREV_MAP: dict[str, str] = {
    "NJ": "NJD",
    "LA": "LAK",
    "SJ": "SJS",
    "TB": "TBL",
    "UTAH": "UTA",
    "MON": "MTL",
    "CLB": "CBJ",
    "NAS": "NSH",
    "CAL": "CGY",
    "WAS": "WSH",
    "WIN": "WPG",
    "VEG": "VGK",
    "PHX": "ARI",
    "ARZ": "ARI",
}


def normalize_espn_team(abbrev: str | None) -> str:
    if not abbrev:
        return ""
    s = str(abbrev).strip().upper()
    s = ESPN_ABBREV_MAP.get(s, s)
    return normalize_team(s)


def _parse_american(val: Any) -> int | None:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        if val == 0:
            return None
        return int(round(val))
    s = str(val).strip().upper()
    if s in {"EVEN", "EV", "PK"}:
        return 100
    try:
        return int(round(float(s.replace("+", ""))))
    except ValueError:
        return None


def american_to_implied_prob(odds: int | None) -> float | None:
    if odds is None or odds == 0:
        return None
    if odds < 0:
        return (-odds) / (-odds + 100.0)
    return 100.0 / (odds + 100.0)


def devig_two_way(odds_a: int | None, odds_b: int | None) -> tuple[float | None, float | None]:
    """Convert two-way American odds into vig-free implied probabilities."""
    pa = american_to_implied_prob(odds_a)
    pb = american_to_implied_prob(odds_b)
    if pa is None or pb is None or (pa + pb) <= 0:
        return pa, pb
    tot = pa + pb
    return pa / tot, pb / tot


def _parse_scoreboard_odds(o0: dict[str, Any]) -> dict[str, Any]:
    """Extract normalized DraftKings line from ESPN scoreboard competition.odds[0]."""
    ml = o0.get("moneyline") or {}
    ps = o0.get("pointSpread") or {}
    tot = o0.get("total") or {}

    home_ml = _parse_american(((ml.get("home") or {}).get("close") or {}).get("odds"))
    away_ml = _parse_american(((ml.get("away") or {}).get("close") or {}).get("odds"))
    home_open_ml = _parse_american(((ml.get("home") or {}).get("open") or {}).get("odds"))
    away_open_ml = _parse_american(((ml.get("away") or {}).get("open") or {}).get("odds"))

    if home_ml is None:
        home_ml = _parse_american((o0.get("homeTeamOdds") or {}).get("moneyLine"))
    if away_ml is None:
        away_ml = _parse_american((o0.get("awayTeamOdds") or {}).get("moneyLine"))

    home_spread_str = ((ps.get("home") or {}).get("close") or {}).get("line")
    home_spread = float(home_spread_str) if home_spread_str is not None else (
        float(o0["spread"]) if o0.get("spread") is not None else None
    )
    home_spread_odds = _parse_american(((ps.get("home") or {}).get("close") or {}).get("odds"))
    away_spread_odds = _parse_american(((ps.get("away") or {}).get("close") or {}).get("odds"))

    ou_val = o0.get("overUnder")
    over_under = float(ou_val) if ou_val is not None else None
    over_odds = _parse_american(((tot.get("over") or {}).get("close") or {}).get("odds"))
    under_odds = _parse_american(((tot.get("under") or {}).get("close") or {}).get("odds"))
    if over_odds is None:
        over_odds = _parse_american(o0.get("overOdds"))
    if under_odds is None:
        under_odds = _parse_american(o0.get("underOdds"))

    return _finalize_odds_record(
        provider=(o0.get("provider") or {}).get("name", "DraftKings"),
        details=o0.get("details", ""),
        home_ml=home_ml,
        away_ml=away_ml,
        home_open_ml=home_open_ml,
        away_open_ml=away_open_ml,
        home_spread=home_spread,
        home_spread_odds=home_spread_odds,
        away_spread_odds=away_spread_odds,
        over_under=over_under,
        over_odds=over_odds,
        under_odds=under_odds,
    )


def _parse_core_odds(item: dict[str, Any]) -> dict[str, Any]:
    """Extract normalized DraftKings closing/current line from ESPN core event odds."""
    hto = item.get("homeTeamOdds") or {}
    ato = item.get("awayTeamOdds") or {}

    home_ml = _parse_american(hto.get("moneyLine")) or _parse_american(
        ((hto.get("close") or {}).get("moneyLine") or {}).get("american")
    )
    away_ml = _parse_american(ato.get("moneyLine")) or _parse_american(
        ((ato.get("close") or {}).get("moneyLine") or {}).get("american")
    )
    home_open_ml = _parse_american(((hto.get("open") or {}).get("moneyLine") or {}).get("american"))
    away_open_ml = _parse_american(((ato.get("open") or {}).get("moneyLine") or {}).get("american"))

    home_spread = float(item["spread"]) if item.get("spread") is not None else None
    home_spread_odds = _parse_american(hto.get("spreadOdds")) or _parse_american(
        ((hto.get("close") or {}).get("spread") or {}).get("american")
    )
    away_spread_odds = _parse_american(ato.get("spreadOdds")) or _parse_american(
        ((ato.get("close") or {}).get("spread") or {}).get("american")
    )

    over_under = float(item["overUnder"]) if item.get("overUnder") is not None else None
    over_odds = _parse_american(item.get("overOdds"))
    under_odds = _parse_american(item.get("underOdds"))

    return _finalize_odds_record(
        provider=(item.get("provider") or {}).get("name", "DraftKings"),
        details=item.get("details", ""),
        home_ml=home_ml,
        away_ml=away_ml,
        home_open_ml=home_open_ml,
        away_open_ml=away_open_ml,
        home_spread=home_spread,
        home_spread_odds=home_spread_odds,
        away_spread_odds=away_spread_odds,
        over_under=over_under,
        over_odds=over_odds,
        under_odds=under_odds,
    )


def _finalize_odds_record(
    provider: str,
    details: str,
    home_ml: int | None,
    away_ml: int | None,
    home_open_ml: int | None,
    away_open_ml: int | None,
    home_spread: float | None,
    home_spread_odds: int | None,
    away_spread_odds: int | None,
    over_under: float | None,
    over_odds: int | None,
    under_odds: int | None,
) -> dict[str, Any]:
    h_raw = american_to_implied_prob(home_ml)
    a_raw = american_to_implied_prob(away_ml)
    h_novig, a_novig = devig_two_way(home_ml, away_ml)
    o_novig, u_novig = devig_two_way(over_odds or -110, under_odds or -110)

    return {
        "provider": provider or "DraftKings",
        "details": details or "",
        "homeML": home_ml,
        "awayML": away_ml,
        "homeOpenML": home_open_ml,
        "awayOpenML": away_open_ml,
        "homeImpliedProb": round(h_raw * 100.0, 1) if h_raw is not None else None,
        "awayImpliedProb": round(a_raw * 100.0, 1) if a_raw is not None else None,
        "homeNoVigProb": round(h_novig * 100.0, 1) if h_novig is not None else None,
        "awayNoVigProb": round(a_novig * 100.0, 1) if a_novig is not None else None,
        "homeSpread": home_spread,
        "awaySpread": (-home_spread) if home_spread is not None else None,
        "homeSpreadOdds": home_spread_odds,
        "awaySpreadOdds": away_spread_odds,
        "overUnder": over_under,
        "overOdds": over_odds if over_odds is not None else (-110 if over_under is not None else None),
        "underOdds": under_odds if under_odds is not None else (-110 if over_under is not None else None),
        "overNoVigProb": round(o_novig * 100.0, 1) if over_under is not None and o_novig is not None else None,
        "underNoVigProb": round(u_novig * 100.0, 1) if over_under is not None and u_novig is not None else None,
    }


def _fetch_core_event_odds(event_id: str) -> dict[str, Any] | None:
    url = f"https://sports.core.api.espn.com/v2/sports/hockey/leagues/nhl/events/{event_id}/competitions/{event_id}/odds"
    for attempt in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=15)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            items = r.json().get("items", [])
            if not items:
                return None
            return _parse_core_odds(items[0])
        except Exception:
            if attempt == 2:
                return None
            time.sleep(0.4 * (attempt + 1))
    return None


def fetch_espn_odds_for_date(date_str: str) -> dict[str, dict[str, Any]]:
    """
    Fetch DraftKings odds for all NHL games on a given date (YYYY-MM-DD).
    Returns dict keyed by 'YYYY-MM-DD|AWAY|HOME'.
    """
    ymd = date_str.replace("-", "")
    url = f"https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard?dates={ymd}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        r.raise_for_status()
        data = r.json()
    except Exception:
        return {}

    out: dict[str, dict[str, Any]] = {}
    need_core: list[tuple[str, str]] = []

    for ev in data.get("events", []):
        comps = ev.get("competitions") or []
        if not comps:
            continue
        comp = comps[0]
        # Skip preseason / non-regular if type == 1
        season_type = (ev.get("season") or {}).get("type", 2)
        if season_type not in (2, 3):
            continue

        teams = {c["homeAway"]: normalize_espn_team(c["team"]["abbreviation"]) for c in comp.get("competitors", [])}
        away = teams.get("away", "")
        home = teams.get("home", "")
        if not away or not home:
            continue
        key = f"{date_str}|{away}|{home}"

        odds_list = comp.get("odds") or []
        if odds_list:
            parsed = _parse_scoreboard_odds(odds_list[0])
            if parsed["homeML"] is not None or parsed["overUnder"] is not None:
                out[key] = parsed
                continue
        need_core.append((key, str(ev["id"])))

    if need_core:
        with ThreadPoolExecutor(max_workers=10) as pool:
            futs = {pool.submit(_fetch_core_event_odds, ev_id): key for key, ev_id in need_core}
            for fut in as_completed(futs):
                key = futs[fut]
                res = fut.result()
                if res is not None and (res["homeML"] is not None or res["overUnder"] is not None):
                    out[key] = res

    return out


def fetch_season_and_upcoming_odds(
    historical_dates: list[str],
    upcoming_dates: list[str],
    force_refresh_recent: bool = True,
) -> dict[str, dict[str, Any]]:
    """
    Fetch and cache DraftKings odds for:
      - All 2026-27 completed dates (cached permanently once fetched)
      - Recent (last 2 days) & upcoming dates (always refreshed live)
    Returns dict keyed by 'YYYY-MM-DD|AWAY|HOME'.
    """
    cache_path = RAW_DIR / "espn_odds_20262027.json"
    cache: dict[str, Any] = {"fetchedDates": [], "games": {}}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text())
        except Exception:
            cache = {"fetchedDates": [], "games": {}}

    fetched_dates: set[str] = set(cache.get("fetchedDates", []))
    games_map: dict[str, dict[str, Any]] = dict(cache.get("games", {}))

    recent_cutoff = sorted(historical_dates)[-2:] if len(historical_dates) >= 2 else historical_dates
    refresh_set = set(upcoming_dates) | (set(recent_cutoff) if force_refresh_recent else set())
    all_needed = sorted(set(historical_dates) | set(upcoming_dates))
    to_fetch = [d for d in all_needed if (d not in fetched_dates) or (d in refresh_set)]

    if to_fetch:
        print(f"Fetching ESPN DraftKings odds for {len(to_fetch)} dates ({to_fetch[0]} .. {to_fetch[-1]})...")
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = {pool.submit(fetch_espn_odds_for_date, d): d for d in to_fetch}
            for fut in as_completed(futs):
                d = futs[fut]
                day_odds = fut.result()
                games_map.update(day_odds)
                if d not in upcoming_dates and d not in recent_cutoff:
                    fetched_dates.add(d)

        cache_path.write_text(
            json.dumps({"fetchedDates": sorted(fetched_dates), "games": games_map})
        )
        print(f"  Cached {len(games_map):,} DraftKings NHL game odds lines.")
    else:
        print(f"  [cache] Loaded {len(games_map):,} DraftKings NHL game odds lines.")

    return games_map


if __name__ == "__main__":
    # Quick smoke test on Dec 8 - Dec 11
    res = fetch_season_and_upcoming_odds(["2026-12-08"], ["2026-12-09", "2026-12-10", "2026-12-11"])
    for k in sorted(res.keys()):
        o = res[k]
        print(f"{k:22s} | ML {o['awayML']}/{o['homeML']} | Spread {o['homeSpread']} ({o['homeSpreadOdds']}) | O/U {o['overUnder']} ({o['overOdds']}/{o['underOdds']})")
