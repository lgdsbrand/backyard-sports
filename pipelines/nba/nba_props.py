#!/usr/bin/env python3
"""
Live NBA Player Props, Defense-vs-Position (DvP), 2-Season Game Logs, H2H,
Last-4 Same-Position Opponent Logs, and Daily Cheat Sheet Pipeline for Backyard Sports PropBot.

100% Free ESPN NBA APIs + DraftKings Live NBA Prop Lines (provider=100) — no API key required.
Outputs -> web/public/data/nba/player_props.json
"""

from __future__ import annotations

import concurrent.futures
import json
import math
import re
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
WEB_DATA_DIR = ROOT / "web" / "public" / "data" / "nba"
WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)
ET_TZ = ZoneInfo("America/New_York")

ESPN_SB = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
ESPN_SUMMARY = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary"
ESPN_TEAMS = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams?limit=40"
ESPN_TEAM_ROSTER = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{tid}/roster"
ESPN_TEAM_SCHED = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{tid}/schedule"
ESPN_ATHLETE_GL = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{aid}/gamelog"
ESPN_DK_PROPS = (
    "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/events/{eid}"
    "/competitions/{eid}/odds/100/propBets?limit=400"
)

CURRENT_SEASON_YR = 2027  # 2026-27 NBA season in ESPN convention
PRIOR_SEASON_YR = 2026    # 2025-26 NBA season for H2H history

PROP_TYPE_MAP: dict[str, tuple[str, str]] = {
    "Total Points": ("pts", "Points"),
    "Total Rebounds": ("reb", "Rebounds"),
    "Total Assists": ("ast", "Assists"),
    "Total 3-Point Field Goals": ("tpm", "3-Pointers Made"),
    "Total Points, Rebounds, and Assists": ("pra", "Pts + Reb + Ast"),
    "Total Points and Rebounds": ("pr", "Pts + Reb"),
    "Total Points and Assists": ("pa", "Pts + Ast"),
    "Total Assists and Rebounds": ("ra", "Reb + Ast"),
    "Total Blocks": ("blk", "Blocks"),
    "Total Steals": ("stl", "Steals"),
}

MARKET_LABELS = {
    "pts": "Points",
    "reb": "Rebounds",
    "ast": "Assists",
    "tpm": "3-Pointers Made",
    "pra": "Pts + Reb + Ast",
    "pr": "Pts + Reb",
    "pa": "Pts + Ast",
    "ra": "Reb + Ast",
    "blk": "Blocks",
    "stl": "Steals",
}


def fetch_json(url: str, retries: int = 3, timeout: int = 20) -> dict:
    headers = {"User-Agent": "Mozilla/5.0"}
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            if attempt == retries - 1:
                return {}
            time.sleep(0.6 * (attempt + 1))
    return {}


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    try:
        v = float(val)
        return default if (math.isnan(v) or math.isinf(v)) else v
    except Exception:
        return default


def _parse_made(val: Any) -> int:
    """Parse ESPN '3-7' made-attempted string -> made int."""
    s = str(val or "0")
    if "-" in s:
        try:
            return int(s.split("-")[0])
        except Exception:
            return 0
    try:
        return int(float(s))
    except Exception:
        return 0


def _parse_att(val: Any) -> int:
    s = str(val or "0")
    if "-" in s:
        try:
            return int(s.split("-")[1])
        except Exception:
            return 0
    return 0


def pos_group(raw_pos: str) -> str:
    p = (raw_pos or "G").upper().strip()
    if p in ("C",):
        return "C"
    if p in ("PF", "SF", "F", "F-C", "C-F"):
        return "F"
    return "G"


def american_to_implied(odds: int | None) -> float | None:
    if odds is None or odds == 0:
        return None
    if odds < 0:
        return (-odds) / (-odds + 100.0)
    return 100.0 / (odds + 100.0)


def prob_to_american(p: float) -> int:
    p = max(0.04, min(0.96, p))
    if p >= 0.5:
        return int(round(-100.0 * p / (1.0 - p)))
    return int(round(100.0 * (1.0 - p) / p))


def ordinal(n: int) -> str:
    if 11 <= (n % 100) <= 13:
        return f"{n}th"
    return f"{n}{['th', 'st', 'nd', 'rd', 'th'][min(n % 10, 4)]}"


def stat_from_game(g: dict, market: str) -> float:
    if market == "pts":
        return float(g["pts"])
    if market == "reb":
        return float(g["reb"])
    if market == "ast":
        return float(g["ast"])
    if market == "tpm":
        return float(g["tpm"])
    if market == "blk":
        return float(g["blk"])
    if market == "stl":
        return float(g["stl"])
    if market == "pra":
        return float(g["pts"] + g["reb"] + g["ast"])
    if market == "pr":
        return float(g["pts"] + g["reb"])
    if market == "pa":
        return float(g["pts"] + g["ast"])
    if market == "ra":
        return float(g["reb"] + g["ast"])
    return float(g["pts"])


def calc_hit_rate(games: list[dict], market: str, line: float, n: int | None = None) -> dict:
    sub = games[:n] if n else games
    if not sub:
        return {"hits": 0, "total": 0, "pct": None, "avg": None}
    vals = [stat_from_game(g, market) for g in sub]
    hits = sum(1 for v in vals if v > line)
    return {
        "hits": hits,
        "total": len(vals),
        "pct": round(100.0 * hits / len(vals), 1),
        "avg": round(sum(vals) / len(vals), 1),
    }


def fetch_upcoming_nba_games() -> tuple[list[dict], list[str]]:
    """Fetch NBA games across today, tomorrow, and day+2 (3-day window)."""
    now_et = datetime.now(ET_TZ)
    dates = [(now_et + timedelta(days=d)).strftime("%Y%m%d") for d in (0, 1, 2)]
    games: list[dict] = []
    iso_dates: list[str] = []

    for ymd in dates:
        iso_d = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
        sb = fetch_json(f"{ESPN_SB}?dates={ymd}")
        evs = sb.get("events") or []
        if evs:
            iso_dates.append(iso_d)
        for ev in evs:
            eid = str(ev.get("id", ""))
            comp = (ev.get("competitions") or [{}])[0]
            status_state = ((comp.get("status") or {}).get("type") or {}).get("state", "pre")
            if status_state == "post":
                continue
            comps = comp.get("competitors") or []
            home = next((c for c in comps if c.get("homeAway") == "home"), None)
            away = next((c for c in comps if c.get("homeAway") == "away"), None)
            if not home or not away:
                continue

            odds0 = (comp.get("odds") or [{}])[0]
            spread = odds0.get("spread")
            ou = odds0.get("overUnder")

            def tpack(c: dict) -> dict:
                t = c.get("team") or {}
                recs = c.get("records") or []
                rec = recs[0].get("summary", "") if recs else ""
                return {
                    "id": str(t.get("id", "")),
                    "abbrev": str(t.get("abbreviation", "")).upper(),
                    "name": t.get("displayName", ""),
                    "shortName": t.get("shortDisplayName", ""),
                    "logo": t.get("logo", ""),
                    "color": f"#{t['color']}" if t.get("color") else "#0284c7",
                    "record": rec,
                }

            start_iso = str(ev.get("date", ""))
            try:
                dt_et = datetime.fromisoformat(start_iso.replace("Z", "+00:00")).astimezone(ET_TZ)
                time_lbl = dt_et.strftime("%a, %-I:%M %p ET")
                short_time = dt_et.strftime("%-I:%M %p ET")
            except Exception:
                time_lbl = iso_d
                short_time = "TBD"

            games.append(
                {
                    "gameId": eid,
                    "date": iso_d,
                    "startTimeIso": start_iso,
                    "timeLabel": time_lbl,
                    "shortTime": short_time,
                    "venue": (comp.get("venue") or {}).get("fullName", ""),
                    "home": tpack(home),
                    "away": tpack(away),
                    "spread": float(spread) if spread is not None else None,
                    "overUnder": float(ou) if ou is not None else None,
                }
            )
    return games, sorted(set(iso_dates))


def build_league_dvp_and_defense() -> tuple[dict[str, dict], dict[str, dict[str, list[dict]]]]:
    """
    Build REAL 30-team NBA Defensive Rating, Pace, and Opponent Defense-vs-Position (DvP)
    plus 'Last 4 Same-Position Players vs Each Team' from completed 2026-27 NBA box scores!
    """
    teams_data = fetch_json(ESPN_TEAMS)
    leagues = ((teams_data.get("sports") or [{}])[0].get("leagues") or [{}])[0]
    team_entries = [t.get("team") or {} for t in (leagues.get("teams") or [])]

    all_tids = [str(t.get("id", "")) for t in team_entries if t.get("id")]
    tid_to_abbr = {str(t.get("id", "")): str(t.get("abbreviation", "")).upper() for t in team_entries if t.get("id")}

    # Collect unique completed 2026-27 event IDs across all 30 teams (last ~14 games per team -> ~210 box scores)
    recent_event_ids: set[str] = set()
    team_sched_events: dict[str, list[str]] = {}

    def get_sched(tid: str) -> tuple[str, list[str]]:
        sc = fetch_json(ESPN_TEAM_SCHED.format(tid=tid))
        comp_ids = []
        for ev in sc.get("events") or []:
            comp = (ev.get("competitions") or [{}])[0]
            st = ((comp.get("status") or {}).get("type") or {}).get("completed", False)
            if st and ev.get("id"):
                comp_ids.append(str(ev["id"]))
        return tid, comp_ids[-12:]  # Last 12 completed games per team = ~180 unique box scores (fast & fresh!)

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        for tid, eids in pool.map(get_sched, all_tids):
            team_sched_events[tid] = eids
            recent_event_ids.update(eids)

    print(f"  Fetching {len(recent_event_ids)} recent 2026-27 NBA box scores for real DvP, Pace & DefRtg...", flush=True)

    # Accumulators keyed by defending team abbreviation
    # team_def_totals[def_abbr] = list of game-level {pts_allowed, poss}
    team_def_games: dict[str, list[dict]] = defaultdict(list)
    # dvp_allowed[def_abbr][pos_grp] = list of per-game totals allowed to that position group
    dvp_game_totals: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    # last_pos_vs[def_abbr][pos_grp] = list of individual starter/rotation player performances vs def_abbr
    pos_logs_vs: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))

    def parse_box(eid: str) -> dict:
        return fetch_json(f"{ESPN_SUMMARY}?event={eid}")

    summaries = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        for summ in pool.map(parse_box, sorted(recent_event_ids)):
            if summ:
                summaries.append(summ)

    for summ in summaries:
        hdr = (summ.get("header") or {}).get("competitions") or [{}]
        hcomp = hdr[0] if hdr else {}
        gdate = str(hcomp.get("date", ""))[:10]
        box = summ.get("boxscore") or {}
        b_teams = box.get("teams") or []
        b_players = box.get("players") or []
        if len(b_teams) != 2 or len(b_players) != 2:
            continue

        # Team abbreviations & points / possessions
        team_meta = {}
        for bt in b_teams:
            t_obj = bt.get("team") or {}
            abbr = str(t_obj.get("abbreviation", "")).upper()
            stats_map = {s.get("name"): s.get("displayValue") for s in (bt.get("statistics") or [])}
            fga = _parse_att(stats_map.get("fieldGoalsMade-fieldGoalsAttempted", "0-0"))
            fta = _parse_att(stats_map.get("freeThrowsMade-freeThrowsAttempted", "0-0"))
            oreb = _safe_float(stats_map.get("offensiveRebounds"), 0.0)
            tov = _safe_float(stats_map.get("turnovers"), _safe_float(stats_map.get("totalTurnovers"), 13.0))
            pts = (
                2 * (_parse_made(stats_map.get("fieldGoalsMade-fieldGoalsAttempted", "0-0")) - _parse_made(stats_map.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted", "0-0")))
                + 3 * _parse_made(stats_map.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted", "0-0"))
                + _parse_made(stats_map.get("freeThrowsMade-freeThrowsAttempted", "0-0"))
            )
            poss = max(80.0, fga - oreb + tov + 0.44 * fta)
            team_meta[abbr] = {"pts": pts, "poss": poss}

        abbrs = list(team_meta.keys())
        if len(abbrs) != 2:
            continue
        t0, t1 = abbrs[0], abbrs[1]
        game_pace = 0.5 * (team_meta[t0]["poss"] + team_meta[t1]["poss"])
        team_def_games[t0].append({"ptsAllowed": team_meta[t1]["pts"], "poss": game_pace})
        team_def_games[t1].append({"ptsAllowed": team_meta[t0]["pts"], "poss": game_pace})

        # Player positional production allowed by opponent
        for bp in b_players:
            off_abbr = str((bp.get("team") or {}).get("abbreviation", "")).upper()
            def_abbr = t1 if off_abbr == t0 else t0
            stat_blk = (bp.get("statistics") or [{}])[0]
            keys = stat_blk.get("keys") or stat_blk.get("names") or []
            athletes = stat_blk.get("athletes") or []

            pos_sums: dict[str, dict[str, float]] = {
                "G": {"pts": 0.0, "reb": 0.0, "ast": 0.0, "tpm": 0.0, "pra": 0.0, "blk": 0.0, "stl": 0.0},
                "F": {"pts": 0.0, "reb": 0.0, "ast": 0.0, "tpm": 0.0, "pra": 0.0, "blk": 0.0, "stl": 0.0},
                "C": {"pts": 0.0, "reb": 0.0, "ast": 0.0, "tpm": 0.0, "pra": 0.0, "blk": 0.0, "stl": 0.0},
            }

            for row in athletes:
                ath = row.get("athlete") or {}
                vals = row.get("stats") or []
                if not vals or len(vals) < 6:
                    continue
                kv = dict(zip(keys, vals))
                mins = _safe_float(kv.get("MIN") or kv.get("minutes"), 0.0)
                if mins < 8.0:
                    continue
                pts = _safe_float(kv.get("PTS") or kv.get("points"), 0.0)
                reb = _safe_float(kv.get("REB") or kv.get("rebounds"), 0.0)
                ast = _safe_float(kv.get("AST") or kv.get("assists"), 0.0)
                tpm = float(_parse_made(kv.get("3PT") or kv.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted") or "0-0"))
                blk = _safe_float(kv.get("BLK") or kv.get("blocks"), 0.0)
                stl = _safe_float(kv.get("STL") or kv.get("steals"), 0.0)
                raw_p = (ath.get("position") or {}).get("abbreviation", "G")
                pg = pos_group(raw_p)

                pos_sums[pg]["pts"] += pts
                pos_sums[pg]["reb"] += reb
                pos_sums[pg]["ast"] += ast
                pos_sums[pg]["tpm"] += tpm
                pos_sums[pg]["pra"] += pts + reb + ast
                pos_sums[pg]["blk"] += blk
                pos_sums[pg]["stl"] += stl

                if mins >= 20.0 or row.get("starter"):
                    pos_logs_vs[def_abbr][pg].append(
                        {
                            "date": gdate,
                            "name": ath.get("shortName") or ath.get("displayName", ""),
                            "team": off_abbr,
                            "pos": raw_p,
                            "min": int(round(mins)),
                            "pts": int(round(pts)),
                            "reb": int(round(reb)),
                            "ast": int(round(ast)),
                            "tpm": int(round(tpm)),
                            "pra": int(round(pts + reb + ast)),
                            "blk": int(round(blk)),
                            "stl": int(round(stl)),
                        }
                    )

            for pg in ("G", "F", "C"):
                dvp_game_totals[def_abbr][pg].append(pos_sums[pg])

    # Aggregate 30-team profiles & compute ranks (1 = toughest / lowest allowed, 30 = weakest / most allowed!)
    team_profiles: dict[str, dict] = {}
    for abbr in set(tid_to_abbr.values()):
        dgames = team_def_games.get(abbr, [])
        if dgames:
            tot_pts = sum(x["ptsAllowed"] for x in dgames)
            tot_poss = sum(x["poss"] for x in dgames)
            def_rtg = 100.0 * tot_pts / max(1.0, tot_poss)
            pace = tot_poss / len(dgames)
            opp_ppg = tot_pts / len(dgames)
        else:
            def_rtg, pace, opp_ppg = 113.5, 99.0, 113.0

        dvp_avg: dict[str, dict[str, float]] = {}
        for pg in ("G", "F", "C"):
            glist = dvp_game_totals.get(abbr, {}).get(pg, [])
            n = max(1, len(glist))
            dvp_avg[pg] = {
                mk: round(sum(x[mk] for x in glist) / n, 1) if glist else 0.0
                for mk in ("pts", "reb", "ast", "tpm", "pra", "blk", "stl")
            }

        team_profiles[abbr] = {
            "abbrev": abbr,
            "gamesSampled": len(dgames),
            "defRating": round(def_rtg, 1),
            "pace": round(pace, 1),
            "oppPpg": round(opp_ppg, 1),
            "dvpAllowed": dvp_avg,
            "dvpRanks": {"G": {}, "F": {}, "C": {}},
        }

    # Rank Def Rating (1 = best/lowest, 30 = worst/highest) & Pace (1 = fastest, 30 = slowest)
    all_abbrs = sorted(team_profiles.keys())
    by_def = sorted(all_abbrs, key=lambda a: team_profiles[a]["defRating"])
    for r, a in enumerate(by_def, 1):
        team_profiles[a]["defRank"] = r

    by_pace = sorted(all_abbrs, key=lambda a: team_profiles[a]["pace"], reverse=True)
    for r, a in enumerate(by_pace, 1):
        team_profiles[a]["paceRank"] = r

    # Rank DvP (1 = fewest allowed / toughest defense, 30 = most allowed / weakest defense!)
    for pg in ("G", "F", "C"):
        for mk in ("pts", "reb", "ast", "tpm", "pra", "blk", "stl"):
            ordered = sorted(all_abbrs, key=lambda a: team_profiles[a]["dvpAllowed"][pg][mk])
            for r, a in enumerate(ordered, 1):
                team_profiles[a]["dvpRanks"][pg][mk] = r

    # Keep latest 6 players per position vs each team (for "Last 4 Centers vs OKC" widget!)
    last_vs_clean: dict[str, dict[str, list[dict]]] = {}
    for abbr in all_abbrs:
        last_vs_clean[abbr] = {}
        for pg in ("G", "F", "C"):
            arr = sorted(pos_logs_vs.get(abbr, {}).get(pg, []), key=lambda x: (x["date"], x["min"]), reverse=True)
            # Deduplicate by (date, name) and keep top 6
            seen = set()
            uniq = []
            for item in arr:
                k = (item["date"], item["name"])
                if k not in seen:
                    seen.add(k)
                    uniq.append(item)
                if len(uniq) >= 6:
                    break
            last_vs_clean[abbr][pg] = uniq

    return team_profiles, last_vs_clean


def fetch_dk_props_for_game(eid: str) -> dict[tuple[str, str], list[dict]]:
    """
    Fetch DraftKings live NBA player props for an event.
    Returns map[(athleteId, marketKey)] -> list of {line, overOdds, underOdds, openLine}.
    """
    data = fetch_json(ESPN_DK_PROPS.format(eid=eid))
    items = data.get("items") or []
    grouped: dict[tuple[str, str, float], list[dict]] = defaultdict(list)

    for it in items:
        t_name = (it.get("type") or {}).get("name", "")
        if t_name not in PROP_TYPE_MAP:
            continue
        ath_ref = (it.get("athlete") or {}).get("$ref", "")
        m = re.search(r"/athletes/(\d+)", ath_ref)
        if not m:
            continue
        aid = m.group(1)
        mkey = PROP_TYPE_MAP[t_name][0]
        cur_t = (it.get("current") or {}).get("target") or {}
        line_v = cur_t.get("value")
        if line_v is None:
            continue
        line_f = round(float(line_v), 1)
        open_v = ((it.get("open") or {}).get("target") or {}).get("value")
        am_raw = ((it.get("odds") or {}).get("american") or {}).get("value")
        try:
            am_int = int(str(am_raw).replace("+", "").replace("EVEN", "100"))
        except Exception:
            am_int = -110
        grouped[(aid, mkey, line_f)].append({"odds": am_int, "openLine": float(open_v) if open_v is not None else None})

    out: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for (aid, mkey, line_f), entries in grouped.items():
        if len(entries) >= 2:
            over_o = entries[0]["odds"]
            under_o = entries[1]["odds"]
        else:
            over_o = entries[0]["odds"]
            under_o = None
        out[(aid, mkey)].append(
            {
                "line": line_f,
                "overOdds": over_o,
                "underOdds": under_o,
                "openLine": entries[0]["openLine"],
            }
        )

    # Sort lines so the main 2-way line (closest to -110) is first
    for k in out:
        out[k].sort(key=lambda x: (0 if x["underOdds"] is not None else 1, abs((x["overOdds"] or -110) + 110)))
    return out


def parse_athlete_gamelog(raw: dict) -> list[dict]:
    """Parse ESPN athlete gamelog JSON into chronological-desc list of games."""
    if not raw:
        return []
    labels = raw.get("labels") or []
    events_meta = raw.get("events") or {}
    out: list[dict] = []

    for st in raw.get("seasonTypes") or []:
        for cat in st.get("categories") or []:
            for ev in cat.get("events") or []:
                eid = str(ev.get("eventId", ""))
                stats = ev.get("stats") or []
                if not stats or len(stats) < 10:
                    continue
                kv = dict(zip(labels, stats))
                mins = _safe_float(kv.get("MIN"), 0.0)
                if mins <= 0.5:
                    continue
                meta = events_meta.get(eid) or {}
                opp = meta.get("opponent") or {}
                opp_abbr = str(opp.get("abbreviation", "")).upper()
                at_vs = str(meta.get("atVs", "vs")).lower()
                is_home = at_vs == "vs"
                dt = str(meta.get("gameDate", ""))[:10]

                pts = int(round(_safe_float(kv.get("PTS"), 0.0)))
                reb = int(round(_safe_float(kv.get("REB"), 0.0)))
                ast = int(round(_safe_float(kv.get("AST"), 0.0)))
                tpm = _parse_made(kv.get("3PT", "0-0"))
                tpa = _parse_att(kv.get("3PT", "0-0"))
                fga = _parse_att(kv.get("FG", "0-0"))
                blk = int(round(_safe_float(kv.get("BLK"), 0.0)))
                stl = int(round(_safe_float(kv.get("STL"), 0.0)))
                tov = int(round(_safe_float(kv.get("TO"), 0.0)))

                out.append(
                    {
                        "eventId": eid,
                        "date": dt,
                        "opp": opp_abbr,
                        "isHome": is_home,
                        "result": str(meta.get("gameResult", "")),
                        "min": int(round(mins)),
                        "pts": pts,
                        "reb": reb,
                        "ast": ast,
                        "tpm": tpm,
                        "tpa": tpa,
                        "fga": fga,
                        "blk": blk,
                        "stl": stl,
                        "to": tov,
                    }
                )

    # Deduplicate by eventId and sort newest first
    seen = set()
    uniq = []
    for g in sorted(out, key=lambda x: x["date"], reverse=True):
        if g["eventId"] not in seen:
            seen.add(g["eventId"])
            uniq.append(g)
    return uniq


def build_nba_props() -> None:
    t0 = time.time()
    print("=== Building Backyard Sports NBA PropBot & Cheat Sheet ===", flush=True)
    games, iso_dates = fetch_upcoming_nba_games()
    print(f"Found {len(games)} upcoming NBA games across {iso_dates}", flush=True)
    if not games:
        print("No upcoming NBA games found!", flush=True)
        return

    # 1. Build 30-team Defense, Pace & Positional DvP + Last-4 Position vs Opp
    team_profiles, last_vs_pos = build_league_dvp_and_defense()
    print(f"Built 30-team DvP, Pace & DefRtg profiles ({time.time() - t0:.1f}s)", flush=True)

    # 2. Fetch DraftKings Live Props + Live Injuries for each upcoming game
    dk_props_by_game: dict[str, dict] = {}
    injuries_by_team: dict[str, list[dict]] = defaultdict(list)

    def fetch_game_extras(g: dict) -> tuple[str, dict, dict]:
        eid = g["gameId"]
        dk = fetch_dk_props_for_game(eid)
        summ = fetch_json(f"{ESPN_SUMMARY}?event={eid}")
        inj_map: dict[str, list[dict]] = {}
        for blk in summ.get("injuries") or []:
            t_abbr = str((blk.get("team") or {}).get("abbreviation", "")).upper()
            injs = []
            for ij in blk.get("injuries") or []:
                ath = ij.get("athlete") or {}
                injs.append(
                    {
                        "athleteId": str(ath.get("id", "")),
                        "name": ath.get("displayName") or ath.get("shortName", ""),
                        "pos": (ath.get("position") or {}).get("abbreviation", ""),
                        "status": ij.get("status", ""),
                        "detail": (ij.get("details") or {}).get("detail") or ij.get("shortComment", ""),
                    }
                )
            if t_abbr:
                inj_map[t_abbr] = injs
        return eid, dk, inj_map

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for eid, dk, inj_map in pool.map(fetch_game_extras, games):
            dk_props_by_game[eid] = dk
            for tabbr, ilist in inj_map.items():
                injuries_by_team[tabbr] = ilist

    total_dk_markets = sum(len(v) for v in dk_props_by_game.values())
    print(f"Fetched {total_dk_markets} live DraftKings (player, market) pairs across {len(games)} games", flush=True)

    # 3. Fetch Rosters for all teams playing in the 3-day slate
    playing_teams: dict[str, dict] = {}
    for g in games:
        playing_teams[g["home"]["id"]] = g["home"]
        playing_teams[g["away"]["id"]] = g["away"]

    roster_by_tid: dict[str, list[dict]] = {}

    def get_roster(tid: str) -> tuple[str, list[dict]]:
        r = fetch_json(ESPN_TEAM_ROSTER.format(tid=tid))
        athletes = []
        for a in r.get("athletes") or []:
            aid = str(a.get("id", ""))
            if not aid:
                continue
            athletes.append(
                {
                    "id": aid,
                    "name": a.get("displayName", ""),
                    "shortName": a.get("shortName", ""),
                    "jersey": str(a.get("jersey", "")),
                    "pos": (a.get("position") or {}).get("abbreviation", "G"),
                    "posGroup": pos_group((a.get("position") or {}).get("abbreviation", "G")),
                    "height": a.get("displayHeight", ""),
                    "weight": a.get("displayWeight", ""),
                    "age": a.get("age"),
                    "headshot": (a.get("headshot") or {}).get("href")
                    or f"https://a.espncdn.com/i/headshots/nba/players/full/{aid}.png",
                }
            )
        return tid, athletes

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        for tid, aths in pool.map(get_roster, list(playing_teams.keys())):
            roster_by_tid[tid] = aths

    # Identify all unique athletes to fetch 2-season gamelogs for (all DK-prop players + top 10 roster players/team)
    athlete_ids_needed: set[str] = set()
    for dk_map in dk_props_by_game.values():
        for (aid, _) in dk_map:
            athlete_ids_needed.add(aid)
    for tid, aths in roster_by_tid.items():
        for a in aths[:12]:
            athlete_ids_needed.add(a["id"])

    print(f"Fetching 2-season gamelogs (2026-27 + 2025-26 H2H) for {len(athlete_ids_needed)} NBA players...", flush=True)

    gamelogs_curr: dict[str, list[dict]] = {}
    gamelogs_prev: dict[str, list[dict]] = {}

    def fetch_two_seasons(aid: str) -> tuple[str, list[dict], list[dict]]:
        c_raw = fetch_json(ESPN_ATHLETE_GL.format(aid=aid))
        p_raw = fetch_json(f"{ESPN_ATHLETE_GL.format(aid=aid)}?season={PRIOR_SEASON_YR}")
        return aid, parse_athlete_gamelog(c_raw), parse_athlete_gamelog(p_raw)

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        for aid, cur_gl, prev_gl in pool.map(fetch_two_seasons, sorted(athlete_ids_needed)):
            gamelogs_curr[aid] = cur_gl
            gamelogs_prev[aid] = prev_gl

    print(f"Gamelogs loaded ({time.time() - t0:.1f}s). Scoring props & building Cheat Sheet...", flush=True)

    # Map injury status by athleteId
    inj_by_aid: dict[str, dict] = {}
    for tabbr, ilist in injuries_by_team.items():
        for ij in ilist:
            if ij["athleteId"]:
                inj_by_aid[ij["athleteId"]] = ij

    # Build Player Cards & Prop Rows
    players_index: dict[str, dict] = {}
    prop_rows: list[dict] = []

    for g in games:
        eid = g["gameId"]
        dk_map = dk_props_by_game.get(eid) or {}

        for side in ("away", "home"):
            team = g[side]
            opp = g["home" if side == "away" else "away"]
            is_home = side == "home"
            t_abbr = team["abbrev"]
            opp_abbr = opp["abbrev"]
            opp_prof = team_profiles.get(opp_abbr) or {
                "defRating": 113.5, "defRank": 15, "pace": 99.0, "paceRank": 15,
                "dvpAllowed": {"G": {}, "F": {}, "C": {}}, "dvpRanks": {"G": {}, "F": {}, "C": {}},
            }

            # Compute key OUT teammates (PPG >= 12) for Usage Boost alerts!
            out_stars: list[dict] = []
            for a in roster_by_tid.get(team["id"], []):
                ij = inj_by_aid.get(a["id"])
                if ij and any(w in ij["status"].upper() for w in ("OUT", "DOUBT", "SUSP")):
                    gl = gamelogs_curr.get(a["id"], [])
                    if gl:
                        avg_p = sum(x["pts"] for x in gl) / len(gl)
                        avg_a = sum(x["ast"] for x in gl) / len(gl)
                        avg_r = sum(x["reb"] for x in gl) / len(gl)
                        if avg_p >= 11.5:
                            out_stars.append(
                                {
                                    "name": a["name"],
                                    "pos": a["pos"],
                                    "ppg": round(avg_p, 1),
                                    "apg": round(avg_a, 1),
                                    "rpg": round(avg_r, 1),
                                    "status": ij["status"],
                                }
                            )
            out_stars.sort(key=lambda x: x["ppg"], reverse=True)

            for a in roster_by_tid.get(team["id"], []):
                aid = a["id"]
                gl_cur = gamelogs_curr.get(aid, [])
                gl_prev = gamelogs_prev.get(aid, [])
                if len(gl_cur) < 3:
                    continue

                avg_min = sum(x["min"] for x in gl_cur[:10]) / min(10, len(gl_cur))
                has_any_dk = any((aid, mk) in dk_map for mk in MARKET_LABELS)
                if avg_min < 14.0 and not has_any_dk:
                    continue

                ij = inj_by_aid.get(aid)
                inj_status = ij["status"] if ij else None
                is_out = bool(inj_status and any(w in inj_status.upper() for w in ("OUT", "SUSP")))
                if is_out:
                    continue

                # H2H games vs tonight's opponent across BOTH 2026-27 and 2025-26!
                combined_gl = gl_cur + gl_prev
                h2h_games = [x for x in combined_gl if x["opp"] == opp_abbr][:6]
                split_games = [x for x in gl_cur if x["isHome"] == is_home][:10]

                # Save compact player dossier for client-side Ask PropBot & Alt-Line Slider!
                pkey = f"{eid}-{aid}"
                avg_pts = round(sum(x["pts"] for x in gl_cur) / len(gl_cur), 1)
                avg_reb = round(sum(x["reb"] for x in gl_cur) / len(gl_cur), 1)
                avg_ast = round(sum(x["ast"] for x in gl_cur) / len(gl_cur), 1)
                avg_tpm = round(sum(x["tpm"] for x in gl_cur) / len(gl_cur), 1)

                pg = a["posGroup"]
                players_index[pkey] = {
                    "playerKey": pkey,
                    "athleteId": aid,
                    "gameId": eid,
                    "date": g["date"],
                    "timeLabel": g["timeLabel"],
                    "shortTime": g["shortTime"],
                    "venue": g["venue"],
                    "name": a["name"],
                    "shortName": a["shortName"],
                    "jersey": a["jersey"],
                    "pos": a["pos"],
                    "posGroup": pg,
                    "height": a["height"],
                    "weight": a["weight"],
                    "age": a["age"],
                    "headshot": a["headshot"],
                    "team": t_abbr,
                    "teamName": team["name"],
                    "teamLogo": team["logo"],
                    "teamColor": team["color"],
                    "opponent": opp_abbr,
                    "oppName": opp["name"],
                    "oppLogo": opp["logo"],
                    "isHome": is_home,
                    "injuryStatus": inj_status,
                    "injuryDetail": ij["detail"] if ij else "",
                    "outTeammates": out_stars[:3],
                    "seasonAvgs": {
                        "min": round(avg_min, 1),
                        "pts": avg_pts,
                        "reb": avg_reb,
                        "ast": avg_ast,
                        "tpm": avg_tpm,
                        "pra": round(avg_pts + avg_reb + avg_ast, 1),
                    },
                    "oppDefense": {
                        "defRating": opp_prof["defRating"],
                        "defRank": opp_prof["defRank"],
                        "pace": opp_prof["pace"],
                        "paceRank": opp_prof["paceRank"],
                        "dvpAllowed": opp_prof["dvpAllowed"].get(pg, {}),
                        "dvpRanks": opp_prof["dvpRanks"].get(pg, {}),
                    },
                    "last4PosVsOpp": (last_vs_pos.get(opp_abbr, {}).get(pg, []))[:4],
                    "gameLog": gl_cur[:15],
                    "h2hLog": h2h_games,
                }

                # Determine which markets to generate rows for (all DK markets, or core 5 if DK not open yet)
                dk_markets_for_player = [mk for mk in MARKET_LABELS if (aid, mk) in dk_map]
                target_markets = dk_markets_for_player if dk_markets_for_player else (
                    ["pts", "reb", "ast", "tpm", "pra"] if avg_min >= 22.0 else ["pts", "reb", "ast"]
                )

                for mk in target_markets:
                    dk_lines = dk_map.get((aid, mk)) or []
                    if dk_lines:
                        main_dk = dk_lines[0]
                        line_val = main_dk["line"]
                        over_odds = main_dk["overOdds"]
                        under_odds = main_dk["underOdds"]
                        has_book = True
                        alt_lines = [
                            {"line": x["line"], "overOdds": x["overOdds"], "underOdds": x["underOdds"]}
                            for x in dk_lines[:6]
                        ]
                    else:
                        # Synthetic half-point line centered on player's L10/Season average (marked hasBookOdds=False)
                        l10_vals = [stat_from_game(x, mk) for x in gl_cur[:10]]
                        est = sum(l10_vals) / len(l10_vals)
                        if mk in ("tpm", "blk", "stl") and est < 0.7:
                            continue
                        line_val = max(0.5, math.floor(est) + 0.5)
                        over_odds = None
                        under_odds = None
                        has_book = False
                        alt_lines = []

                    l5 = calc_hit_rate(gl_cur, mk, line_val, 5)
                    l10 = calc_hit_rate(gl_cur, mk, line_val, 10)
                    l20 = calc_hit_rate(gl_cur, mk, line_val, 20)
                    szn = calc_hit_rate(gl_cur, mk, line_val, None)
                    spl = calc_hit_rate(split_games, mk, line_val, None)
                    h2h = calc_hit_rate(h2h_games, mk, line_val, None)

                    # DvP rank for this stat (map combo markets to pts/pra)
                    dvp_key = mk if mk in ("pts", "reb", "ast", "tpm", "pra", "blk", "stl") else ("pra" if mk in ("pr", "pa", "ra") else "pts")
                    dvp_rank = int(opp_prof["dvpRanks"].get(pg, {}).get(dvp_key, 15))
                    dvp_allowed = float(opp_prof["dvpAllowed"].get(pg, {}).get(dvp_key, 0.0))
                    def_rank = int(opp_prof["defRank"])
                    pace_rank = int(opp_prof["paceRank"])

                    # 0-100 Matchup Score (like Breanna Stewart Screenshot 2: 73 of 100 Favorable!)
                    # Higher DvP rank (closer to 30 = weaker defense) + higher defRank (30 = worst D) + faster pace (1 = fastest) = higher score!
                    dvp_norm = (dvp_rank - 1) / 29.0 * 100.0
                    def_norm = (def_rank - 1) / 29.0 * 100.0
                    pace_norm = (30 - pace_rank) / 29.0 * 100.0
                    h2h_norm = h2h["pct"] if (h2h["total"] >= 2 and h2h["pct"] is not None) else 50.0
                    matchup_score = int(round(max(12.0, min(96.0, 0.48 * dvp_norm + 0.22 * def_norm + 0.16 * pace_norm + 0.14 * h2h_norm))))
                    matchup_label = "Favorable" if matchup_score >= 64 else ("Tough" if matchup_score <= 38 else "Neutral")

                    # Calibrated PropBot's Chance % (Over probability)
                    p_l10 = (l10["pct"] or 50.0) / 100.0
                    p_szn = (szn["pct"] or 50.0) / 100.0
                    p_l5 = (l5["pct"] or 50.0) / 100.0
                    p_spl = (spl["pct"] / 100.0) if (spl["total"] >= 3 and spl["pct"] is not None) else p_szn
                    p_h2h = (h2h["pct"] / 100.0) if (h2h["total"] >= 2 and h2h["pct"] is not None) else p_szn

                    # Projection margin boost
                    proj_avg = 0.50 * (l10["avg"] or 0.0) + 0.35 * (szn["avg"] or 0.0) + 0.15 * (l5["avg"] or 0.0)
                    # DvP + Pace multiplier (+/- 7%)
                    dvp_adj = ((dvp_rank - 15.5) / 14.5) * 0.065
                    pace_adj = ((15.5 - pace_rank) / 14.5) * 0.025
                    # Usage boost if a 15+ PPG teammate is OUT!
                    usage_boost_pts = sum(max(0.0, (x["ppg"] - 11.0) * 0.08) for x in out_stars[:2])
                    usage_prob_boost = min(0.055, usage_boost_pts * 0.03) if mk in ("pts", "ast", "pra", "pr", "pa", "tpm") else 0.0

                    proj_final = max(0.2, proj_avg * (1.0 + dvp_adj + pace_adj) + (usage_boost_pts * 0.45 if mk in ("pts", "pra", "pr", "pa") else 0.0))

                    # Empirical + Matchup + Usage blended Over probability
                    raw_over_p = (
                        0.38 * p_l10
                        + 0.24 * p_szn
                        + 0.14 * p_l5
                        + 0.12 * p_spl
                        + 0.12 * p_h2h
                        + dvp_adj * 0.9
                        + pace_adj * 0.6
                        + usage_prob_boost
                    )
                    # Shrink mildly toward 50% to avoid extreme 99% overconfidence
                    over_prob = max(0.08, min(0.92, 0.84 * raw_over_p + 0.16 * 0.50))
                    under_prob = 1.0 - over_prob

                    imp_over = american_to_implied(over_odds) if has_book else None
                    imp_under = american_to_implied(under_odds) if (has_book and under_odds is not None) else None
                    over_edge = round((over_prob - imp_over) * 100.0, 1) if imp_over is not None else None
                    under_edge = round((under_prob - imp_under) * 100.0, 1) if imp_under is not None else None

                    # Cheat Sheet Tags
                    tags: list[str] = []
                    if dvp_rank >= 21 and (l10["pct"] or 0) >= 60 and over_prob >= 0.58:
                        tags.append("weak_def")
                    if (l10["pct"] or 0) >= 80 and (szn["pct"] or 0) >= 65 and over_prob >= 0.65:
                        tags.append("high_hit")
                    if over_edge is not None and over_edge >= 5.0 and over_prob >= 0.56:
                        tags.append("ev_plus")
                    if usage_prob_boost >= 0.025 and over_prob >= 0.56:
                        tags.append("usage_boost")
                    if dvp_rank <= 7 and (l10["pct"] or 100) <= 35 and under_prob >= 0.62 and under_odds is not None:
                        tags.append("fade_under")

                    prop_rows.append(
                        {
                            "id": f"nba-{eid}-{aid}-{mk}-{str(line_val).replace('.', '_')}",
                            "playerKey": pkey,
                            "athleteId": aid,
                            "gameId": eid,
                            "date": g["date"],
                            "shortTime": g["shortTime"],
                            "name": a["name"],
                            "pos": a["pos"],
                            "posGroup": pg,
                            "headshot": a["headshot"],
                            "team": t_abbr,
                            "teamLogo": team["logo"],
                            "opponent": opp_abbr,
                            "oppLogo": opp["logo"],
                            "isHome": is_home,
                            "market": mk,
                            "marketLabel": MARKET_LABELS[mk],
                            "line": line_val,
                            "projection": round(proj_final, 1),
                            "hasBookOdds": has_book,
                            "overOdds": over_odds,
                            "underOdds": under_odds,
                            "fairOverOdds": prob_to_american(over_prob),
                            "fairUnderOdds": prob_to_american(under_prob),
                            "overChance": round(over_prob * 100.0, 1),
                            "underChance": round(under_prob * 100.0, 1),
                            "overEdge": over_edge,
                            "underEdge": under_edge,
                            "matchupScore": matchup_score,
                            "matchupLabel": matchup_label,
                            "oppDefRank": dvp_rank,  # 1=toughest, 30=weakest DvP!
                            "oppDvpAllowed": dvp_allowed,
                            "oppDvpRankLabel": f"{ordinal(31 - dvp_rank)} Most" if dvp_rank >= 16 else f"{ordinal(dvp_rank)} Fewest",
                            "oppTeamDefRank": def_rank,
                            "oppPaceRank": pace_rank,
                            "l5": l5,
                            "l10": l10,
                            "l20": l20,
                            "szn": szn,
                            "split": spl,
                            "h2h": h2h,
                            "outTeammates": out_stars[:2],
                            "altLines": alt_lines,
                            "cheatTags": tags,
                        }
                    )

    # Sort props by composite PropBot Score
    prop_rows.sort(
        key=lambda r: (
            1 if r["hasBookOdds"] else 0,
            (r["overEdge"] or 0.0) * 2.0 + r["overChance"] * 0.5 + (r["l10"]["pct"] or 50.0) * 0.35 + (r["oppDefRank"] - 15) * 0.4,
        ),
        reverse=True,
    )

    payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "season": "2026-27",
        "dates": iso_dates,
        "games": games,
        "teamDefense": team_profiles,
        "players": players_index,
        "props": prop_rows,
    }

    out_path = WEB_DATA_DIR / "player_props.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, separators=(",", ":"))

    weak_cnt = sum(1 for r in prop_rows if "weak_def" in r["cheatTags"])
    hi_cnt = sum(1 for r in prop_rows if "high_hit" in r["cheatTags"])
    ev_cnt = sum(1 for r in prop_rows if "ev_plus" in r["cheatTags"])
    usg_cnt = sum(1 for r in prop_rows if "usage_boost" in r["cheatTags"])
    und_cnt = sum(1 for r in prop_rows if "fade_under" in r["cheatTags"])
    print(
        f"\nSaved {len(prop_rows):,} NBA props ({len(players_index)} players, {len(games)} games) in {time.time() - t0:.1f}s -> {out_path}\n"
        f"Cheat Sheet Counts: Weak Def={weak_cnt} | High Hit={hi_cnt} | EV+={ev_cnt} | Usage Boost={usg_cnt} | Fade Under={und_cnt}",
        flush=True,
    )


if __name__ == "__main__":
    build_nba_props()
