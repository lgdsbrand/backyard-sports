"""
NHLML Player Props Pipeline
===========================
Fetches live 2026-27 NHL per-game skater stats (summary + realtime),
multi-season H2H logs (2024-25 through 2026-27), local goalie game logs,
active NHL rosters/headshots, and live ESPN DraftKings player prop odds
and injury reports.

Computes:
  1. 32-Team Opponent Defense vs Position Rankings (All, C, LW, RW, D, G)
     for Goals, Assists, Points, Shots on Goal, Hits, Blocked Shots, Saves
  2. Per-player compact game logs (2026-27 + multi-season H2H)
  3. Calibrated Poisson / Negative Binomial / Normal player prop Chance%
     factoring recent form, season rate, home/away, opponent Defense vs Pos,
     and projected opposing starting goalie GSAx/60
  4. Flattened Player Props table rows across all requested markets
     (SOG, Points, Goals, Assists, Blocks, Hits, PIM, TOI, SOG+BS, P+PIM,
     and Goalie Saves — intentionally excluding Power Play Points)

Writes:
  - data/outputs/player_props.json
  - web/public/data/player_props.json
"""

from __future__ import annotations

import json
import math
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import requests
from scipy.stats import nbinom, norm, poisson

from espn_odds import ESPN_ABBREV_MAP as ESPN_TO_NHL

ROOT_DIR = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT_DIR / "data" / "nhl" / "raw"
OUT_DIR = ROOT_DIR / "data" / "nhl" / "outputs"
WEB_DATA_DIR = ROOT_DIR / "web" / "public" / "data" / "nhl"

NHL_STATS_BASE = "https://api.nhle.com/stats/rest/en"
NHL_WEB_BASE = "https://api-web.nhle.com/v1"
ESPN_SITE_BASE = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl"
ESPN_CORE_BASE = "https://sports.core.api.espn.com/v2/sports/hockey/leagues/nhl"

CURRENT_SEASON = 20262027
H2H_START_SEASON = 20242025
H2H_END_SEASON = 20252026

# Reverse NHL -> ESPN team slug map for roster lookups
NHL_TO_ESPN_SLUG: dict[str, str] = {
    "ANA": "ana", "BOS": "bos", "BUF": "buf", "CAR": "car",
    "CBJ": "cbj", "CGY": "cgy", "CHI": "chi", "COL": "col",
    "DAL": "dal", "DET": "det", "EDM": "edm", "FLA": "fla",
    "LAK": "la",  "MIN": "min", "MTL": "mtl", "NJD": "nj",
    "NSH": "nsh", "NYI": "nyi", "NYR": "nyr", "OTT": "ott",
    "PHI": "phi", "PIT": "pit", "SEA": "sea", "SJS": "sj",
    "STL": "stl", "TBL": "tb",  "TOR": "tor", "UTA": "utah",
    "VAN": "van", "VGK": "vgk", "WPG": "wpg", "WSH": "wsh",
}

TEAM_ALIAS = {
    "LA": "LAK", "L.A": "LAK", "NJ": "NJD", "N.J": "NJD",
    "SJ": "SJS", "S.J": "SJS", "TB": "TBL", "T.B": "TBL",
    "UTAH": "UTA", "ARI": "UTA", "PHX": "UTA",
}

# Market definitions (NO Power Play Points per user request)
SKATER_MARKETS: list[dict[str, Any]] = [
    {"key": "sog",    "label": "Shots On Goal", "short": "SOG",    "defStat": "shots",        "step": 1.0, "defaultLines": [0.5, 1.5, 2.5, 3.5]},
    {"key": "points", "label": "Points",        "short": "Points", "defStat": "points",       "step": 1.0, "defaultLines": [0.5, 1.5]},
    {"key": "goals",  "label": "Goals",         "short": "Goals",  "defStat": "goals",        "step": 1.0, "defaultLines": [0.5]},
    {"key": "assists","label": "Assists",       "short": "Assists","defStat": "assists",      "step": 1.0, "defaultLines": [0.5]},
    {"key": "blocks", "label": "Blocked Shots", "short": "Blocks", "defStat": "blockedShots", "step": 1.0, "defaultLines": [0.5, 1.5]},
    {"key": "hits",   "label": "Hits",          "short": "Hits",   "defStat": "hits",         "step": 1.0, "defaultLines": [0.5, 1.5, 2.5]},
    {"key": "pim",    "label": "Penalty Mins",  "short": "PIM",    "defStat": "hits",         "step": 1.0, "defaultLines": [0.5]},
    {"key": "toi",    "label": "Time On Ice",   "short": "TOI",    "defStat": "shots",        "step": 0.5, "defaultLines": []},
    {"key": "sog_bs", "label": "SOG + Blocks",  "short": "SOG+BS", "defStat": "shots",        "step": 1.0, "defaultLines": [2.5, 3.5]},
    {"key": "p_pim",  "label": "Points + PIM",  "short": "P+PIM",  "defStat": "points",       "step": 1.0, "defaultLines": [0.5, 1.5]},
]

GOALIE_MARKET = {
    "key": "saves", "label": "Goalie Saves", "short": "Saves", "defStat": "saves", "step": 1.0,
}

POS_MAP = {"C": "C", "L": "LW", "LW": "LW", "R": "RW", "RW": "RW", "D": "D", "G": "G"}


def make_session() -> requests.Session:
    s = requests.Session()
    adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16, max_retries=2)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    s.headers.update({"User-Agent": "NHLML/1.0"})
    return s


def norm_team(code: str | None) -> str:
    if not code:
        return ""
    c = str(code).upper().strip()
    c = ESPN_TO_NHL.get(c, c)
    return TEAM_ALIAS.get(c, c)


def norm_name(name: str | None) -> str:
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode("ascii")
    s = s.lower().strip()
    s = re.sub(r"\b(jr|sr|ii|iii|iv)\b\.?", "", s)
    s = re.sub(r"[^a-z\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_american(val: Any) -> int | None:
    if val is None:
        return None
    s = str(val).strip().upper()
    if s in ("", "NONE", "NULL"):
        return None
    if s in ("EVEN", "EV"):
        return 100
    try:
        return int(float(s.replace("+", "")))
    except ValueError:
        return None


def american_to_implied(odds: int | None) -> float | None:
    if odds is None or odds == 0:
        return None
    if odds > 0:
        return 100.0 / (odds + 100.0)
    return abs(odds) / (abs(odds) + 100.0)


def prob_to_fair_american(p: float) -> int:
    p = max(0.02, min(0.98, p))
    if p >= 0.5:
        return -int(round(100.0 * p / (1.0 - p)))
    return int(round(100.0 * (1.0 - p) / p))


def _fetch_nhl_paginated_chunk(
    session: requests.Session,
    endpoint: str,
    cayenne: str,
) -> list[dict[str, Any]]:
    """Fetch all pages for a Cayenne query known to be < 10,000 rows."""
    sort_param = json.dumps([
        {"property": "gameId", "direction": "ASC"},
        {"property": "playerId", "direction": "ASC"},
    ])
    url = f"{NHL_STATS_BASE}/skater/{endpoint}"
    rows: list[dict[str, Any]] = []
    start = 0
    limit = 100
    total = None
    while True:
        params = {
            "isAggregate": "false",
            "isGame": "true",
            "cayenneExp": cayenne,
            "start": start,
            "limit": limit,
            "sort": sort_param,
        }
        resp = session.get(url, params=params, timeout=20)
        resp.raise_for_status()
        payload = resp.json()
        data = payload.get("data", [])
        if total is None:
            total = int(payload.get("total", 0))
        if not data:
            break
        rows.extend(data)
        start += len(data)
        if start >= total:
            break
    return rows


def fetch_season_skater_logs(endpoint: str, force: bool = False) -> list[dict[str, Any]]:
    """
    Fetch complete 2026-27 regular-season per-game skater logs (`summary` or `realtime`)
    using 10-day date chunks to stay well under NHL API's 10,000-row query cap.
    """
    cache_path = RAW_DIR / f"nhl_skater_{endpoint}_{CURRENT_SEASON}.json"
    if cache_path.exists() and not force:
        age_hours = (time.time() - cache_path.stat().st_mtime) / 3600.0
        if age_hours < 6.0:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            print(f"  [cache] skater/{endpoint}: {len(data):,} rows")
            return data

    # Build 10-day windows from 2026-10-01 to today_et + 1 day
    today_et = datetime.now(ZoneInfo("America/New_York")).date()
    start_dt = date(2026, 10, 1)
    end_dt = today_et + timedelta(days=1)
    windows: list[tuple[str, str]] = []
    cur = start_dt
    while cur <= end_dt:
        nxt = min(cur + timedelta(days=9), end_dt)
        windows.append((cur.isoformat(), nxt.isoformat()))
        cur = nxt + timedelta(days=1)

    session = make_session()
    all_rows: list[dict[str, Any]] = []

    def fetch_window(w: tuple[str, str]) -> list[dict[str, Any]]:
        d0, d1 = w
        cayenne = (
            f'seasonId={CURRENT_SEASON} and gameTypeId=2 '
            f'and gameDate>="{d0}" and gameDate<="{d1}"'
        )
        return _fetch_nhl_paginated_chunk(session, endpoint, cayenne)

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(fetch_window, w) for w in windows]
        for f in as_completed(futs):
            all_rows.extend(f.result())

    # Deduplicate by (gameId, playerId)
    dedup: dict[tuple[int, int], dict[str, Any]] = {}
    for r in all_rows:
        key = (int(r["gameId"]), int(r["playerId"]))
        dedup[key] = r
    rows = list(dedup.values())

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(rows), encoding="utf-8")
    print(f"  [fresh] skater/{endpoint}: {len(rows):,} rows across {len(windows)} windows")
    return rows


def fetch_h2h_skater_logs(
    matchup_pairs: list[tuple[str, str]],
    force: bool = False,
) -> dict[tuple[int, int], dict[str, Any]]:
    """
    Fetch 2024-25 and 2025-26 H2H skater logs (summary + realtime) only for
    the (team, opponent) pairs playing on the upcoming slate.
    """
    today_et_str = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    cache_path = RAW_DIR / f"nhl_skater_h2h_cache_{today_et_str}.json"
    if cache_path.exists() and not force:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        cached_pairs = set(tuple(p) for p in raw.get("pairs", []))
        if set(matchup_pairs).issubset(cached_pairs):
            print(f"  [cache] H2H skater rows: {len(raw.get('rows', [])):,}")
            return {(int(r["gameId"]), int(r["playerId"])): r for r in raw.get("rows", [])}

    session = make_session()
    summary_map: dict[tuple[int, int], dict[str, Any]] = {}
    realtime_map: dict[tuple[int, int], dict[str, Any]] = {}

    def fetch_pair(endpoint: str, team: str, opp: str) -> tuple[str, list[dict[str, Any]]]:
        cayenne = (
            f'seasonId>={H2H_START_SEASON} and seasonId<={H2H_END_SEASON} '
            f'and gameTypeId=2 and teamAbbrev="{team}" and opponentTeamAbbrev="{opp}"'
        )
        return endpoint, _fetch_nhl_paginated_chunk(session, endpoint, cayenne)

    tasks: list[tuple[str, str, str]] = []
    for team, opp in matchup_pairs:
        tasks.append(("summary", team, opp))
        tasks.append(("realtime", team, opp))

    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(fetch_pair, ep, t, o) for ep, t, o in tasks]
        for f in as_completed(futs):
            ep, rows = f.result()
            target = summary_map if ep == "summary" else realtime_map
            for r in rows:
                target[(int(r["gameId"]), int(r["playerId"]))] = r

    merged: dict[tuple[int, int], dict[str, Any]] = {}
    for key, srow in summary_map.items():
        rrow = realtime_map.get(key, {})
        merged[key] = {
            "gameId": int(srow["gameId"]),
            "gameDate": str(srow["gameDate"])[:10],
            "playerId": int(srow["playerId"]),
            "skaterFullName": srow.get("skaterFullName", ""),
            "teamAbbrev": norm_team(srow.get("teamAbbrev")),
            "opponentTeamAbbrev": norm_team(srow.get("opponentTeamAbbrev")),
            "homeRoad": srow.get("homeRoad", "H"),
            "positionCode": POS_MAP.get(str(srow.get("positionCode", "C")).upper(), "C"),
            "goals": int(srow.get("goals") or 0),
            "assists": int(srow.get("assists") or 0),
            "points": int(srow.get("points") or 0),
            "shots": int(srow.get("shots") or 0),
            "pim": int(srow.get("penaltyMinutes") or 0),
            "toi": round(float(srow.get("timeOnIcePerGame") or 0.0) / 60.0, 1),
            "hits": int(rrow.get("hits") or 0),
            "blocks": int(rrow.get("blockedShots") or 0),
        }

    cache_path.write_text(
        json.dumps({"pairs": [list(p) for p in matchup_pairs], "rows": list(merged.values())}),
        encoding="utf-8",
    )
    print(f"  [fresh] H2H skater rows (2024-26): {len(merged):,} across {len(matchup_pairs)} team-opp pairs")
    return merged


def fetch_active_nhl_rosters(teams: list[str]) -> dict[str, dict[int, dict[str, Any]]]:
    """Fetch active NHL rosters (headshots, positions, names) for all teams on the slate."""
    session = make_session()
    rosters: dict[str, dict[int, dict[str, Any]]] = {}

    def fetch_one(team: str) -> tuple[str, dict[int, dict[str, Any]]]:
        url = f"{NHL_WEB_BASE}/roster/{team}/current"
        out: dict[int, dict[str, Any]] = {}
        try:
            r = session.get(url, timeout=15)
            r.raise_for_status()
            d = r.json()
            for grp in ("forwards", "defensemen", "goalies"):
                for p in d.get(grp, []):
                    pid = int(p["id"])
                    first = p.get("firstName", {}).get("default", "")
                    last = p.get("lastName", {}).get("default", "")
                    pos_raw = str(p.get("positionCode", "C")).upper()
                    out[pid] = {
                        "playerId": pid,
                        "name": f"{first} {last}".strip(),
                        "position": POS_MAP.get(pos_raw, "C"),
                        "headshot": p.get("headshot", f"https://assets.nhle.com/mugs/nhl/{CURRENT_SEASON}/{team}/{pid}.png"),
                        "sweaterNumber": p.get("sweaterNumber"),
                        "team": team,
                    }
        except Exception as exc:
            print(f"  [warn] roster fetch failed for {team}: {exc}")
        return team, out

    with ThreadPoolExecutor(max_workers=10) as pool:
        for team, data in pool.map(fetch_one, teams):
            rosters[team] = data
    return rosters


def fetch_espn_props_and_injuries(
    upcoming_games: list[dict[str, Any]],
) -> tuple[dict[tuple[str, str, str], dict[str, list[dict[str, Any]]]], dict[int, dict[str, list[dict[str, Any]]]]]:
    """
    Fetch live ESPN DraftKings player prop odds & injury lists for upcoming games.

    Returns:
      - props_by_player: keyed by (date, teamAbbrev, normPlayerName) ->
            { marketKey: [ { line, overOdds, underOdds, openOverOdds, isPrimary } ] }
      - injuries_by_game_id: keyed by nhl gameId ->
            { "away": [...], "home": [...] }
    """
    session = make_session()
    dates = sorted(set(g["date"] for g in upcoming_games))
    teams_involved = sorted(set([g["awayTeam"] for g in upcoming_games] + [g["homeTeam"] for g in upcoming_games]))

    # 1. Build ESPN athleteId -> (fullName, nhlTeam) map via fast team roster endpoints
    espn_athletes: dict[str, tuple[str, str]] = {}

    def fetch_espn_roster(nhl_team: str) -> list[tuple[str, str, str]]:
        slug = NHL_TO_ESPN_SLUG.get(nhl_team, nhl_team.lower())
        out: list[tuple[str, str, str]] = []
        try:
            r = session.get(f"{ESPN_SITE_BASE}/teams/{slug}/roster", timeout=12)
            if r.status_code == 200:
                for grp in r.json().get("athletes", []):
                    for item in grp.get("items", []):
                        aid = str(item.get("id", ""))
                        fname = item.get("fullName") or item.get("displayName") or ""
                        if aid and fname:
                            out.append((aid, fname, nhl_team))
        except Exception:
            pass
        return out

    with ThreadPoolExecutor(max_workers=10) as pool:
        for res in pool.map(fetch_espn_roster, teams_involved):
            for aid, fname, tcode in res:
                espn_athletes[aid] = (fname, tcode)

    # 2. Match upcoming NHL games to ESPN eventIds via scoreboard
    espn_event_map: dict[tuple[str, str, str], tuple[str, dict[str, Any]]] = {}
    for dstr in dates:
        ymd = dstr.replace("-", "")
        try:
            sb = session.get(f"{ESPN_SITE_BASE}/scoreboard", params={"dates": ymd}, timeout=12).json()
            for ev in sb.get("events", []):
                eid = str(ev.get("id", ""))
                comps = ev.get("competitions", [])
                if not comps:
                    continue
                away_t, home_t = "", ""
                for c in comps[0].get("competitors", []):
                    abbr = norm_team(c.get("team", {}).get("abbreviation"))
                    if c.get("homeAway") == "home":
                        home_t = abbr
                    else:
                        away_t = abbr
                if away_t and home_t:
                    espn_event_map[(dstr, away_t, home_t)] = (eid, ev)
        except Exception as exc:
            print(f"  [warn] ESPN scoreboard failed for {dstr}: {exc}")

    # 3. Concurrently fetch propBets + summary (injuries) for each matched upcoming game
    props_by_player: dict[tuple[str, str, str], dict[str, list[dict[str, Any]]]] = {}
    injuries_by_game: dict[int, dict[str, list[dict[str, Any]]]] = {}

    def fetch_game_espn(game: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
        key = (game["date"], game["awayTeam"], game["homeTeam"])
        matched = espn_event_map.get(key)
        if not matched:
            return game, [], {}
        eid = matched[0]
        prop_items: list[dict[str, Any]] = []
        summary_data: dict[str, Any] = {}
        try:
            pb_url = f"{ESPN_CORE_BASE}/events/{eid}/competitions/{eid}/odds/100/propBets"
            r = session.get(pb_url, params={"limit": 1000}, timeout=15)
            if r.status_code == 200:
                prop_items = r.json().get("items", [])
        except Exception:
            pass
        try:
            sr = session.get(f"{ESPN_SITE_BASE}/summary", params={"event": eid}, timeout=12)
            if sr.status_code == 200:
                summary_data = sr.json()
        except Exception:
            pass
        return game, prop_items, summary_data

    missing_athlete_refs: dict[str, str] = {}
    raw_game_results: list[tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]] = []

    with ThreadPoolExecutor(max_workers=8) as pool:
        for res in pool.map(fetch_game_espn, upcoming_games):
            raw_game_results.append(res)
            _, prop_items, _ = res
            for it in prop_items:
                ref = it.get("athlete", {}).get("$ref", "")
                if ref:
                    aid = ref.split("/")[-1].split("?")[0]
                    if aid and aid not in espn_athletes:
                        missing_athlete_refs[aid] = ref

    # Resolve any call-up / newly traded ESPN athletes not found on team rosters
    if missing_athlete_refs:
        def resolve_ath(item: tuple[str, str]) -> tuple[str, str]:
            aid, ref = item
            try:
                r = session.get(ref.replace("http://", "https://"), timeout=8)
                if r.status_code == 200:
                    d = r.json()
                    return aid, d.get("fullName") or d.get("displayName") or ""
            except Exception:
                pass
            return aid, ""

        with ThreadPoolExecutor(max_workers=10) as pool:
            for aid, fname in pool.map(resolve_ath, list(missing_athlete_refs.items())[:80]):
                if fname:
                    espn_athletes[aid] = (fname, "")

    # Parse propBets & injuries per game
    # Market mapping from ESPN DraftKings prop types (NO Powerplay Points!)
    TOTAL_TYPE_MAP = {
        "Total Shots on Goal": "sog",
        "Total Points": "points",
        "Total Assists": "assists",
        "Total Saves": "saves",
    }
    MILESTONE_TYPE_MAP = {
        "Shots on Goal Milestones": "sog",
        "Points Milestones": "points",
        "Assists Milestones": "assists",
        "Goals Milestones": "goals",
        "Goalkeeper Saves Milestones": "saves",
    }

    total_dk_lines_parsed = 0

    for game, prop_items, summary_data in raw_game_results:
        gid = int(game["gameId"])
        gdate = game["date"]
        away_t = game["awayTeam"]
        home_t = game["homeTeam"]

        # Parse injuries
        away_inj: list[dict[str, Any]] = []
        home_inj: list[dict[str, Any]] = []
        for team_blk in summary_data.get("injuries", []):
            t_abbr = norm_team(team_blk.get("team", {}).get("abbreviation"))
            target_list = away_inj if t_abbr == away_t else (home_inj if t_abbr == home_t else None)
            if target_list is None:
                continue
            for inj in team_blk.get("injuries", []):
                ath = inj.get("athlete", {})
                pos = POS_MAP.get(str(ath.get("position", {}).get("abbreviation", "")).upper(), "")
                target_list.append({
                    "name": ath.get("displayName") or ath.get("fullName") or "Unknown",
                    "position": pos,
                    "status": inj.get("status", "Out"),
                    "comment": inj.get("shortComment", ""),
                    "team": t_abbr,
                })
        injuries_by_game[gid] = {"away": away_inj, "home": home_inj}

        # Group prop items by (athleteId, typeName)
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for it in prop_items:
            tname = it.get("type", {}).get("name", "")
            if (
                tname not in TOTAL_TYPE_MAP
                and tname not in MILESTONE_TYPE_MAP
                and tname not in ("Anytime Goalscorer", "To Score 2+ Goals")
            ):
                continue
            ref = it.get("athlete", {}).get("$ref", "")
            aid = ref.split("/")[-1].split("?")[0] if ref else ""
            if not aid or aid not in espn_athletes:
                continue
            grouped.setdefault((aid, tname), []).append(it)

        # Build per-athlete market line dictionary: (aid, market, line) -> {overOdds, underOdds, openOverOdds, isPrimary}
        ath_lines: dict[tuple[str, str, float], dict[str, Any]] = {}

        # First ingest Milestones & Anytime Goalscorer (unambiguously OVER odds!)
        for (aid, tname), items in grouped.items():
            if tname == "Anytime Goalscorer":
                it = items[0]
                over_am = parse_american(it.get("odds", {}).get("american", {}).get("value"))
                open_am = parse_american(it.get("odds", {}).get("american", {}).get("open"))
                if over_am is not None:
                    ath_lines[(aid, "goals", 0.5)] = {
                        "line": 0.5,
                        "overOdds": over_am,
                        "underOdds": None,
                        "openOverOdds": open_am,
                        "isPrimary": True,
                    }
            elif tname == "To Score 2+ Goals":
                it = items[0]
                over_am = parse_american(it.get("odds", {}).get("american", {}).get("value"))
                open_am = parse_american(it.get("odds", {}).get("american", {}).get("open"))
                if over_am is not None:
                    ath_lines.setdefault((aid, "goals", 1.5), {
                        "line": 1.5,
                        "overOdds": over_am,
                        "underOdds": None,
                        "openOverOdds": open_am,
                        "isPrimary": False,
                    })
            elif tname in MILESTONE_TYPE_MAP:
                mkt = MILESTONE_TYPE_MAP[tname]
                for it in items:
                    tgt = it.get("current", {}).get("target", {}).get("value")
                    if tgt is None:
                        continue
                    try:
                        line = round(float(tgt) - 0.5, 1)
                    except (TypeError, ValueError):
                        continue
                    if line < 0.5:
                        continue
                    over_am = parse_american(it.get("odds", {}).get("american", {}).get("value"))
                    open_am = parse_american(it.get("odds", {}).get("american", {}).get("open"))
                    if over_am is None:
                        continue
                    existing = ath_lines.get((aid, mkt, line))
                    if existing is None:
                        ath_lines[(aid, mkt, line)] = {
                            "line": line,
                            "overOdds": over_am,
                            "underOdds": None,
                            "openOverOdds": open_am,
                            "isPrimary": False,
                        }
                    elif existing["overOdds"] is None:
                        existing["overOdds"] = over_am

        # Next ingest Total O/U lines (usually 2 items per athlete at same target: Over first, Under second)
        for (aid, tname), items in grouped.items():
            if tname not in TOTAL_TYPE_MAP:
                continue
            mkt = TOTAL_TYPE_MAP[tname]
            by_target: dict[float, list[dict[str, Any]]] = {}
            for it in items:
                tgt = it.get("current", {}).get("target", {}).get("value")
                if tgt is None:
                    continue
                try:
                    line = round(float(tgt), 1)
                except (TypeError, ValueError):
                    continue
                by_target.setdefault(line, []).append(it)

            for line, pair in by_target.items():
                existing = ath_lines.get((aid, mkt, line))
                if len(pair) >= 2:
                    o0 = parse_american(pair[0].get("odds", {}).get("american", {}).get("value"))
                    o1 = parse_american(pair[1].get("odds", {}).get("american", {}).get("value"))
                    op0 = parse_american(pair[0].get("odds", {}).get("american", {}).get("open"))
                    op1 = parse_american(pair[1].get("odds", {}).get("american", {}).get("open"))
                    # Cross-check with milestone Over odds if present so Over/Under is never flipped
                    if existing and existing.get("overOdds") is not None:
                        m_over = existing["overOdds"]
                        if o1 is not None and o0 is not None and abs(o1 - m_over) < abs(o0 - m_over):
                            over_am, under_am, open_over = o1, o0, op1
                        else:
                            over_am, under_am, open_over = o0, o1, op0
                    else:
                        over_am, under_am, open_over = o0, o1, op0
                    ath_lines[(aid, mkt, line)] = {
                        "line": line,
                        "overOdds": over_am,
                        "underOdds": under_am,
                        "openOverOdds": open_over,
                        "isPrimary": True,
                    }
                elif len(pair) == 1:
                    o0 = parse_american(pair[0].get("odds", {}).get("american", {}).get("value"))
                    op0 = parse_american(pair[0].get("odds", {}).get("american", {}).get("open"))
                    if existing:
                        existing["isPrimary"] = True
                        if existing["overOdds"] is None:
                            existing["overOdds"] = o0
                    else:
                        ath_lines[(aid, mkt, line)] = {
                            "line": line,
                            "overOdds": o0,
                            "underOdds": None,
                            "openOverOdds": op0,
                            "isPrimary": True,
                        }

        # Store by (gdate, team, normName) — store under both game's teams if ESPN roster didn't assign team
        for (aid, mkt, _line), info in ath_lines.items():
            fname, tcode = espn_athletes[aid]
            nname = norm_name(fname)
            if not nname:
                continue
            target_teams = [tcode] if tcode in (away_t, home_t) else [away_t, home_t]
            for tt in target_teams:
                pkey = (gdate, tt, nname)
                props_by_player.setdefault(pkey, {}).setdefault(mkt, []).append(info)
            total_dk_lines_parsed += 1

    # Deduplicate and sort each player's market lines
    for pkey, mkts in props_by_player.items():
        for mkt, lst in mkts.items():
            by_l: dict[float, dict[str, Any]] = {}
            for item in lst:
                l = item["line"]
                if l not in by_l or (item.get("isPrimary") and not by_l[l].get("isPrimary")):
                    by_l[l] = item
                elif item.get("underOdds") is not None and by_l[l].get("underOdds") is None:
                    by_l[l]["underOdds"] = item["underOdds"]
            mkts[mkt] = sorted(by_l.values(), key=lambda x: x["line"])

    print(f"  [espn] Parsed {total_dk_lines_parsed:,} DraftKings player prop lines across {len(upcoming_games)} upcoming games")
    return props_by_player, injuries_by_game


def compute_defense_vs_position(
    merged_skater_rows: list[dict[str, Any]],
    goalie_rows_2026: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """
    Compute 32-team Opponent Defense vs Position Rankings for 2026-27 YTD:
      positions: All, C, LW, RW, D, G
      stats: goals, assists, points, shots, hits, blockedShots (and saves for G)
      rank: 1 = Elite (fewest allowed), 32 = Weak (most allowed)
    """
    # Count unique games played per team in 2026-27
    team_game_ids: dict[str, set[int]] = {}
    # Sums: opp -> pos -> stat -> total
    sums: dict[str, dict[str, dict[str, float]]] = {}

    stat_keys = ["goals", "assists", "points", "shots", "hits", "blockedShots"]
    pos_buckets = ["All", "C", "LW", "RW", "D"]

    for r in merged_skater_rows:
        opp = r["opponentTeamAbbrev"]
        if not opp:
            continue
        team_game_ids.setdefault(opp, set()).add(r["gameId"])
        pos = r["positionCode"]
        if pos not in ("C", "LW", "RW", "D"):
            pos = "C"

        opp_dict = sums.setdefault(opp, {})
        for pb in ("All", pos):
            b = opp_dict.setdefault(pb, {k: 0.0 for k in stat_keys})
            b["goals"] += r["goals"]
            b["assists"] += r["assists"]
            b["points"] += r["points"]
            b["shots"] += r["shots"]
            b["hits"] += r["hits"]
            b["blockedShots"] += r["blocks"]

    # Goalie saves/shots faced by opposing goalies against each team
    g_sums: dict[str, dict[str, float]] = {}
    g_games: dict[str, set[int]] = {}
    for g in goalie_rows_2026:
        opp = norm_team(g.get("opponentTeamAbbrev"))
        if not opp:
            continue
        gid = int(g["gameId"])
        g_games.setdefault(opp, set()).add(gid)
        b = g_sums.setdefault(opp, {"saves": 0.0, "shotsAgainst": 0.0, "goalsAgainst": 0.0})
        b["saves"] += float(g.get("saves") or 0)
        b["shotsAgainst"] += float(g.get("shotsAgainst") or 0)
        b["goalsAgainst"] += float(g.get("goalsAgainst") or 0)

    teams = sorted(team_game_ids.keys())

    # Compute per-game averages
    avgs: dict[str, dict[str, dict[str, float]]] = {}
    for t in teams:
        gp = max(1, len(team_game_ids[t]))
        avgs[t] = {}
        for pb in pos_buckets:
            b = sums.get(t, {}).get(pb, {k: 0.0 for k in stat_keys})
            avgs[t][pb] = {k: round(b[k] / gp, 2) for k in stat_keys}
        ggp = max(1, len(g_games.get(t, set())) or gp)
        gb = g_sums.get(t, {"saves": 0.0, "shotsAgainst": 0.0, "goalsAgainst": 0.0})
        avgs[t]["G"] = {
            "saves": round(gb["saves"] / ggp, 2),
            "shots": round(gb["shotsAgainst"] / ggp, 2),
            "goals": round(gb["goalsAgainst"] / ggp, 2),
        }

    # Rank 1..N (1 = fewest allowed = Elite defense, N = most allowed = Weak defense)
    result: dict[str, dict[str, Any]] = {
        t: {"team": t, "gamesPlayed": len(team_game_ids[t]), "overallRank": 16, "positions": {}}
        for t in teams
    }

    for pb in pos_buckets:
        for k in stat_keys:
            ordered = sorted(teams, key=lambda t: (avgs[t][pb][k], t))
            league_avg = float(np.mean([avgs[t][pb][k] for t in teams])) if teams else 1.0
            league_max = max((avgs[t][pb][k] for t in teams), default=1.0)
            league_min = min((avgs[t][pb][k] for t in teams), default=0.0)
            for idx, t in enumerate(ordered, start=1):
                result[t]["positions"].setdefault(pb, {})[k] = {
                    "avg": avgs[t][pb][k],
                    "rank": idx,
                    "leagueAvg": round(league_avg, 2),
                    "leagueMin": round(league_min, 2),
                    "leagueMax": round(league_max, 2),
                }

    # G position rankings (higher opposing saves = team shoots MORE on opposing goalies -> easier for Goalie Saves Over!)
    for k in ("saves", "shots", "goals"):
        ordered = sorted(teams, key=lambda t: (avgs[t]["G"][k], t))
        league_avg = float(np.mean([avgs[t]["G"][k] for t in teams])) if teams else 25.0
        league_max = max((avgs[t]["G"][k] for t in teams), default=35.0)
        league_min = min((avgs[t]["G"][k] for t in teams), default=20.0)
        for idx, t in enumerate(ordered, start=1):
            result[t]["positions"].setdefault("G", {})[k] = {
                "avg": avgs[t]["G"][k],
                "rank": idx,
                "leagueAvg": round(league_avg, 2),
                "leagueMin": round(league_min, 2),
                "leagueMax": round(league_max, 2),
            }

    # Overall defense rank: composite rank of All-position Goals Allowed (55%) + Shots Allowed (30%) + Points Allowed (15%)
    comp_scores = {}
    for t in teams:
        p_all = result[t]["positions"]["All"]
        comp_scores[t] = (
            0.55 * p_all["goals"]["rank"]
            + 0.30 * p_all["shots"]["rank"]
            + 0.15 * p_all["points"]["rank"]
        )
    overall_ordered = sorted(teams, key=lambda t: (comp_scores[t], avgs[t]["All"]["goals"], t))
    for idx, t in enumerate(overall_ordered, start=1):
        result[t]["overallRank"] = idx

    return result


def stat_value_from_log(log: dict[str, Any], market: str) -> float:
    if market == "sog":
        return float(log["s"])
    if market == "points":
        return float(log["p"])
    if market == "goals":
        return float(log["g"])
    if market == "assists":
        return float(log["a"])
    if market == "blocks":
        return float(log["b"])
    if market == "hits":
        return float(log["hi"])
    if market == "pim":
        return float(log["pm"])
    if market == "toi":
        return float(log["t"])
    if market == "sog_bs":
        return float(log["s"] + log["b"])
    if market == "p_pim":
        return float(log["p"] + log["pm"])
    if market == "saves":
        return float(log.get("sv", 0))
    return 0.0


def calc_hit_bucket(vals: list[float], line: float) -> dict[str, Any]:
    total = len(vals)
    if total == 0:
        return {"hit": 0, "total": 0, "pct": None, "avg": None}
    hits = sum(1 for v in vals if v > line)
    return {
        "hit": hits,
        "total": total,
        "pct": round(100.0 * hits / total, 1),
        "avg": round(float(np.mean(vals)), 2),
    }


def model_over_prob(
    market: str,
    line: float,
    mu: float,
    var_ratio: float,
    std_val: float,
    szn_vals: list[float],
    l10_vals: list[float],
) -> float:
    """
    Calibrated Over probability for P(X > line):
      - Count markets: Poisson or Negative Binomial (when overdispersed)
      - Continuous/High-count (TOI, Saves): Normal survival function
      - Lightly blended with empirical SZN + L10 hit rate for stability
    """
    if market in ("toi", "saves"):
        sigma = max(std_val, 1.8 if market == "toi" else 4.5)
        param_p = float(1.0 - norm.cdf((line - mu) / sigma))
    else:
        k = int(math.floor(line))
        mu_c = max(0.03, mu)
        if var_ratio > 1.15:
            # Negative binomial parameterization: var = mu + mu^2 / r -> r = mu / (var_ratio - 1)
            r = max(0.5, mu_c / (var_ratio - 1.0))
            p_nb = r / (r + mu_c)
            param_p = float(1.0 - nbinom.cdf(k, r, p_nb))
        else:
            param_p = float(1.0 - poisson.cdf(k, mu_c))

    # Empirical blend (smoothed with beta prior)
    if szn_vals:
        szn_rate = (sum(1 for v in szn_vals if v > line) + 2.0 * param_p) / (len(szn_vals) + 2.0)
        l10_rate = (sum(1 for v in l10_vals if v > line) + 2.0 * param_p) / (len(l10_vals) + 2.0) if l10_vals else szn_rate
        emp_p = 0.55 * szn_rate + 0.45 * l10_rate
        blended = 0.68 * param_p + 0.32 * emp_p
    else:
        blended = param_p

    return round(max(0.03, min(0.96, blended)), 4)


def generate_player_props(force_fetch: bool = False) -> dict[str, Any]:
    t0 = time.time()
    print("\n=== Generating NHLML Player Props & Defense vs Position ===")

    preds_path = OUT_DIR / "predictions.json"
    if not preds_path.exists():
        preds_path = WEB_DATA_DIR / "predictions.json"
    preds = json.loads(preds_path.read_text(encoding="utf-8"))

    # Focus on upcoming games (today + next 2 days)
    upcoming_games = [g for g in preds.get("games", []) if not g.get("isCompleted")]
    if not upcoming_games:
        upcoming_games = preds.get("games", [])[-6:]
    upcoming_games.sort(key=lambda g: (g["date"], g.get("startTimeUTC", ""), g["gameId"]))

    slate_teams = sorted(set([g["awayTeam"] for g in upcoming_games] + [g["homeTeam"] for g in upcoming_games]))
    matchup_pairs = sorted(set(
        [(g["awayTeam"], g["homeTeam"]) for g in upcoming_games]
        + [(g["homeTeam"], g["awayTeam"]) for g in upcoming_games]
    ))
    print(f"  Upcoming slate: {len(upcoming_games)} games across {len(slate_teams)} teams ({sorted(set(g['date'] for g in upcoming_games))})")

    # 1. Fetch 2026-27 full skater summary + realtime logs
    summary_rows = fetch_season_skater_logs("summary", force=force_fetch)
    realtime_rows = fetch_season_skater_logs("realtime", force=force_fetch)

    rt_map = {(int(r["gameId"]), int(r["playerId"])): r for r in realtime_rows}
    merged_2026: list[dict[str, Any]] = []
    for srow in summary_rows:
        key = (int(srow["gameId"]), int(srow["playerId"]))
        rrow = rt_map.get(key, {})
        merged_2026.append({
            "gameId": int(srow["gameId"]),
            "gameDate": str(srow["gameDate"])[:10],
            "playerId": int(srow["playerId"]),
            "skaterFullName": srow.get("skaterFullName", ""),
            "teamAbbrev": norm_team(srow.get("teamAbbrev")),
            "opponentTeamAbbrev": norm_team(srow.get("opponentTeamAbbrev")),
            "homeRoad": srow.get("homeRoad", "H"),
            "positionCode": POS_MAP.get(str(srow.get("positionCode", "C")).upper(), "C"),
            "goals": int(srow.get("goals") or 0),
            "assists": int(srow.get("assists") or 0),
            "points": int(srow.get("points") or 0),
            "shots": int(srow.get("shots") or 0),
            "pim": int(srow.get("penaltyMinutes") or 0),
            "toi": round(float(srow.get("timeOnIcePerGame") or 0.0) / 60.0, 1),
            "hits": int(rrow.get("hits") or 0),
            "blocks": int(rrow.get("blockedShots") or 0),
        })

    # 2. Load local goalie game logs (2024-25, 2025-26, 2026-27)
    def load_goalie_logs(season: int) -> list[dict[str, Any]]:
        p = RAW_DIR / f"nhl_goalie_logs_{season}.json"
        if not p.exists():
            return []
        raw = json.loads(p.read_text(encoding="utf-8"))
        return raw.get("data", raw) if isinstance(raw, dict) else raw

    goalie_2026 = load_goalie_logs(CURRENT_SEASON)
    goalie_hist = load_goalie_logs(20242025) + load_goalie_logs(20252026)

    # 3. Compute 32-team Defense vs Position Rankings
    defense_vs_pos = compute_defense_vs_position(merged_2026, goalie_2026)
    print(f"  Computed Defense vs Position for {len(defense_vs_pos)} NHL teams")

    # 4. Fetch H2H skater logs (2024-26), active NHL rosters, and live ESPN DraftKings props + injuries
    h2h_2426 = fetch_h2h_skater_logs(matchup_pairs, force=force_fetch)
    rosters = fetch_active_nhl_rosters(slate_teams)
    dk_props_by_player, injuries_by_game = fetch_espn_props_and_injuries(upcoming_games)

    # Index 2026-27 skater logs by playerId (newest first)
    skater_logs_2026: dict[int, list[dict[str, Any]]] = {}
    for r in merged_2026:
        skater_logs_2026.setdefault(r["playerId"], []).append(r)
    for pid in skater_logs_2026:
        skater_logs_2026[pid].sort(key=lambda x: (x["gameDate"], x["gameId"]), reverse=True)

    # Index 2024-26 H2H skater logs by (playerId, opp)
    skater_h2h_hist: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for r in h2h_2426.values():
        skater_h2h_hist.setdefault((r["playerId"], r["opponentTeamAbbrev"]), []).append(r)

    # Index goalie logs by playerId (starts only)
    goalie_logs_2026_by_id: dict[int, list[dict[str, Any]]] = {}
    for g in goalie_2026:
        if int(g.get("gamesStarted") or 0) == 1 or float(g.get("timeOnIce") or 0) >= 1800:
            pid = int(g["playerId"])
            goalie_logs_2026_by_id.setdefault(pid, []).append({
                "gameId": int(g["gameId"]),
                "gameDate": str(g["gameDate"])[:10],
                "opponentTeamAbbrev": norm_team(g.get("opponentTeamAbbrev")),
                "homeRoad": g.get("homeRoad", "H"),
                "saves": int(g.get("saves") or 0),
                "shotsAgainst": int(g.get("shotsAgainst") or 0),
                "goalsAgainst": int(g.get("goalsAgainst") or 0),
                "toi": round(float(g.get("timeOnIce") or 0) / 60.0, 1),
            })
    for pid in goalie_logs_2026_by_id:
        goalie_logs_2026_by_id[pid].sort(key=lambda x: (x["gameDate"], x["gameId"]), reverse=True)

    goalie_h2h_hist: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for g in goalie_hist:
        if int(g.get("gamesStarted") or 0) == 1 or float(g.get("timeOnIce") or 0) >= 1800:
            pid = int(g["playerId"])
            opp = norm_team(g.get("opponentTeamAbbrev"))
            goalie_h2h_hist.setdefault((pid, opp), []).append({
                "gameId": int(g["gameId"]),
                "gameDate": str(g["gameDate"])[:10],
                "opponentTeamAbbrev": opp,
                "homeRoad": g.get("homeRoad", "H"),
                "saves": int(g.get("saves") or 0),
                "shotsAgainst": int(g.get("shotsAgainst") or 0),
                "goalsAgainst": int(g.get("goalsAgainst") or 0),
                "toi": round(float(g.get("timeOnIce") or 0) / 60.0, 1),
            })

    # 5. Build games metadata, player entries, and flattened prop rows
    games_out: list[dict[str, Any]] = []
    players_out: dict[str, dict[str, Any]] = {}
    prop_rows: list[dict[str, Any]] = []

    def compact_skater_log(r: dict[str, Any]) -> dict[str, Any]:
        return {
            "d": r["gameDate"],
            "o": r["opponentTeamAbbrev"],
            "h": 1 if r.get("homeRoad") == "H" else 0,
            "g": r["goals"],
            "a": r["assists"],
            "p": r["points"],
            "s": r["shots"],
            "b": r["blocks"],
            "hi": r["hits"],
            "pm": r["pim"],
            "t": r["toi"],
        }

    def compact_goalie_log(r: dict[str, Any]) -> dict[str, Any]:
        return {
            "d": r["gameDate"],
            "o": r["opponentTeamAbbrev"],
            "h": 1 if r.get("homeRoad") == "H" else 0,
            "g": 0,
            "a": 0,
            "p": 0,
            "s": r["shotsAgainst"],
            "b": 0,
            "hi": 0,
            "pm": 0,
            "t": r["toi"],
            "sv": r["saves"],
            "ga": r["goalsAgainst"],
        }

    # Enrich ESPN injury list with season per-game impact stats & specialty category
    skater_stats_by_name: dict[str, dict[str, Any]] = {}
    for r in merged_2026:
        nk = norm_name(r.get("skaterFullName"))
        if not nk:
            continue
        agg = skater_stats_by_name.setdefault(
            nk, {"gp": 0, "g": 0, "a": 0, "p": 0, "s": 0, "b": 0, "hi": 0, "toi": 0.0, "pos": r.get("positionCode", "")}
        )
        agg["gp"] += 1
        agg["g"] += r["goals"]
        agg["a"] += r["assists"]
        agg["p"] += r["points"]
        agg["s"] += r["shots"]
        agg["b"] += r["blocks"]
        agg["hi"] += r["hits"]
        agg["toi"] += float(r["toi"])

    goalie_stats_by_name: dict[str, dict[str, Any]] = {}
    for g in goalie_2026 + goalie_hist:
        nk = norm_name(g.get("goalieFullName"))
        if not nk:
            continue
        agg = goalie_stats_by_name.setdefault(nk, {"gp": 0, "sv": 0, "sa": 0})
        agg["gp"] += 1
        agg["sv"] += int(g.get("saves") or 0)
        agg["sa"] += int(g.get("shotsAgainst") or 0)

    def _classify_injury_impact(inj: dict[str, Any]) -> dict[str, Any]:
        nk = norm_name(inj.get("name"))
        pos = str(inj.get("position") or "").upper()
        if pos == "G" or (nk in goalie_stats_by_name and nk not in skater_stats_by_name):
            gs = goalie_stats_by_name.get(nk)
            sv_pct = round(gs["sv"] / gs["sa"], 3) if (gs and gs["sa"] > 0) else None
            gp = gs["gp"] if gs else 0
            return {
                "gp": gp,
                "savePct": sv_pct,
                "isKeyPlayer": True,
                "specialty": "Goalie Depth",
                "category": "Goaltending",
                "impactNote": (
                    f"Goalie sidelined ({sv_pct:.3f} SV%) — strains tandem depth & increases backup risk."
                    if sv_pct is not None
                    else "Goalie sidelined — strains netminding depth & backup workload."
                ),
            }

        st = skater_stats_by_name.get(nk)
        if not st or st["gp"] == 0:
            is_d = pos == "D"
            return {
                "gp": 0,
                "isKeyPlayer": False,
                "specialty": "Defenseman" if is_d else "Forward Depth",
                "category": "Defense" if is_d else "Offensive Depth",
                "impactNote": (
                    "Blueline absence trims defensive depth & matchup flexibility."
                    if is_d
                    else "Forward absence trims bottom/middle-six scoring & lineup depth."
                ),
            }

        gp = st["gp"]
        g_pg = round(st["g"] / gp, 2)
        a_pg = round(st["a"] / gp, 2)
        p_pg = round(st["p"] / gp, 2)
        s_pg = round(st["s"] / gp, 2)
        b_pg = round(st["b"] / gp, 2)
        h_pg = round(st["hi"] / gp, 2)
        toi_pg = round(st["toi"] / gp, 1)
        is_d = pos == "D" or st.get("pos") == "D"

        is_key = (
            p_pg >= 0.48
            or g_pg >= 0.25
            or s_pg >= 2.2
            or toi_pg >= 18.0
            or (is_d and (b_pg >= 1.5 or toi_pg >= 19.0))
            or h_pg >= 2.4
        )

        if g_pg >= 0.32:
            specialty, category = "Top Goal Scorer", "Goal Scoring"
            note = f"Averages {g_pg:.2f} G/g & {s_pg:.1f} SOG/g — hurts finishing & team goal ceiling."
        elif p_pg >= 0.65 and a_pg >= 0.42:
            specialty, category = "Primary Playmaker", "Offense & Power Play"
            note = f"Averages {p_pg:.2f} Pts/g ({a_pg:.2f} A/g) — reduces offensive creation & PP tempo."
        elif s_pg >= 2.5:
            specialty, category = "Shot Volume Driver", "Shot Volume"
            note = f"Averages {s_pg:.1f} SOG/g & {p_pg:.2f} Pts/g — cuts team shot pressure & scoring chances."
        elif is_d and (b_pg >= 1.5 or toi_pg >= 19.5):
            specialty, category = "Shutdown Defenseman", "Defensive Suppression"
            note = f"Logs {toi_pg:.1f} TOI/g & {b_pg:.1f} Blk/g — weakens defensive structure & boosts opponent scoring/Over upside."
        elif h_pg >= 2.3:
            specialty, category = "Physical Tone-Setter", "Physicality & Forecheck"
            note = f"Averages {h_pg:.1f} Hits/g — reduces forecheck pressure & physical matchup edge."
        elif p_pg >= 0.45 or toi_pg >= 16.5:
            specialty, category = "Top-6 Contributor" if not is_d else "Top-4 Blueliner", "Scoring Depth" if not is_d else "Defense"
            note = f"Logs {toi_pg:.1f} TOI/g ({p_pg:.2f} Pts/g, {s_pg:.1f} SOG/g) — trims lineup balance."
        else:
            specialty, category = "Depth Skater", "Lineup Depth"
            note = f"Averages {toi_pg:.1f} TOI/g ({p_pg:.2f} Pts/g) — minor depth impact."

        return {
            "gp": gp,
            "gPg": g_pg,
            "aPg": a_pg,
            "ptsPg": p_pg,
            "sogPg": s_pg,
            "blkPg": b_pg,
            "hitPg": h_pg,
            "toiPg": toi_pg,
            "isKeyPlayer": is_key,
            "specialty": specialty,
            "category": category,
            "impactNote": note,
        }

    for gid_key, iblk in injuries_by_game.items():
        for side_key in ("away", "home"):
            for inj_item in iblk.get(side_key, []):
                inj_item["impact"] = _classify_injury_impact(inj_item)

    for game in upcoming_games:
        gid = int(game["gameId"])
        gdate = game["date"]
        away_t = game["awayTeam"]
        home_t = game["homeTeam"]
        matchup = f"{away_t} @ {home_t}"
        inj_blk = injuries_by_game.get(gid, {"away": [], "home": []})

        # Build injury lookup by normalized name per team
        inj_status_map: dict[tuple[str, str], str] = {}
        for side_key, t_code in (("away", away_t), ("home", home_t)):
            for inj in inj_blk.get(side_key, []):
                inj_status_map[(t_code, norm_name(inj["name"]))] = inj.get("status", "Out")

        games_out.append({
            "gameId": gid,
            "date": gdate,
            "startTimeUTC": game.get("startTimeUTC", ""),
            "awayTeam": away_t,
            "homeTeam": home_t,
            "awayLogo": game.get("awayLogo", f"https://assets.nhle.com/logos/nhl/svg/{away_t}_light.svg"),
            "homeLogo": game.get("homeLogo", f"https://assets.nhle.com/logos/nhl/svg/{home_t}_light.svg"),
            "matchup": matchup,
            "awayGoalie": game.get("awayGoalie"),
            "homeGoalie": game.get("homeGoalie"),
            "injuries": inj_blk,
        })

        for team, opp, is_home, opp_goalie in (
            (away_t, home_t, False, game.get("homeGoalie") or {}),
            (home_t, away_t, True, game.get("awayGoalie") or {}),
        ):
            opp_def = defense_vs_pos.get(opp, {})
            opp_overall_rank = opp_def.get("overallRank", 16)
            opp_gsax = float(opp_goalie.get("gsax602Yr") or 0.0)
            goalie_factor = 1.0 - max(-0.10, min(0.10, opp_gsax * 0.08))
            ha_factor = 1.03 if is_home else 0.97

            team_roster = rosters.get(team, {})

            # --- A) Active Skaters for this team ---
            # Include active roster skaters who have played >= 3 games in 2026-27 (and are not Out/IR)
            active_skaters: list[dict[str, Any]] = []
            for pid, pinfo in team_roster.items():
                if pinfo["position"] == "G":
                    continue
                logs = skater_logs_2026.get(pid, [])
                if len(logs) < 3:
                    continue
                nname = norm_name(pinfo["name"])
                inj_st = inj_status_map.get((team, nname), "")
                # Skip definitively Out / IR / LTIR players unless they have active DK odds
                has_dk = (gdate, team, nname) in dk_props_by_player
                if inj_st.lower() in ("out", "injured reserve", "ir", "ltir", "suspended") and not has_dk:
                    continue
                avg_toi = float(np.mean([l["toi"] for l in logs[:15]]))
                # Focus on regular lineup skaters (top ~18 skaters per team or anyone with DK odds)
                if avg_toi < 7.5 and not has_dk:
                    continue
                active_skaters.append({
                    **pinfo,
                    "logs": logs,
                    "avgToi": round(avg_toi, 1),
                    "injuryStatus": inj_st,
                    "hasDk": has_dk,
                })

            # Sort skaters by avgToi descending, keep up to 19 regulars per team (plus any with DK lines)
            active_skaters.sort(key=lambda x: (x["hasDk"], x["avgToi"]), reverse=True)
            active_skaters = active_skaters[:20]

            for sk in active_skaters:
                pid = int(sk["playerId"])
                pos = sk["position"]
                nname = norm_name(sk["name"])
                logs_26 = sk["logs"]
                compact_26 = [compact_skater_log(r) for r in logs_26[:45]]

                # Build multi-season H2H logs vs tonight's opponent
                h2h_raw = [r for r in logs_26 if r["opponentTeamAbbrev"] == opp] + skater_h2h_hist.get((pid, opp), [])
                # Deduplicate by gameId
                h2h_seen: dict[int, dict[str, Any]] = {}
                for r in h2h_raw:
                    h2h_seen[int(r["gameId"])] = r
                h2h_sorted = sorted(h2h_seen.values(), key=lambda x: (x["gameDate"], x["gameId"]), reverse=True)[:16]
                compact_h2h = [compact_skater_log(r) for r in h2h_sorted]

                # Live DK book lines for this player
                book_lines = dk_props_by_player.get((gdate, team, nname), {})

                # Compute per-market rate parameters & opp def ranks
                rates_out: dict[str, dict[str, Any]] = {}
                pos_def_blk = opp_def.get("positions", {}).get(pos) or opp_def.get("positions", {}).get("All", {})
                all_def_blk = opp_def.get("positions", {}).get("All", {})

                for mdef in SKATER_MARKETS:
                    mkey = mdef["key"]
                    dstat = mdef["defStat"]
                    szn_vals = [stat_value_from_log(l, mkey) for l in compact_26]
                    l10_vals = szn_vals[:10]
                    szn_mean = float(np.mean(szn_vals)) if szn_vals else 0.0
                    l10_mean = float(np.mean(l10_vals)) if l10_vals else szn_mean
                    raw_mu = 0.58 * szn_mean + 0.42 * l10_mean

                    # Opponent Defense vs Position multiplier
                    stat_def = pos_def_blk.get(dstat) or all_def_blk.get(dstat) or {"avg": 1.0, "leagueAvg": 1.0, "rank": opp_overall_rank}
                    def_ratio = stat_def["avg"] / max(0.05, stat_def["leagueAvg"])
                    def_mult = max(0.84, min(1.20, def_ratio ** 0.55))

                    # Apply adjustments
                    if mkey in ("goals", "assists", "points", "p_pim"):
                        adj_mu = raw_mu * def_mult * goalie_factor * ha_factor
                    elif mkey in ("sog", "sog_bs"):
                        adj_mu = raw_mu * def_mult * ha_factor
                    elif mkey in ("blocks", "hits", "pim"):
                        adj_mu = raw_mu * (0.5 + 0.5 * def_mult)
                    else:  # toi
                        adj_mu = raw_mu

                    var_val = float(np.var(szn_vals)) if len(szn_vals) >= 4 else max(adj_mu, 0.25)
                    std_val = float(np.std(szn_vals)) if len(szn_vals) >= 4 else 1.5
                    var_ratio = var_val / max(0.05, szn_mean) if szn_mean > 0 else 1.0
                    var_ratio = max(1.0, min(2.6, var_ratio))

                    rates_out[mkey] = {
                        "mu": round(adj_mu, 3),
                        "varRatio": round(var_ratio, 3),
                        "std": round(std_val, 3),
                        "defRank": int(stat_def["rank"]),
                    }

                player_key = f"{gid}_{pid}"
                players_out[player_key] = {
                    "key": player_key,
                    "playerId": pid,
                    "name": sk["name"],
                    "team": team,
                    "opponent": opp,
                    "isHome": is_home,
                    "position": pos,
                    "headshot": sk["headshot"],
                    "gameId": gid,
                    "date": gdate,
                    "startTimeUTC": game.get("startTimeUTC", ""),
                    "matchup": matchup,
                    "gp": len(logs_26),
                    "avgToi": sk["avgToi"],
                    "injuryStatus": sk["injuryStatus"],
                    "oppOverallDefRank": opp_overall_rank,
                    "logs": compact_26,
                    "h2hLogs": compact_h2h,
                    "rates": rates_out,
                    "bookLines": book_lines,
                }

                # Emit table prop rows for each skater market
                for mdef in SKATER_MARKETS:
                    mkey = mdef["key"]
                    rate_info = rates_out[mkey]
                    mu = rate_info["mu"]
                    var_ratio = rate_info["varRatio"]
                    std_val = rate_info["std"]
                    def_rank = rate_info["defRank"]

                    szn_vals = [stat_value_from_log(l, mkey) for l in compact_26]
                    l5_vals = szn_vals[:5]
                    l10_vals = szn_vals[:10]
                    l20_vals = szn_vals[:20]
                    h2h_vals = [stat_value_from_log(l, mkey) for l in compact_h2h]

                    # Determine lines to surface in the main table for this player + market
                    dk_mkts = book_lines.get(mkey, [])
                    lines_to_emit: list[tuple[float, dict[str, Any] | None]] = []

                    if dk_mkts:
                        # Include primary DK line + up to 2 realistic milestone lines (chance between 12% and 92%)
                        for dk_item in dk_mkts:
                            l = dk_item["line"]
                            p_ov = model_over_prob(mkey, l, mu, var_ratio, std_val, szn_vals, l10_vals)
                            if dk_item.get("isPrimary") or (0.15 <= p_ov <= 0.92):
                                lines_to_emit.append((l, dk_item))
                    else:
                        # Non-DK markets or future dates where DK props aren't posted yet:
                        # Pick the most natural half-integer line around the player's average!
                        if mkey == "toi":
                            if sk["avgToi"] >= 14.0:
                                l = math.floor(sk["avgToi"]) + 0.5 - (1.0 if sk["avgToi"] - math.floor(sk["avgToi"]) < 0.35 else 0.0)
                                lines_to_emit.append((max(12.5, l), None))
                        elif mkey in ("sog", "points", "goals", "assists"):
                            # Only emit synthetic lines for top players when DK hasn't posted yet (e.g. tomorrow/day+2)
                            if mkey == "sog":
                                cand = max(0.5, round(mu - 0.15) - 0.5)
                                cand = max(0.5, min(3.5, cand))
                                if mu >= 1.1:
                                    lines_to_emit.append((cand, None))
                                    if cand >= 1.5 and mu >= 1.8:
                                        lines_to_emit.append((cand - 1.0, None))
                            elif mkey == "points" and mu >= 0.48:
                                lines_to_emit.append((0.5, None))
                            elif mkey == "goals" and mu >= 0.28:
                                lines_to_emit.append((0.5, None))
                            elif mkey == "assists" and mu >= 0.38:
                                lines_to_emit.append((0.5, None))
                        elif mkey == "blocks" and mu >= 0.9:
                            cand = 1.5 if mu >= 1.75 else 0.5
                            lines_to_emit.append((cand, None))
                        elif mkey == "hits" and mu >= 1.1:
                            cand = 2.5 if mu >= 2.7 else (1.5 if mu >= 1.65 else 0.5)
                            lines_to_emit.append((cand, None))
                        elif mkey == "pim" and mu >= 0.6:
                            lines_to_emit.append((0.5, None))
                        elif mkey == "sog_bs" and mu >= 2.2:
                            cand = max(1.5, math.floor(mu) - 0.5)
                            lines_to_emit.append((cand, None))
                        elif mkey == "p_pim" and mu >= 0.7:
                            cand = 1.5 if mu >= 1.65 else 0.5
                            lines_to_emit.append((cand, None))

                    for line_val, dk_item in lines_to_emit:
                        ov_prob = model_over_prob(mkey, line_val, mu, var_ratio, std_val, szn_vals, l10_vals)
                        un_prob = round(1.0 - ov_prob, 4)
                        ov_odds = dk_item.get("overOdds") if dk_item else None
                        un_odds = dk_item.get("underOdds") if dk_item else None
                        open_ov = dk_item.get("openOverOdds") if dk_item else None

                        ov_imp = american_to_implied(ov_odds)
                        ov_edge = round((ov_prob - ov_imp) * 100.0, 1) if ov_imp is not None else None
                        un_imp = american_to_implied(un_odds)
                        un_edge = round((un_prob - un_imp) * 100.0, 1) if un_imp is not None else None

                        prop_rows.append({
                            "id": f"prop-{gid}-{pid}-{mkey}-{line_val}",
                            "playerKey": player_key,
                            "playerId": pid,
                            "name": sk["name"],
                            "headshot": sk["headshot"],
                            "team": team,
                            "opponent": opp,
                            "isHome": is_home,
                            "position": pos,
                            "gameId": gid,
                            "date": gdate,
                            "matchup": matchup,
                            "market": mkey,
                            "marketLabel": mdef["label"],
                            "marketShort": mdef["short"],
                            "line": line_val,
                            "oppDefRank": def_rank,
                            "oppOverallDefRank": opp_overall_rank,
                            "overChance": round(ov_prob * 100.0, 1),
                            "underChance": round(un_prob * 100.0, 1),
                            "overOdds": ov_odds,
                            "underOdds": un_odds,
                            "openOverOdds": open_ov,
                            "fairOverOdds": prob_to_fair_american(ov_prob),
                            "fairUnderOdds": prob_to_fair_american(un_prob),
                            "overEdge": ov_edge,
                            "underEdge": un_edge,
                            "hasBookOdds": ov_odds is not None,
                            "projected": round(mu, 2),
                            "l5": calc_hit_bucket(l5_vals, line_val),
                            "l10": calc_hit_bucket(l10_vals, line_val),
                            "l20": calc_hit_bucket(l20_vals, line_val),
                            "h2h": calc_hit_bucket(h2h_vals, line_val),
                            "szn": calc_hit_bucket(szn_vals, line_val),
                        })

            # --- B) Projected Starting Goalie Saves Prop ---
            my_goalie = (game.get("homeGoalie") if is_home else game.get("awayGoalie")) or {}
            g_pid = int(my_goalie.get("playerId") or 0)
            g_name = my_goalie.get("name", "")
            if g_pid and g_name:
                g_logs_26 = goalie_logs_2026_by_id.get(g_pid, [])
                if g_logs_26:
                    compact_g26 = [compact_goalie_log(r) for r in g_logs_26[:35]]
                    g_h2h_raw = [r for r in g_logs_26 if r["opponentTeamAbbrev"] == opp] + goalie_h2h_hist.get((g_pid, opp), [])
                    g_h2h_seen = {int(r["gameId"]): r for r in g_h2h_raw}
                    g_h2h_sorted = sorted(g_h2h_seen.values(), key=lambda x: (x["gameDate"], x["gameId"]), reverse=True)[:12]
                    compact_gh2h = [compact_goalie_log(r) for r in g_h2h_sorted]

                    g_nname = norm_name(g_name)
                    g_book_lines = dk_props_by_player.get((gdate, team, g_nname), {})

                    sv_vals = [float(l["sv"]) for l in compact_g26]
                    sv_l10 = sv_vals[:10]
                    szn_mu = float(np.mean(sv_vals))
                    l10_mu = float(np.mean(sv_l10)) if sv_l10 else szn_mu
                    raw_sv_mu = 0.55 * szn_mu + 0.45 * l10_mu
                    g_def_stat = opp_def.get("positions", {}).get("G", {}).get("saves", {"avg": 26.0, "leagueAvg": 26.0, "rank": 16})
                    sv_mult = max(0.88, min(1.14, (g_def_stat["avg"] / max(15.0, g_def_stat["leagueAvg"])) ** 0.65))
                    adj_sv_mu = raw_sv_mu * sv_mult
                    sv_std = float(np.std(sv_vals)) if len(sv_vals) >= 4 else 5.0

                    g_key = f"{gid}_{g_pid}"
                    g_rates = {
                        "saves": {
                            "mu": round(adj_sv_mu, 2),
                            "varRatio": 1.0,
                            "std": round(max(4.0, sv_std), 2),
                            "defRank": int(g_def_stat["rank"]),
                        }
                    }
                    players_out[g_key] = {
                        "key": g_key,
                        "playerId": g_pid,
                        "name": g_name,
                        "team": team,
                        "opponent": opp,
                        "isHome": is_home,
                        "position": "G",
                        "headshot": my_goalie.get("headshot", f"https://assets.nhle.com/mugs/nhl/{CURRENT_SEASON}/{team}/{g_pid}.png"),
                        "gameId": gid,
                        "date": gdate,
                        "startTimeUTC": game.get("startTimeUTC", ""),
                        "matchup": matchup,
                        "gp": len(g_logs_26),
                        "avgToi": round(float(np.mean([l["t"] for l in compact_g26[:10]])), 1),
                        "injuryStatus": "",
                        "oppOverallDefRank": opp_overall_rank,
                        "logs": compact_g26,
                        "h2hLogs": compact_gh2h,
                        "rates": g_rates,
                        "bookLines": g_book_lines,
                    }

                    dk_sv = g_book_lines.get("saves", [])
                    sv_lines_emit: list[tuple[float, dict[str, Any] | None]] = []
                    if dk_sv:
                        for item in dk_sv:
                            p_ov = model_over_prob("saves", item["line"], adj_sv_mu, 1.0, sv_std, sv_vals, sv_l10)
                            if item.get("isPrimary") or (0.20 <= p_ov <= 0.88):
                                sv_lines_emit.append((item["line"], item))
                    else:
                        sv_lines_emit.append((math.floor(adj_sv_mu) + 0.5, None))

                    sv_h2h_vals = [float(l["sv"]) for l in compact_gh2h]
                    for line_val, dk_item in sv_lines_emit:
                        ov_prob = model_over_prob("saves", line_val, adj_sv_mu, 1.0, sv_std, sv_vals, sv_l10)
                        un_prob = round(1.0 - ov_prob, 4)
                        ov_odds = dk_item.get("overOdds") if dk_item else None
                        un_odds = dk_item.get("underOdds") if dk_item else None
                        ov_imp = american_to_implied(ov_odds)
                        un_imp = american_to_implied(un_odds)
                        prop_rows.append({
                            "id": f"prop-{gid}-{g_pid}-saves-{line_val}",
                            "playerKey": g_key,
                            "playerId": g_pid,
                            "name": g_name,
                            "headshot": my_goalie.get("headshot", ""),
                            "team": team,
                            "opponent": opp,
                            "isHome": is_home,
                            "position": "G",
                            "gameId": gid,
                            "date": gdate,
                            "matchup": matchup,
                            "market": "saves",
                            "marketLabel": "Goalie Saves",
                            "marketShort": "Saves",
                            "line": line_val,
                            "oppDefRank": int(g_def_stat["rank"]),
                            "oppOverallDefRank": opp_overall_rank,
                            "overChance": round(ov_prob * 100.0, 1),
                            "underChance": round(un_prob * 100.0, 1),
                            "overOdds": ov_odds,
                            "underOdds": un_odds,
                            "openOverOdds": dk_item.get("openOverOdds") if dk_item else None,
                            "fairOverOdds": prob_to_fair_american(ov_prob),
                            "fairUnderOdds": prob_to_fair_american(un_prob),
                            "overEdge": round((ov_prob - ov_imp) * 100.0, 1) if ov_imp is not None else None,
                            "underEdge": round((un_prob - un_imp) * 100.0, 1) if un_imp is not None else None,
                            "hasBookOdds": ov_odds is not None,
                            "projected": round(adj_sv_mu, 1),
                            "l5": calc_hit_bucket(sv_vals[:5], line_val),
                            "l10": calc_hit_bucket(sv_vals[:10], line_val),
                            "l20": calc_hit_bucket(sv_vals[:20], line_val),
                            "h2h": calc_hit_bucket(sv_h2h_vals, line_val),
                            "szn": calc_hit_bucket(sv_vals, line_val),
                        })

    # Default sort: highest L10 hit rate, then Over Chance%, then live book odds first
    prop_rows.sort(
        key=lambda r: (
            r["date"] == upcoming_games[0]["date"] if upcoming_games else False,
            r["hasBookOdds"],
            r["l10"]["pct"] if r["l10"]["pct"] is not None else -1.0,
            r["overChance"],
        ),
        reverse=True,
    )

    payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "season": "2026-27",
        "dates": sorted(set(g["date"] for g in upcoming_games)),
        "totalProps": len(prop_rows),
        "totalWithBookOdds": sum(1 for r in prop_rows if r["hasBookOdds"]),
        "games": games_out,
        "defenseVsPos": defense_vs_pos,
        "players": players_out,
        "props": prop_rows,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)
    out_text = json.dumps(payload, separators=(",", ":"))
    (OUT_DIR / "player_props.json").write_text(out_text, encoding="utf-8")
    (WEB_DATA_DIR / "player_props.json").write_text(out_text, encoding="utf-8")

    # Export lightweight grading_results.json (last 21 days of final game scores + player box scores)
    # so the dashboard can automatically grade personal My Plays (ML, Spread, O/U, BTTS 2+, Props, Parlays)
    today_et = datetime.now(ZoneInfo("America/New_York")).date()
    cutoff_date = (today_et - timedelta(days=21)).isoformat()

    team_logs_path = RAW_DIR / f"nhl_team_logs_{CURRENT_SEASON}.json"
    team_log_rows: list[dict[str, Any]] = []
    if team_logs_path.exists():
        raw_tl = json.loads(team_logs_path.read_text(encoding="utf-8"))
        team_log_rows = raw_tl.get("data", raw_tl) if isinstance(raw_tl, dict) else raw_tl

    by_game_sides: dict[int, dict[str, dict[str, Any]]] = {}
    for row in team_log_rows:
        gdate = str(row.get("gameDate", ""))[:10]
        if gdate < cutoff_date:
            continue
        gid = int(row["gameId"])
        hr = str(row.get("homeRoad", "")).upper()
        if hr in ("H", "R"):
            by_game_sides.setdefault(gid, {})[hr] = row

    graded_games: dict[str, dict[str, Any]] = {}
    for gid, sides in by_game_sides.items():
        h_row = sides.get("H")
        r_row = sides.get("R")
        if not h_row or not r_row:
            continue
        home_team = norm_team(r_row.get("opponentTeamAbbrev"))
        away_team = norm_team(h_row.get("opponentTeamAbbrev"))
        home_goals = int(h_row.get("goalsFor") or 0)
        away_goals = int(r_row.get("goalsFor") or 0)
        winner = home_team if int(h_row.get("wins") or 0) == 1 else away_team
        graded_games[str(gid)] = {
            "gameId": gid,
            "date": str(h_row.get("gameDate", ""))[:10],
            "awayTeam": away_team,
            "homeTeam": home_team,
            "awayGoals": away_goals,
            "homeGoals": home_goals,
            "totalGoals": home_goals + away_goals,
            "winner": winner,
        }

    graded_players: dict[str, dict[str, Any]] = {}
    for r in merged_2026:
        if r["gameDate"] < cutoff_date:
            continue
        gid_str = str(r["gameId"])
        if gid_str not in graded_games:
            continue
        graded_players[f"{r['gameId']}_{r['playerId']}"] = {
            "g": r["goals"],
            "a": r["assists"],
            "p": r["points"],
            "s": r["shots"],
            "b": r["blocks"],
            "hi": r["hits"],
            "pm": r["pim"],
            "t": r["toi"],
        }

    for g in goalie_2026:
        gdate = str(g.get("gameDate", ""))[:10]
        if gdate < cutoff_date:
            continue
        gid = int(g["gameId"])
        if str(gid) not in graded_games:
            continue
        pid = int(g["playerId"])
        graded_players[f"{gid}_{pid}"] = {
            "g": 0,
            "a": 0,
            "p": 0,
            "s": int(g.get("shotsAgainst") or 0),
            "b": 0,
            "hi": 0,
            "pm": 0,
            "t": round(float(g.get("timeOnIce") or 0) / 60.0, 1),
            "sv": int(g.get("saves") or 0),
        }

    grading_payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "cutoffDate": cutoff_date,
        "games": graded_games,
        "players": graded_players,
    }
    grading_text = json.dumps(grading_payload, separators=(",", ":"))
    (OUT_DIR / "grading_results.json").write_text(grading_text, encoding="utf-8")
    (WEB_DATA_DIR / "grading_results.json").write_text(grading_text, encoding="utf-8")

    elapsed = time.time() - t0
    size_kb = len(out_text.encode("utf-8")) / 1024.0
    grade_kb = len(grading_text.encode("utf-8")) / 1024.0
    print(
        f"  Wrote player_props.json ({size_kb:.0f} KB): {len(prop_rows):,} prop rows "
        f"({payload['totalWithBookOdds']:,} with live DK odds), {len(players_out):,} players"
    )
    print(
        f"  Wrote grading_results.json ({grade_kb:.0f} KB): {len(graded_games):,} final games, "
        f"{len(graded_players):,} player box scores in {elapsed:.1f}s"
    )
    return payload


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--force-fetch", action="store_true")
    args = parser.parse_args()
    generate_player_props(force_fetch=args.force_fetch)
