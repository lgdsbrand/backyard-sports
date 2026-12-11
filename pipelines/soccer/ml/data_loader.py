"""Multi-source data ingestion & caching: football-data.co.uk CSVs + ESPN Soccer API."""

from __future__ import annotations

import io
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pandas as pd

from .config import (
    CACHE_DIR,
    CURRENT_SEASON,
    LEAGUES,
    SEASONS,
    get_optional_odds_api_key,
)
from .team_names import normalize_team_name

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"
}


def _cache_path(name: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return CACHE_DIR / name


def _is_fresh(path: Path, max_age_seconds: int) -> bool:
    if not path.exists():
        return False
    if max_age_seconds < 0:
        return True
    return (time.time() - path.stat().st_mtime) < max_age_seconds


def _get_json_cached(url: str, cache_name: str, ttl: int = 3600, force: bool = False) -> dict | list | None:
    p = _cache_path(cache_name)
    if not force and _is_fresh(p, ttl):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    try:
        with httpx.Client(timeout=20, follow_redirects=True, headers=HEADERS) as client:
            r = client.get(url)
            if r.status_code == 200:
                data = r.json()
                p.write_text(json.dumps(data), encoding="utf-8")
                return data
    except Exception:
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                pass
    return None


def _get_text_cached(url: str, cache_name: str, ttl: int = 3600, force: bool = False) -> str | None:
    p = _cache_path(cache_name)
    if not force and _is_fresh(p, ttl):
        try:
            return p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            pass
    try:
        with httpx.Client(timeout=20, follow_redirects=True, headers=HEADERS) as client:
            r = client.get(url)
            if r.status_code == 200 and len(r.text) > 100:
                p.write_text(r.text, encoding="utf-8")
                return r.text
    except Exception:
        if p.exists():
            return p.read_text(encoding="utf-8", errors="replace")
    return None


def _safe_float(val: Any) -> float:
    try:
        if val is None or val == "":
            return np.nan
        return float(val)
    except Exception:
        return np.nan


def american_to_decimal(odds: float | int | str | None) -> float | None:
    if odds is None or odds == "":
        return None
    try:
        o = float(odds)
    except Exception:
        return None
    if o == 0:
        return None
    if o > 0:
        return round(1.0 + o / 100.0, 4)
    return round(1.0 + 100.0 / abs(o), 4)


def decimal_to_american(dec: float | None) -> int | None:
    if dec is None or np.isnan(dec) or dec <= 1.01:
        return None
    if dec >= 2.0:
        return int(round((dec - 1.0) * 100))
    return int(round(-100.0 / (dec - 1.0)))


def load_football_data_matches(force: bool = False) -> pd.DataFrame:
    """Download & parse football-data.co.uk CSVs across Top 5 leagues for current + past 3 seasons."""
    tasks: list[tuple[str, str, str]] = []
    for league_key, cfg in LEAGUES.items():
        if not cfg["fd_code"]:
            continue
        for season in SEASONS:
            tasks.append((league_key, cfg["fd_code"], season))

    frames: list[pd.DataFrame] = []

    def _fetch_one(item: tuple[str, str, str]) -> pd.DataFrame | None:
        league_key, fd_code, season = item
        url = f"https://www.football-data.co.uk/mmz4281/{season}/{fd_code}.csv"
        ttl = 3600 if season == CURRENT_SEASON else -1
        txt = _get_text_cached(url, f"fd_{season}_{fd_code}.csv", ttl=ttl, force=force and season == CURRENT_SEASON)
        if not txt:
            return None
        try:
            raw = pd.read_csv(io.StringIO(txt), on_bad_lines="skip")
        except Exception:
            return None
        if raw.empty or "HomeTeam" not in raw.columns or "FTHG" not in raw.columns:
            return None

        raw = raw.dropna(subset=["HomeTeam", "AwayTeam", "FTHG", "FTAG"]).copy()
        dates = pd.to_datetime(raw["Date"], dayfirst=True, errors="coerce")
        raw["date"] = dates
        raw = raw.dropna(subset=["date"])

        def pick_col(candidates: list[str]) -> pd.Series:
            for c in candidates:
                if c in raw.columns:
                    s = pd.to_numeric(raw[c], errors="coerce")
                    if s.notna().sum() > 0:
                        return s
            return pd.Series(np.nan, index=raw.index)

        return pd.DataFrame({
            "league": league_key,
            "season": season,
            "date": raw["date"],
            "home_team": raw["HomeTeam"].astype(str).map(normalize_team_name),
            "away_team": raw["AwayTeam"].astype(str).map(normalize_team_name),
            "home_goals": pd.to_numeric(raw["FTHG"], errors="coerce"),
            "away_goals": pd.to_numeric(raw["FTAG"], errors="coerce"),
            "ht_home_goals": pick_col(["HTHG"]),
            "ht_away_goals": pick_col(["HTAG"]),
            "home_xg": pick_col(["HxG"]),
            "away_xg": pick_col(["AxG"]),
            "home_shots": pick_col(["HS"]),
            "away_shots": pick_col(["AS"]),
            "home_sot": pick_col(["HST"]),
            "away_sot": pick_col(["AST"]),
            "home_corners": pick_col(["HC"]),
            "away_corners": pick_col(["AC"]),
            "home_fouls": pick_col(["HF"]),
            "away_fouls": pick_col(["AF"]),
            "home_yellow": pick_col(["HY"]),
            "away_yellow": pick_col(["AY"]),
            "home_red": pick_col(["HR"]),
            "away_red": pick_col(["AR"]),
            "odds_home": pick_col(["AvgCH", "AvgH", "PSCH", "PSH", "B365CH", "B365H"]),
            "odds_draw": pick_col(["AvgCD", "AvgD", "PSCD", "PSD", "B365CD", "B365D"]),
            "odds_away": pick_col(["AvgCA", "AvgA", "PSCA", "PSA", "B365CA", "B365A"]),
            "odds_over25": pick_col(["AvgC>2.5", "Avg>2.5", "PC>2.5", "P>2.5", "B365C>2.5", "B365>2.5"]),
            "odds_under25": pick_col(["AvgC<2.5", "Avg<2.5", "PC<2.5", "P<2.5", "B365C<2.5", "B365<2.5"]),
            "ah_line": pick_col(["AHCh", "AHh"]),
            "odds_ah_home": pick_col(["AvgCAHH", "AvgAHH", "B365CAHH", "B365AHH"]),
            "odds_ah_away": pick_col(["AvgCAHA", "AvgAHA", "B365CAHA", "B365AHA"]),
            "source": "football-data",
        })

    with ThreadPoolExecutor(max_workers=6) as ex:
        for res in ex.map(_fetch_one, tasks):
            if res is not None and not res.empty:
                frames.append(res)

    if not frames:
        return pd.DataFrame()

    df = pd.concat(frames, ignore_index=True)
    df["home_goals"] = df["home_goals"].astype(int)
    df["away_goals"] = df["away_goals"].astype(int)
    df["total_goals"] = df["home_goals"] + df["away_goals"]
    df["btts"] = ((df["home_goals"] > 0) & (df["away_goals"] > 0)).astype(int)
    df["over25"] = (df["total_goals"] > 2.5).astype(int)
    df["result"] = np.where(df["home_goals"] > df["away_goals"], "H", np.where(df["home_goals"] < df["away_goals"], "A", "D"))

    proxy_hxg = (
        0.042 * df["home_shots"].fillna(12.0)
        + 0.215 * df["home_sot"].fillna(4.2)
        + 0.025 * df["home_corners"].fillna(5.0)
        + 0.08
    ).clip(0.15, 4.8)
    proxy_axg = (
        0.042 * df["away_shots"].fillna(10.5)
        + 0.215 * df["away_sot"].fillna(3.6)
        + 0.025 * df["away_corners"].fillna(4.5)
        + 0.05
    ).clip(0.15, 4.8)

    df["home_xg_eff"] = df["home_xg"].fillna(proxy_hxg)
    df["away_xg_eff"] = df["away_xg"].fillna(proxy_axg)
    return df.sort_values(["date", "league", "home_team"]).reset_index(drop=True)


def load_espn_ucl_completed_matches(force: bool = False) -> pd.DataFrame:
    """Pull completed current-season Champions League & Europa League matches from ESPN."""
    now = datetime.now(timezone.utc)
    start = datetime(2026, 9, 8, tzinfo=timezone.utc)
    end = min(now, datetime(2027, 6, 5, tzinfo=timezone.utc))
    jobs: list[tuple[str, str, str]] = []
    cur = start
    while cur <= end:
        dstr = cur.strftime("%Y%m%d")
        if cur.weekday() in (1, 2):  # Tue/Wed UCL
            jobs.append(("UCL", "uefa.champions", dstr))
        if cur.weekday() in (2, 3):  # Wed/Thu UEL
            jobs.append(("UEL", "uefa.europa", dstr))
        cur += timedelta(days=1)

    rows: list[dict] = []

    def _fetch_day(item: tuple[str, str, str]) -> list[dict]:
        lg_key, espn_code, dstr = item
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{espn_code}/scoreboard?dates={dstr}"
        day_dt = datetime.strptime(dstr, "%Y%m%d").replace(tzinfo=timezone.utc)
        ttl = 1800 if (now - day_dt).days <= 2 else -1
        data = _get_json_cached(url, f"espn_{lg_key.lower()}_sb_{dstr}.json", ttl=ttl, force=force and ttl > 0)
        if not data:
            return []
        day_rows = []
        for ev in data.get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            if not comp.get("status", {}).get("type", {}).get("completed"):
                continue
            competitors = comp.get("competitors", [])
            home = next((c for c in competitors if c.get("homeAway") == "home"), None)
            away = next((c for c in competitors if c.get("homeAway") == "away"), None)
            if not home or not away:
                continue
            hg = _safe_float(home.get("score"))
            ag = _safe_float(away.get("score"))
            if np.isnan(hg) or np.isnan(ag):
                continue
            day_rows.append({
                "league": lg_key,
                "season": CURRENT_SEASON,
                "date": pd.to_datetime(ev.get("date")).tz_localize(None),
                "home_team": normalize_team_name(home.get("team", {}).get("displayName", "")),
                "away_team": normalize_team_name(away.get("team", {}).get("displayName", "")),
                "home_goals": int(hg),
                "away_goals": int(ag),
                "ht_home_goals": np.nan,
                "ht_away_goals": np.nan,
                "home_xg": np.nan,
                "away_xg": np.nan,
                "home_shots": np.nan,
                "away_shots": np.nan,
                "home_sot": np.nan,
                "away_sot": np.nan,
                "home_corners": np.nan,
                "away_corners": np.nan,
                "home_fouls": np.nan,
                "away_fouls": np.nan,
                "home_yellow": np.nan,
                "away_yellow": np.nan,
                "home_red": np.nan,
                "away_red": np.nan,
                "odds_home": np.nan,
                "odds_draw": np.nan,
                "odds_away": np.nan,
                "odds_over25": np.nan,
                "odds_under25": np.nan,
                "ah_line": np.nan,
                "odds_ah_home": np.nan,
                "odds_ah_away": np.nan,
                "source": f"espn-{lg_key.lower()}",
            })
        return day_rows

    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(_fetch_day, jobs):
            rows.extend(res)

    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows).drop_duplicates(subset=["date", "home_team", "away_team"])
    df["total_goals"] = df["home_goals"] + df["away_goals"]
    df["btts"] = ((df["home_goals"] > 0) & (df["away_goals"] > 0)).astype(int)
    df["over25"] = (df["total_goals"] > 2.5).astype(int)
    df["result"] = np.where(df["home_goals"] > df["away_goals"], "H", np.where(df["home_goals"] < df["away_goals"], "A", "D"))
    df["home_xg_eff"] = (0.7 * df["home_goals"] + 0.45).clip(0.3, 4.2)
    df["away_xg_eff"] = (0.7 * df["away_goals"] + 0.35).clip(0.3, 4.2)
    return df.sort_values("date").reset_index(drop=True)


def load_espn_standings(force: bool = False) -> dict[str, list[dict]]:
    """Fetch live league tables for all 6 competitions from ESPN."""
    standings_by_league: dict[str, list[dict]] = {}

    def _fetch_one(league_key: str) -> tuple[str, list[dict]]:
        espn_code = LEAGUES[league_key]["espn_code"]
        url = f"https://site.api.espn.com/apis/v2/sports/soccer/{espn_code}/standings"
        data = _get_json_cached(url, f"espn_standings_{league_key}.json", ttl=1800, force=force)
        if not data:
            return league_key, []
        children = data.get("children", [])
        if not children:
            return league_key, []
        entries = children[0].get("standings", {}).get("entries", [])
        table = []
        for idx, entry in enumerate(entries, start=1):
            team_obj = entry.get("team", {})
            raw_name = team_obj.get("displayName", "")
            stats_map = {s.get("name"): s for s in entry.get("stats", [])}

            def sval(k: str, default: float = 0.0) -> float:
                st = stats_map.get(k)
                if not st:
                    return default
                v = st.get("value")
                if v is not None:
                    return float(v)
                try:
                    return float(str(st.get("displayValue", default)).replace("+", ""))
                except Exception:
                    return default

            note = entry.get("note") or {}
            logos = team_obj.get("logos") or []
            logo_url = logos[0].get("href", "") if logos else ""
            gp = int(sval("gamesPlayed"))
            pts = int(sval("points"))
            table.append({
                "rank": int(sval("rank", idx)) or idx,
                "team": normalize_team_name(raw_name),
                "display_name": raw_name,
                "espn_id": str(team_obj.get("id", "")),
                "abbr": team_obj.get("abbreviation", raw_name[:3].upper()),
                "logo": logo_url,
                "played": gp,
                "wins": int(sval("wins")),
                "draws": int(sval("ties")),
                "losses": int(sval("losses")),
                "gf": int(sval("pointsFor")),
                "ga": int(sval("pointsAgainst")),
                "gd": int(sval("pointDifferential")),
                "points": pts,
                "ppg": round(pts / gp, 2) if gp > 0 else 0.0,
                "record": f"{int(sval('wins'))}-{int(sval('ties'))}-{int(sval('losses'))}",
                "zone": note.get("description", ""),
                "zone_color": note.get("color", ""),
            })
        table.sort(key=lambda x: x["rank"])
        return league_key, table

    with ThreadPoolExecutor(max_workers=6) as ex:
        for lg, tbl in ex.map(_fetch_one, LEAGUES.keys()):
            standings_by_league[lg] = tbl
    return standings_by_league


def _parse_espn_odds(pickcenter: list[dict], comp_odds: list[dict]) -> dict:
    candidates = [x for x in (pickcenter or []) if isinstance(x, dict)] + [
        x for x in (comp_odds or []) if isinstance(x, dict)
    ]
    if not candidates:
        return {}

    p = candidates[0]
    provider = (p.get("provider") or {}).get("name", "DraftKings")
    over_under = _safe_float(p.get("overUnder"))
    over_am = _safe_float(p.get("overOdds"))
    under_am = _safe_float(p.get("underOdds"))
    spread = _safe_float(p.get("spread"))

    home_ml = _safe_float((p.get("homeTeamOdds") or {}).get("moneyLine"))
    away_ml = _safe_float((p.get("awayTeamOdds") or {}).get("moneyLine"))
    draw_ml = _safe_float((p.get("drawOdds") or {}).get("moneyLine"))

    ml_block = p.get("moneyline") or {}
    if np.isnan(home_ml):
        home_ml = _safe_float(((ml_block.get("home") or {}).get("close") or {}).get("odds"))
    if np.isnan(away_ml):
        away_ml = _safe_float(((ml_block.get("away") or {}).get("close") or {}).get("odds"))
    if np.isnan(draw_ml):
        draw_ml = _safe_float(((ml_block.get("draw") or {}).get("close") or {}).get("odds"))

    total_block = p.get("total") or {}
    if np.isnan(over_am):
        over_am = _safe_float(((total_block.get("over") or {}).get("close") or {}).get("odds"))
    if np.isnan(under_am):
        under_am = _safe_float(((total_block.get("under") or {}).get("close") or {}).get("odds"))

    dec_h = american_to_decimal(None if np.isnan(home_ml) else home_ml)
    dec_d = american_to_decimal(None if np.isnan(draw_ml) else draw_ml)
    dec_a = american_to_decimal(None if np.isnan(away_ml) else away_ml)
    dec_o = american_to_decimal(None if np.isnan(over_am) else over_am)
    dec_u = american_to_decimal(None if np.isnan(under_am) else under_am)

    imp_h = imp_d = imp_a = None
    if dec_h and dec_a:
        if not dec_d:
            raw_sum = (1.0 / dec_h) + (1.0 / dec_a)
            est_draw = max(0.16, min(0.33, 1.06 - raw_sum))
            dec_d = round(1.0 / est_draw, 2)
            draw_ml = decimal_to_american(dec_d)
        raw_h, raw_d, raw_a = 1.0 / dec_h, 1.0 / dec_d, 1.0 / dec_a
        tot = raw_h + raw_d + raw_a
        imp_h, imp_d, imp_a = round(raw_h / tot, 4), round(raw_d / tot, 4), round(raw_a / tot, 4)

    imp_o = imp_u = None
    if dec_o and dec_u:
        ro, ru = 1.0 / dec_o, 1.0 / dec_u
        t = ro + ru
        imp_o, imp_u = round(ro / t, 4), round(ru / t, 4)

    return {
        "provider": provider,
        "details": p.get("details", ""),
        "home_ml": None if np.isnan(home_ml) else int(home_ml),
        "draw_ml": None if (draw_ml is None or np.isnan(draw_ml)) else int(draw_ml),
        "away_ml": None if np.isnan(away_ml) else int(away_ml),
        "home_dec": dec_h,
        "draw_dec": dec_d,
        "away_dec": dec_a,
        "implied_home": imp_h,
        "implied_draw": imp_d,
        "implied_away": imp_a,
        "ou_line": None if np.isnan(over_under) else float(over_under),
        "over_ml": None if np.isnan(over_am) else int(over_am),
        "under_ml": None if np.isnan(under_am) else int(under_am),
        "over_dec": dec_o,
        "under_dec": dec_u,
        "implied_over": imp_o,
        "implied_under": imp_u,
        "spread": None if np.isnan(spread) else float(spread),
    }


def _extract_roster_lineup(roster_obj: dict) -> dict:
    formation = roster_obj.get("formation")
    players = roster_obj.get("roster") or []
    starters = []
    subs = []
    for p in players:
        ath = p.get("athlete") or {}
        pos = p.get("position") or {}
        item = {
            "name": ath.get("displayName") or ath.get("shortName") or "Unknown",
            "jersey": p.get("jersey", ""),
            "position": pos.get("abbreviation", ""),
            "place": int(p.get("formationPlace") or 0) if str(p.get("formationPlace", "")).isdigit() else 0,
            "starter": bool(p.get("starter")),
        }
        if item["starter"]:
            starters.append(item)
        else:
            subs.append(item)
    starters.sort(key=lambda x: (x["place"] if x["place"] > 0 else 99, x["position"]))
    return {
        "formation": formation,
        "starters": starters,
        "subs_count": len(subs),
        "confirmed": len(starters) >= 11,
    }


def _fetch_team_last_lineup(espn_league: str, event_id: str, team_espn_id: str, team_name: str) -> dict | None:
    if not event_id:
        return None
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{espn_league}/summary?event={event_id}"
    data = _get_json_cached(url, f"espn_summary_{event_id}.json", ttl=-1, force=False)
    if not data:
        return None
    for r in data.get("rosters", []):
        rt = r.get("team") or {}
        if str(rt.get("id", "")) == str(team_espn_id) or normalize_team_name(rt.get("displayName", "")) == team_name:
            parsed = _extract_roster_lineup(r)
            if parsed["starters"]:
                parsed["confirmed"] = False
                parsed["source_label"] = "Projected XI (Last Match)"
                return parsed
    return None


def _parse_last_five(l5_list: list[dict], team_espn_id: str, team_name: str) -> tuple[list[str], str | None]:
    for entry in l5_list or []:
        t = entry.get("team") or {}
        if str(t.get("id", "")) == str(team_espn_id) or normalize_team_name(t.get("displayName", "")) == team_name:
            evs = entry.get("events") or []
            evs_sorted = sorted(evs, key=lambda e: e.get("gameDate", ""), reverse=True)
            res = []
            for e in evs_sorted[:5]:
                gr = str(e.get("gameResult", "")).upper()
                if gr in ("W", "D", "L"):
                    res.append(gr)
            last_ev_id = str(evs_sorted[0].get("id")) if evs_sorted else None
            return res, last_ev_id
    return [], None


def load_upcoming_fixtures(days_ahead: int = 8, force: bool = False) -> tuple[list[dict], dict[str, list[dict]]]:
    """Fetch upcoming fixtures across all 6 competitions from ESPN with Vegas odds, formations & lineups."""
    now = datetime.now(timezone.utc)
    scan_dates = [(now + timedelta(days=d)).strftime("%Y%m%d") for d in range(0, days_ahead + 1)]
    congestion_dates = [(now + timedelta(days=d)).strftime("%Y%m%d") for d in range(0, 15)]

    raw_fixtures: list[dict] = []
    team_schedule_map: dict[str, list[dict]] = {}

    def _scan_league_date(args: tuple[str, str, str]) -> list[dict]:
        lg_key, espn_code, dstr = args
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{espn_code}/scoreboard?dates={dstr}"
        data = _get_json_cached(url, f"espn_sb_{lg_key}_{dstr}.json", ttl=1800, force=force)
        if not data:
            return []
        found = []
        for ev in data.get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            st_type = comp.get("status", {}).get("type", {})
            if st_type.get("completed"):
                continue
            competitors = comp.get("competitors", [])
            home = next((c for c in competitors if c.get("homeAway") == "home"), None)
            away = next((c for c in competitors if c.get("homeAway") == "away"), None)
            if not home or not away:
                continue
            h_team = home.get("team", {})
            a_team = away.get("team", {})
            found.append({
                "event_id": str(ev.get("id")),
                "league": lg_key,
                "league_name": LEAGUES[lg_key]["name"],
                "espn_code": espn_code,
                "kickoff": ev.get("date", ""),
                "status": st_type.get("shortDetail", st_type.get("description", "Scheduled")),
                "venue": (comp.get("venue") or {}).get("fullName", ""),
                "venue_city": ((comp.get("venue") or {}).get("address") or {}).get("city", ""),
                "home_team": normalize_team_name(h_team.get("displayName", "")),
                "away_team": normalize_team_name(a_team.get("displayName", "")),
                "home_display": h_team.get("displayName", ""),
                "away_display": a_team.get("displayName", ""),
                "home_id": str(h_team.get("id", "")),
                "away_id": str(a_team.get("id", "")),
                "home_abbr": h_team.get("abbreviation", ""),
                "away_abbr": a_team.get("abbreviation", ""),
                "home_logo": h_team.get("logo", ""),
                "away_logo": a_team.get("logo", ""),
                "comp_odds": comp.get("odds") or [],
                "is_primary_window": dstr in scan_dates,
            })
        return found

    jobs = []
    for lg_key, cfg in LEAGUES.items():
        dates = congestion_dates if lg_key in ("UCL", "UEL") else scan_dates
        for dstr in dates:
            jobs.append((lg_key, cfg["espn_code"], dstr))

    seen_ids: set[str] = set()
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(_scan_league_date, jobs):
            for fx in res:
                if fx["event_id"] not in seen_ids:
                    seen_ids.add(fx["event_id"])
                    raw_fixtures.append(fx)

    # Ensure Champions League & Europa League always show their next scheduled matchday
    for uefa_key, uefa_slug, weekdays in [("UCL", "uefa.champions", (1, 2)), ("UEL", "uefa.europa", (2, 3))]:
        if not any(f["league"] == uefa_key for f in raw_fixtures):
            extra_uefa = []
            for d in range(15, 55):
                dt = now + timedelta(days=d)
                if dt.weekday() in weekdays:
                    extra_uefa.append((uefa_key, uefa_slug, dt.strftime("%Y%m%d")))
            with ThreadPoolExecutor(max_workers=8) as ex:
                for res in ex.map(_scan_league_date, extra_uefa):
                    for fx in res:
                        if fx["event_id"] not in seen_ids:
                            seen_ids.add(fx["event_id"])
                            fx["is_primary_window"] = True
                            raw_fixtures.append(fx)
                    if sum(1 for f in raw_fixtures if f["league"] == uefa_key) >= 18:
                        break

    for fx in raw_fixtures:
        for side in ("home_team", "away_team"):
            tm = fx[side]
            team_schedule_map.setdefault(tm, []).append({
                "event_id": fx["event_id"],
                "league": fx["league"],
                "kickoff": fx["kickoff"],
                "opponent": fx["away_team"] if side == "home_team" else fx["home_team"],
            })

    primary = [f for f in raw_fixtures if f["is_primary_window"]]
    primary.sort(key=lambda x: x["kickoff"])

    def _enrich(fx: dict) -> dict:
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{fx['espn_code']}/summary?event={fx['event_id']}"
        summary = _get_json_cached(url, f"espn_upcoming_sum_{fx['event_id']}.json", ttl=1800, force=force) or {}

        fx["vegas"] = _parse_espn_odds(summary.get("pickcenter") or [], fx.get("comp_odds") or [])

        rosters = summary.get("rosters") or []
        home_lineup = {"formation": None, "starters": [], "subs_count": 0, "confirmed": False, "source_label": "TBD"}
        away_lineup = {"formation": None, "starters": [], "subs_count": 0, "confirmed": False, "source_label": "TBD"}

        for r in rosters:
            rt = r.get("team") or {}
            tid = str(rt.get("id", ""))
            tname = normalize_team_name(rt.get("displayName", ""))
            parsed = _extract_roster_lineup(r)
            if parsed["starters"]:
                parsed["source_label"] = "Confirmed XI" if parsed["confirmed"] else "Partial XI"
                if tid == fx["home_id"] or tname == fx["home_team"]:
                    home_lineup = parsed
                elif tid == fx["away_id"] or tname == fx["away_team"]:
                    away_lineup = parsed

        l5_raw = summary.get("lastFiveGames") or []
        h_l5, h_last_ev = _parse_last_five(l5_raw, fx["home_id"], fx["home_team"])
        a_l5, a_last_ev = _parse_last_five(l5_raw, fx["away_id"], fx["away_team"])
        fx["espn_home_last5"] = h_l5
        fx["espn_away_last5"] = a_l5

        if not home_lineup["starters"] and h_last_ev:
            proj = _fetch_team_last_lineup(fx["espn_code"], h_last_ev, fx["home_id"], fx["home_team"])
            if proj:
                home_lineup = proj
        if not away_lineup["starters"] and a_last_ev:
            proj = _fetch_team_last_lineup(fx["espn_code"], a_last_ev, fx["away_id"], fx["away_team"])
            if proj:
                away_lineup = proj

        fx["home_lineup"] = home_lineup
        fx["away_lineup"] = away_lineup

        # Extract ESPN injuries / absences if present
        home_inj: list[dict] = []
        away_inj: list[dict] = []
        for team_blk in summary.get("injuries") or []:
            t_obj = team_blk.get("team") or {}
            tid = str(t_obj.get("id", ""))
            tname = normalize_team_name(t_obj.get("displayName", ""))
            target = (
                home_inj
                if (tid == fx["home_id"] or tname == fx["home_team"])
                else (away_inj if (tid == fx["away_id"] or tname == fx["away_team"]) else None)
            )
            if target is None:
                continue
            for inj in team_blk.get("injuries") or []:
                ath = inj.get("athlete") or {}
                pos = (ath.get("position") or {}).get("abbreviation") or (ath.get("position") or {}).get("name") or ""
                target.append({
                    "name": ath.get("displayName") or ath.get("fullName") or "Unknown",
                    "position": str(pos),
                    "status": str(inj.get("status") or "Out"),
                    "comment": str(inj.get("shortComment") or ""),
                })
        fx["injuries"] = {"home": home_inj, "away": away_inj}

        fx.pop("comp_odds", None)
        return fx

    enriched: list[dict] = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(_enrich, fx) for fx in primary]
        for fut in as_completed(futs):
            try:
                enriched.append(fut.result())
            except Exception:
                pass

    enriched.sort(key=lambda x: x["kickoff"])

    # Attach live Open-Meteo kickoff-hour weather for upcoming outdoor matches
    try:
        from .weather import fetch_weather_for_fixtures

        weather_map = fetch_weather_for_fixtures(enriched)
        for fx in enriched:
            fx["weather"] = weather_map.get(str(fx["event_id"]))
    except Exception as exc:
        print(f"  [warn] Soccer weather fetch skipped: {exc}")

    odds_key = get_optional_odds_api_key()
    if odds_key:
        _merge_the_odds_api(enriched, odds_key, force=force)

    return enriched, team_schedule_map


def load_recent_results(days_back: int = 4, force: bool = False) -> list[dict]:
    """Fetch completed matches from the past `days_back` days (including today) across all 6 competitions."""
    now = datetime.now(timezone.utc)
    past_dates = [(now - timedelta(days=d)).strftime("%Y%m%d") for d in range(0, days_back + 1)]

    raw_done: list[dict] = []

    def _scan_done(args: tuple[str, str, str]) -> list[dict]:
        lg_key, espn_code, dstr = args
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{espn_code}/scoreboard?dates={dstr}"
        day_dt = datetime.strptime(dstr, "%Y%m%d").replace(tzinfo=timezone.utc)
        ttl = 1800 if (now - day_dt).days <= 1 else -1
        data = _get_json_cached(url, f"espn_sb_{lg_key}_{dstr}.json", ttl=ttl, force=force and ttl > 0)
        if not data:
            return []
        found = []
        for ev in data.get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            st_type = comp.get("status", {}).get("type", {})
            if not st_type.get("completed"):
                continue
            competitors = comp.get("competitors", [])
            home = next((c for c in competitors if c.get("homeAway") == "home"), None)
            away = next((c for c in competitors if c.get("homeAway") == "away"), None)
            if not home or not away:
                continue
            hs = _safe_float(home.get("score"))
            as_ = _safe_float(away.get("score"))
            if np.isnan(hs) or np.isnan(as_):
                continue
            h_team = home.get("team", {})
            a_team = away.get("team", {})
            found.append({
                "event_id": str(ev.get("id")),
                "league": lg_key,
                "league_name": LEAGUES[lg_key]["name"],
                "espn_code": espn_code,
                "kickoff": ev.get("date", ""),
                "status": st_type.get("shortDetail", "FT"),
                "completed": True,
                "home_score": int(hs),
                "away_score": int(as_),
                "venue": (comp.get("venue") or {}).get("fullName", ""),
                "home_team": normalize_team_name(h_team.get("displayName", "")),
                "away_team": normalize_team_name(a_team.get("displayName", "")),
                "home_display": h_team.get("displayName", ""),
                "away_display": a_team.get("displayName", ""),
                "home_id": str(h_team.get("id", "")),
                "away_id": str(a_team.get("id", "")),
                "home_abbr": h_team.get("abbreviation", ""),
                "away_abbr": a_team.get("abbreviation", ""),
                "home_logo": h_team.get("logo", ""),
                "away_logo": a_team.get("logo", ""),
                "comp_odds": comp.get("odds") or [],
            })
        return found

    jobs = [(lg_key, cfg["espn_code"], dstr) for lg_key, cfg in LEAGUES.items() for dstr in past_dates]
    seen_ids: set[str] = set()
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(_scan_done, jobs):
            for fx in res:
                if fx["event_id"] not in seen_ids:
                    seen_ids.add(fx["event_id"])
                    raw_done.append(fx)

    def _enrich_done(fx: dict) -> dict:
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{fx['espn_code']}/summary?event={fx['event_id']}"
        summary = _get_json_cached(url, f"espn_summary_{fx['event_id']}.json", ttl=-1, force=False) or {}
        fx["vegas"] = _parse_espn_odds(summary.get("pickcenter") or [], fx.get("comp_odds") or [])

        rosters = summary.get("rosters") or []
        home_lineup = {"formation": None, "starters": [], "subs_count": 0, "confirmed": False, "source_label": "Final XI"}
        away_lineup = {"formation": None, "starters": [], "subs_count": 0, "confirmed": False, "source_label": "Final XI"}
        for r in rosters:
            rt = r.get("team") or {}
            tid = str(rt.get("id", ""))
            tname = normalize_team_name(rt.get("displayName", ""))
            parsed = _extract_roster_lineup(r)
            if parsed["starters"]:
                parsed["source_label"] = "Final XI"
                if tid == fx["home_id"] or tname == fx["home_team"]:
                    home_lineup = parsed
                elif tid == fx["away_id"] or tname == fx["away_team"]:
                    away_lineup = parsed

        l5_raw = summary.get("lastFiveGames") or []
        h_l5, _ = _parse_last_five(l5_raw, fx["home_id"], fx["home_team"])
        a_l5, _ = _parse_last_five(l5_raw, fx["away_id"], fx["away_team"])
        fx["espn_home_last5"] = h_l5
        fx["espn_away_last5"] = a_l5
        fx["home_lineup"] = home_lineup
        fx["away_lineup"] = away_lineup
        fx.pop("comp_odds", None)
        return fx

    enriched: list[dict] = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(_enrich_done, fx) for fx in raw_done]
        for fut in as_completed(futs):
            try:
                enriched.append(fut.result())
            except Exception:
                pass

    enriched.sort(key=lambda x: x["kickoff"], reverse=True)
    return enriched


def _merge_the_odds_api(fixtures: list[dict], api_key: str, force: bool = False) -> None:
    by_league: dict[str, list[dict]] = {}
    for fx in fixtures:
        by_league.setdefault(fx["league"], []).append(fx)
    for lg_key, lg_fixtures in by_league.items():
        sport = LEAGUES[lg_key]["odds_sport"]
        url = (
            f"https://api.the-odds-api.com/v4/sports/{sport}/odds/"
            f"?apiKey={api_key}&regions=us,uk,eu&markets=h2h,totals,btts&oddsFormat=decimal"
        )
        data = _get_json_cached(url, f"oddsapi_{lg_key}.json", ttl=3600, force=force)
        if not isinstance(data, list):
            continue
        for item in data:
            ht = normalize_team_name(item.get("home_team", ""))
            at = normalize_team_name(item.get("away_team", ""))
            match_fx = next((f for f in lg_fixtures if f["home_team"] == ht and f["away_team"] == at), None)
            if not match_fx:
                continue
            bks = item.get("bookmakers") or []
            if not bks:
                continue
            h_list, d_list, a_list, o25_list, u25_list, btts_y, btts_n = [], [], [], [], [], [], []
            for bk in bks:
                for mkt in bk.get("markets", []):
                    k = mkt.get("key")
                    outcomes = mkt.get("outcomes", [])
                    if k == "h2h":
                        for o in outcomes:
                            nm = normalize_team_name(o.get("name", ""))
                            if nm == ht:
                                h_list.append(o["price"])
                            elif nm == at:
                                a_list.append(o["price"])
                            elif o.get("name", "").lower() == "draw":
                                d_list.append(o["price"])
                    elif k == "totals":
                        for o in outcomes:
                            if abs(float(o.get("point", 0)) - 2.5) < 0.01:
                                if o.get("name") == "Over":
                                    o25_list.append(o["price"])
                                elif o.get("name") == "Under":
                                    u25_list.append(o["price"])
                    elif k == "btts":
                        for o in outcomes:
                            if o.get("name") == "Yes":
                                btts_y.append(o["price"])
                            elif o.get("name") == "No":
                                btts_n.append(o["price"])
            v = match_fx.setdefault("vegas", {})
            if h_list and d_list and a_list:
                dh, dd, da = float(np.mean(h_list)), float(np.mean(d_list)), float(np.mean(a_list))
                tot = 1 / dh + 1 / dd + 1 / da
                v.update({
                    "provider": f"Consensus ({len(bks)} books)",
                    "home_dec": round(dh, 3),
                    "draw_dec": round(dd, 3),
                    "away_dec": round(da, 3),
                    "home_ml": decimal_to_american(dh),
                    "draw_ml": decimal_to_american(dd),
                    "away_ml": decimal_to_american(da),
                    "implied_home": round((1 / dh) / tot, 4),
                    "implied_draw": round((1 / dd) / tot, 4),
                    "implied_away": round((1 / da) / tot, 4),
                })
            if o25_list and u25_list:
                do, du = float(np.mean(o25_list)), float(np.mean(u25_list))
                tot = 1 / do + 1 / du
                v.update({
                    "ou_line": 2.5,
                    "over_dec": round(do, 3),
                    "under_dec": round(du, 3),
                    "over_ml": decimal_to_american(do),
                    "under_ml": decimal_to_american(du),
                    "implied_over": round((1 / do) / tot, 4),
                    "implied_under": round((1 / du) / tot, 4),
                })
            if btts_y and btts_n:
                dy, dn = float(np.mean(btts_y)), float(np.mean(btts_n))
                tot = 1 / dy + 1 / dn
                v.update({
                    "btts_yes_dec": round(dy, 3),
                    "btts_no_dec": round(dn, 3),
                    "btts_yes_ml": decimal_to_american(dy),
                    "btts_no_ml": decimal_to_american(dn),
                    "implied_btts_yes": round((1 / dy) / tot, 4),
                })
