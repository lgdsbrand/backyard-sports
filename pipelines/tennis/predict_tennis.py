"""Production tennis pipeline: trains full-history models, fetches ATP/WTA/Challenger matches + odds,
reconciles all 5 target predictions, and outputs NaN-free JSON for web/public/data/tennis/.

Usage:
  python predict_tennis.py
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
import unicodedata
import warnings
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests
from scipy.stats import norm
from sklearn.isotonic import IsotonicRegression

warnings.filterwarnings("ignore")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from research_tennis import ALL_FEATS, SUM_FEATS, fit_clf, fit_reg, sym_predict  # noqa: E402
from tennis_engine import (  # noqa: E402
    FeatureBuilder,
    GMAX,
    ROUND_ORD,
    TIER,
    add_context_cols,
    build_features,
    load_grid,
    load_matches,
)

ART = HERE / "artifacts"
OUT_DIR = ROOT / "web" / "public" / "data" / "tennis"
ET_TZ = ZoneInfo("America/New_York")
HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; BackyardSports/1.0)"}

ROUND_NAMES_FROM_ORD = {
    -3: "Q1",
    -2: "Q2",
    -1: "Q3",
    0: "R128",
    1: "R64",
    2: "R32",
    3: "R16 / RR",
    4: "QF",
    5: "SF",
    6: "Final",
    7: "Champion",
}

TOURNEY_ALIASES = {
    "australian open": "australian open",
    "roland garros": "roland garros",
    "french open": "roland garros",
    "wimbledon": "wimbledon",
    "the championships wimbledon": "wimbledon",
    "us open": "us open",
    "indian wells": "indian wells",
    "indian wells masters": "indian wells",
    "bnp paribas open": "indian wells",
    "miami open": "miami",
    "miami masters": "miami",
    "sony open tennis": "miami",
    "monte carlo masters": "monte carlo",
    "rolex monte carlo masters": "monte carlo",
    "monte carlo": "monte carlo",
    "madrid open": "madrid",
    "mutua madrid open": "madrid",
    "madrid masters": "madrid",
    "madrid": "madrid",
    "internazionali bnl d italia": "rome",
    "rome masters": "rome",
    "italian open": "rome",
    "rome": "rome",
    "canadian open": "canada masters",
    "national bank open": "canada masters",
    "rogers cup": "canada masters",
    "omnium banque nationale": "canada masters",
    "toronto": "canada masters",
    "montreal": "canada masters",
    "canada masters": "canada masters",
    "cincinnati masters": "cincinnati",
    "cincinnati": "cincinnati",
    "western southern open": "cincinnati",
    "western and southern open": "cincinnati",
    "shanghai masters": "shanghai",
    "rolex shanghai masters": "shanghai",
    "shanghai": "shanghai",
    "paris masters": "paris masters",
    "rolex paris masters": "paris masters",
    "paris": "paris masters",
    "atp finals": "atp finals",
    "nitto atp finals": "atp finals",
    "finals turin": "atp finals",
    "tour finals": "atp finals",
    "wta finals": "wta finals",
    "next gen atp finals": "next gen finals",
    "next gen finals": "next gen finals",
    "intesa sanpaolo next gen atp finals": "next gen finals",
    "open bls de limoges": "limoges",
    "limoges": "limoges",
}


# ---------------------------------------------------------------------------------------------
# Cleaning & math helpers
# ---------------------------------------------------------------------------------------------

def clean_val(v, default=None):
    if v is None:
        return default
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        fv = float(v)
        if not math.isfinite(fv):
            return default
        return fv
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        s = v.strip()
        return s if s else default
    return v


def clean_round(v, decimals=1, default=None):
    fv = clean_val(v, None)
    if fv is None:
        return default
    return round(float(fv), decimals)


def sanitize_json(obj):
    if isinstance(obj, dict):
        return {k: sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize_json(v) for v in obj]
    if isinstance(obj, (np.ndarray,)):
        return [sanitize_json(v) for v in obj.tolist()]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        fv = float(obj)
        return fv if math.isfinite(fv) else None
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    return obj


def norm_text(s: str) -> str:
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def norm_tourney(name: str) -> str:
    s = norm_text(name)
    if not s:
        return ""
    # strip 4-digit year and filler sponsorship terms
    s_no_yr = re.sub(r"\b(19|20)\d{2}\b", " ", s).strip()
    s_no_yr = re.sub(r"\s+", " ", s_no_yr)
    if s_no_yr in TOURNEY_ALIASES:
        return TOURNEY_ALIASES[s_no_yr]
    for alias, canon in TOURNEY_ALIASES.items():
        if len(alias) >= 6 and alias in s_no_yr:
            return canon
    cleaned = re.sub(
        r"\b(atp|wta|challenger|itf|open|championships?|masters|presented|by|cup|classic|international|tour|bls|de|del|di|du|la|le|bnl|bnp|paribas|rolex|mutua|nitto)\b",
        " ",
        s_no_yr,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or s_no_yr


def prob_to_american(p: float) -> int:
    p = min(max(float(p), 0.015), 0.985)
    if p >= 0.5:
        return -int(round(100.0 * p / (1.0 - p)))
    return int(round(100.0 * (1.0 - p) / p))


def american_to_prob(odds: int | float | None) -> float | None:
    if odds is None:
        return None
    try:
        o = float(odds)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(o) or o == 0:
        return None
    return abs(o) / (abs(o) + 100.0) if o < 0 else 100.0 / (o + 100.0)


def novig_pair(odds_a: int | float | None, odds_b: int | float | None) -> tuple[float | None, float | None]:
    pa = american_to_prob(odds_a)
    pb = american_to_prob(odds_b)
    if pa is None or pb is None or (pa + pb) <= 0:
        return pa, pb
    tot = pa + pb
    return pa / tot, pb / tot


def edge_grade(prob: float, edge_pct: float) -> tuple[int, str, float]:
    conf = int(max(42, min(95, round(prob * 100.0 + edge_pct * 1.8))))
    if edge_pct >= 6.5 and prob >= 0.58:
        return conf, "A+", 2.0
    if edge_pct >= 4.5:
        return conf, "A", 1.5
    if edge_pct >= 2.8:
        return conf, "A-", 1.25
    if edge_pct >= 1.5:
        return conf, "B+", 1.0
    if edge_pct >= 0.3:
        return conf, "B", 0.5
    return conf, "C", 0.5


def format_et_time(utc_str: str | None) -> tuple[str, str, str]:
    """Return (date_et YYYY-MM-DD, time_et '1:00 PM EST', iso_utc)."""
    if not utc_str:
        today_et = datetime.now(ET_TZ).strftime("%Y-%m-%d")
        return today_et, "TBD ET", ""
    try:
        iso = utc_str.replace("Z", "+00:00")
        dt_utc = datetime.fromisoformat(iso)
        if dt_utc.tzinfo is None:
            dt_utc = dt_utc.replace(tzinfo=timezone.utc)
        dt_et = dt_utc.astimezone(ET_TZ)
        tz_abbr = dt_et.tzname() or "ET"
        time_label = dt_et.strftime("%-I:%M %p ") + tz_abbr
        return dt_et.strftime("%Y-%m-%d"), time_label, dt_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        date_part = str(utc_str)[:10]
        return date_part if len(date_part) == 10 else datetime.now(ET_TZ).strftime("%Y-%m-%d"), "TBD ET", str(utc_str)


def format_date_label(date_str: str, today_et: str, yesterday_et: str) -> str:
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d")
        short = d.strftime("%b %-d")
        dow = d.strftime("%a")
        if date_str == today_et:
            return f"TODAY · {short}"
        if date_str == yesterday_et:
            return f"YESTERDAY ({dow}) · {short}"
        return f"{dow}, {short}"
    except Exception:
        return date_str


def normalize_surface(raw: str | None, tourney: str = "", tourney_surface_map: dict | None = None) -> str:
    if isinstance(raw, str) and raw.strip():
        s = raw.strip().lower()
        if "clay" in s:
            return "Clay"
        if "grass" in s:
            return "Grass"
        if "hard" in s or "carpet" in s:
            return "Hard"
    nt = norm_tourney(tourney)
    if tourney_surface_map and nt in tourney_surface_map:
        return tourney_surface_map[nt]
    tl = (tourney or "").lower()
    if any(k in tl for k in ("roland garros", "french open", "monte carlo", "madrid", "rome", "barcelona", "hamburg", "buenos aires", "rio", "bastad", "gstaad", "kitzbuhel", "umag", "bucharest", "houston", "estoril", "munich", "geneva", "lyon", "palermo", "rabat", "strasbourg")):
        return "Clay"
    if any(k in tl for k in ("wimbledon", "queens", "queen's", "halle", "s-hertogenbosch", "stuttgart", "eastbourne", "mallorca", "newport", "bad homburg", "nottingham", "birmingham")):
        return "Grass"
    return "Hard"


def sym_predict_symmetric(model, X: pd.DataFrame, feats: list[str], is_clf: bool = True) -> np.ndarray:
    """Symmetric prediction for symmetric targets (both_win_set, total_games): avg(f(A,B), f(B,A))."""
    p1 = model.predict_proba(X[feats])[:, 1] if is_clf else model.predict(X[feats])
    Xf = X[feats].copy()
    for c in feats:
        if c.startswith("d_") or c in ("h2h_wr", "h2h_resid", "h2h_s_wr"):
            Xf[c] = -Xf[c]
    if "eA" in feats and "eB" in feats:
        Xf["eA"], Xf["eB"] = X["eB"].values, X["eA"].values
    if "elo_p" in feats:
        Xf["elo_p"] = 1.0 - X["elo_p"].values
    p2 = model.predict_proba(Xf)[:, 1] if is_clf else model.predict(Xf)
    return 0.5 * (p1 + p2)


# ---------------------------------------------------------------------------------------------
# Historical player, H2H & tournament indexes
# ---------------------------------------------------------------------------------------------

class HistoricalStore:
    def __init__(self, df: pd.DataFrame, fb: FeatureBuilder):
        self.fb = fb
        self.by_norm: dict[tuple[str, str], list[tuple[str, pd.Timestamp, int]]] = defaultdict(list)
        self.by_first_last: dict[tuple[str, str], list[tuple[str, pd.Timestamp, int]]] = defaultdict(list)
        self.by_init_last: dict[tuple[str, str], list[tuple[str, pd.Timestamp, int]]] = defaultdict(list)
        self.last_seen: dict[tuple[str, str], tuple[pd.Timestamp, str]] = {}
        self.h2h_meetings: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
        self.player_matches: dict[tuple[str, str], list[dict]] = defaultdict(list)
        self.tourney_surface_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self.espn_ranks: dict[tuple[str, str], dict] = {}

        # Scan matches chronologically
        cols = zip(
            df["day"], df["tour"], df["gender"], df["surface"], df["tourney_name"],
            df["tier"], df["round"], df["round_ord"], df["score"],
            df["winner_id"], df["winner_name"], df["winner_rank"],
            df["loser_id"], df["loser_name"], df["loser_rank"],
        )
        for (day, tour, g, surf, tname, tier, rnd, rnd_ord, score,
             wid, wname, wrank, lid, lname, lrank) in cols:
            dstr = day.strftime("%Y-%m-%d")
            yr = int(day.year)
            tstr = str(tname or "")
            nt = norm_tourney(tstr)
            if nt:
                self.tourney_surface_counts[nt][surf] += 1
            score_str = str(score) if isinstance(score, str) else ""
            rnd_str = str(rnd) if isinstance(rnd, str) else ""

            self.last_seen[(g, wid)] = (day, tour)
            self.last_seen[(g, lid)] = (day, tour)

            lo, hi = (wid, lid) if wid < lid else (lid, wid)
            self.h2h_meetings[(g, lo, hi)].append({
                "date": dstr,
                "tournament": tstr,
                "surface": surf,
                "tier": int(tier) if clean_val(tier) is not None else 2,
                "round": rnd_str,
                "score": score_str,
                "winnerId": wid,
                "winnerName": str(wname or wid),
            })

            wr = int(wrank) if clean_val(wrank) is not None and wrank > 0 else None
            lr = int(lrank) if clean_val(lrank) is not None and lrank > 0 else None

            self.player_matches[(g, wid)].append({
                "date": dstr,
                "year": yr,
                "tournament": tstr,
                "normTourney": nt,
                "surface": surf,
                "round": rnd_str,
                "roundOrd": int(rnd_ord),
                "opponentId": lid,
                "opponent": str(lname or lid),
                "opponentRank": lr,
                "result": "W",
                "score": score_str,
            })
            self.player_matches[(g, lid)].append({
                "date": dstr,
                "year": yr,
                "tournament": tstr,
                "normTourney": nt,
                "surface": surf,
                "round": rnd_str,
                "roundOrd": int(rnd_ord),
                "opponentId": wid,
                "opponent": str(wname or wid),
                "opponentRank": wr,
                "result": "L",
                "score": score_str,
            })

        self.tourney_surface_map = {
            nt: max(cnts.items(), key=lambda kv: kv[1])[0]
            for nt, cnts in self.tourney_surface_counts.items()
            if cnts
        }

        # Index player lookup dictionaries
        for (g, pid), st in fb.players.items():
            name = st.info.get("name") or ""
            nm = norm_text(name)
            if not nm:
                continue
            lday = st.info.get("day") or pd.Timestamp("2010-01-01")
            item = (pid, lday, st.n_o)
            self.by_norm[(g, nm)].append(item)
            parts = nm.split()
            if len(parts) >= 2:
                self.by_first_last[(g, f"{parts[0]} {parts[-1]}")].append(item)
                self.by_init_last[(g, f"{parts[0][0]} {parts[-1]}")].append(item)
                if len(parts) >= 3:
                    # Also index dropping last token or middle token variations
                    self.by_first_last[(g, f"{parts[0]} {' '.join(parts[1:])}")].append(item)

        for dmap in (self.by_norm, self.by_first_last, self.by_init_last):
            for k in dmap:
                dmap[k].sort(key=lambda x: (x[1], x[2]), reverse=True)

    def fetch_espn_rankings(self) -> None:
        for tour, g in (("atp", "m"), ("wta", "w")):
            url = f"https://site.api.espn.com/apis/site/v2/sports/tennis/{tour}/rankings"
            try:
                r = requests.get(url, headers=HTTP_HEADERS, timeout=15)
                if r.status_code != 200:
                    continue
                data = r.json()
                ranks = (data.get("rankings") or [{}])[0].get("ranks", [])
                for row in ranks:
                    ath = row.get("athlete") or {}
                    name = ath.get("displayName") or ath.get("fullName") or ""
                    pid = self.resolve_id(g, name)
                    if not pid:
                        continue
                    cur_rank = clean_val(row.get("current"))
                    pts = clean_val(row.get("points"))
                    flag = (ath.get("flag") or {}).get("alt") or ""
                    self.espn_ranks[(g, pid)] = {
                        "rank": int(cur_rank) if cur_rank else None,
                        "pts": float(pts) if pts is not None else None,
                        "country": flag[:3].upper() if flag else None,
                    }
            except Exception:
                continue

    def resolve_id(self, gender: str, name: str) -> str | None:
        nm = norm_text(name)
        if not nm:
            return None
        cands = self.by_norm.get((gender, nm))
        if cands:
            return cands[0][0]
        parts = nm.split()
        if len(parts) >= 2:
            fl = f"{parts[0]} {parts[-1]}"
            cands = self.by_first_last.get((gender, fl))
            if cands:
                return cands[0][0]
            rev = f"{parts[-1]} {parts[0]}"
            cands = self.by_norm.get((gender, rev)) or self.by_first_last.get((gender, rev))
            if cands:
                return cands[0][0]
            il = f"{parts[0][0]} {parts[-1]}"
            cands = self.by_init_last.get((gender, il))
            if cands and len(cands) == 1:
                return cands[0][0]
            if cands and (cands[0][1] - cands[1][1]).days > 365:
                return cands[0][0]
        return None

    def get_h2h(self, gender: str, a_id: str, a_name: str, b_id: str, b_name: str, before_date: str | None = None,
                exclude_round: str | None = None) -> dict:
        lo, hi = (a_id, b_id) if a_id < b_id else (b_id, a_id)
        raw = self.h2h_meetings.get((gender, lo, hi), [])
        meetings = []
        a_wins = b_wins = 0
        by_surf = {s: {"aWins": 0, "bWins": 0} for s in ("Hard", "Clay", "Grass")}
        for m in reversed(raw):
            if before_date and m["date"] > before_date:
                continue
            if before_date and m["date"] == before_date and exclude_round and m["round"] == exclude_round:
                continue
            win_id = m["winnerId"]
            w_side = "A" if win_id == a_id else "B"
            if w_side == "A":
                a_wins += 1
                if m["surface"] in by_surf:
                    by_surf[m["surface"]]["aWins"] += 1
            else:
                b_wins += 1
                if m["surface"] in by_surf:
                    by_surf[m["surface"]]["bWins"] += 1
            meetings.append({
                "date": m["date"],
                "tournament": m["tournament"],
                "surface": m["surface"],
                "round": m["round"],
                "score": m["score"] or "Completed",
                "winnerSide": w_side,
                "winnerName": a_name if w_side == "A" else b_name,
            })
        return {
            "aWins": a_wins,
            "bWins": b_wins,
            "total": a_wins + b_wins,
            "bySurface": by_surf,
            "meetings": meetings[:25],
        }

    def get_tourney_history(self, gender: str, pid: str, tourney_name: str, before_date: str | None = None,
                            exclude_round: str | None = None, max_editions: int = 8) -> dict:
        target_nt = norm_tourney(tourney_name)
        matches = self.player_matches.get((gender, pid), [])
        filtered = []
        for m in matches:
            if before_date and m["date"] > before_date:
                continue
            if before_date and m["date"] == before_date and exclude_round and m["round"] == exclude_round:
                continue
            if m["normTourney"] == target_nt or (
                len(target_nt) >= 5 and (target_nt in m["normTourney"] or m["normTourney"] in target_nt)
            ):
                filtered.append(m)

        if not filtered:
            return {
                "tournament": tourney_name,
                "wins": 0,
                "losses": 0,
                "winPct": 0.0,
                "appearances": 0,
                "titles": 0,
                "bestRound": "Debut",
                "editions": [],
            }

        wins = sum(1 for m in filtered if m["result"] == "W")
        losses = sum(1 for m in filtered if m["result"] == "L")
        titles = sum(1 for m in filtered if m["round"] == "F" and m["result"] == "W")
        best_ord = max(m["roundOrd"] + (1 if m["round"] == "F" and m["result"] == "W" else 0) for m in filtered)
        best_round = "Champion" if best_ord >= 7 else ("Runner-Up" if best_ord == 6 else ROUND_NAMES_FROM_ORD.get(best_ord, "Main Draw"))

        by_yr: dict[int, list[dict]] = defaultdict(list)
        for m in filtered:
            by_yr[m["year"]].append(m)

        editions = []
        for yr in sorted(by_yr.keys(), reverse=True)[:max_editions]:
            ms = by_yr[yr]
            w_yr = sum(1 for x in ms if x["result"] == "W")
            l_yr = sum(1 for x in ms if x["result"] == "L")
            bo_yr = max(x["roundOrd"] + (1 if x["round"] == "F" and x["result"] == "W" else 0) for x in ms)
            rnd_yr = "Champion" if bo_yr >= 7 else ("Runner-Up" if bo_yr == 6 else ROUND_NAMES_FROM_ORD.get(bo_yr, ms[-1]["round"]))
            editions.append({
                "year": yr,
                "roundReached": rnd_yr,
                "wins": w_yr,
                "losses": l_yr,
                "matches": [
                    {
                        "date": x["date"],
                        "round": x["round"],
                        "opponent": x["opponent"],
                        "opponentRank": x["opponentRank"],
                        "result": x["result"],
                        "score": x["score"],
                    }
                    for x in reversed(ms)
                ],
            })

        total = wins + losses
        return {
            "tournament": tourney_name,
            "wins": wins,
            "losses": losses,
            "winPct": round(100.0 * wins / total, 1) if total else 0.0,
            "appearances": len(by_yr),
            "titles": titles,
            "bestRound": best_round,
            "editions": editions,
        }

    def get_recent_matches(self, gender: str, pid: str, n: int = 10, before_date: str | None = None,
                           exclude_round: str | None = None) -> list[dict]:
        matches = self.player_matches.get((gender, pid), [])
        out = []
        for m in reversed(matches):
            if before_date and m["date"] > before_date:
                continue
            if before_date and m["date"] == before_date and exclude_round and m["round"] == exclude_round:
                continue
            out.append({
                "date": m["date"],
                "tournament": m["tournament"],
                "surface": m["surface"],
                "round": m["round"],
                "opponent": m["opponent"],
                "opponentRank": m["opponentRank"],
                "result": m["result"],
                "score": m["score"],
            })
            if len(out) >= n:
                break
        return out


# ---------------------------------------------------------------------------------------------
# External API fetchers (ESPN + LiveTennisAPI + The Odds API)
# ---------------------------------------------------------------------------------------------

def parse_espn_score(comps: list[dict], comp_obj: dict) -> dict | None:
    if len(comps) != 2:
        return None
    c1, c2 = comps[0], comps[1]
    l1 = c1.get("linescores") or []
    l2 = c2.get("linescores") or []
    sets = []
    for a, b in zip(l1, l2):
        va = int(round(a.get("value", 0))) if a.get("value") is not None else None
        vb = int(round(b.get("value", 0))) if b.get("value") is not None else None
        if va is None or vb is None:
            continue
        tb = a.get("tiebreak") or b.get("tiebreak")
        if tb is not None:
            lo_tb = min(int(a.get("tiebreak") or tb), int(b.get("tiebreak") or tb))
            sets.append(f"{va}-{vb}({lo_tb})")
        else:
            sets.append(f"{va}-{vb}")
    w_idx = 0 if c1.get("winner") else (1 if c2.get("winner") else None)
    if w_idx == 1 and sets:
        # Format score from winner's perspective cleanly
        w_sets = []
        for a, b in zip(l2, l1):
            va = int(round(a.get("value", 0))) if a.get("value") is not None else None
            vb = int(round(b.get("value", 0))) if b.get("value") is not None else None
            if va is None or vb is None:
                continue
            tb = b.get("tiebreak") if b.get("tiebreak") is not None else a.get("tiebreak")
            if a.get("tiebreak") is not None and b.get("tiebreak") is not None:
                tb = min(int(a["tiebreak"]), int(b["tiebreak"]))
            w_sets.append(f"{va}-{vb}({tb})" if tb is not None else f"{va}-{vb}")
        sets = w_sets
    score_str = " ".join(sets)
    if not score_str:
        notes = comp_obj.get("notes") or []
        if notes and isinstance(notes[0], dict):
            score_str = notes[0].get("text", "")
    w_name = None
    w_side = None
    if w_idx == 0:
        w_side = "A"
        w_name = (c1.get("athlete") or {}).get("displayName")
    elif w_idx == 1:
        w_side = "B"
        w_name = (c2.get("athlete") or {}).get("displayName")
    return {"score": score_str or "Completed", "winnerSide": w_side, "winnerName": w_name}


def fetch_espn_matches(tourney_surface_map: dict[str, str]) -> list[dict]:
    today_dt = datetime.now(ET_TZ).date()
    date_rng = f"{(today_dt - timedelta(days=3)).strftime('%Y%m%d')}-{(today_dt + timedelta(days=6)).strftime('%Y%m%d')}"
    seen_ids = set()
    rows: list[dict] = []

    for tour, gender in (("atp", "m"), ("wta", "w")):
        urls = [
            f"https://site.api.espn.com/apis/site/v2/sports/tennis/{tour}/scoreboard",
            f"https://site.api.espn.com/apis/site/v2/sports/tennis/{tour}/scoreboard?dates={date_rng}",
        ]
        for url in urls:
            try:
                r = requests.get(url, headers=HTTP_HEADERS, timeout=15)
                if r.status_code != 200:
                    continue
                data = r.json()
            except Exception:
                continue

            for ev in data.get("events", []):
                tname = ev.get("name") or ev.get("shortName") or "Tournament"
                is_major = bool(ev.get("major"))
                for grp in ev.get("groupings", []):
                    gname = ((grp.get("grouping") or {}).get("displayName") or "").lower()
                    if "double" in gname or "mixed" in gname:
                        continue
                    for comp in grp.get("competitions", []):
                        cid = str(comp.get("id") or "")
                        if not cid or cid in seen_ids:
                            continue
                        seen_ids.add(cid)
                        ctype = ((comp.get("type") or {}).get("slug") or "").lower()
                        if "double" in ctype or "mixed" in ctype:
                            continue
                        comps = comp.get("competitors") or []
                        if len(comps) != 2:
                            continue
                        p1 = (comps[0].get("athlete") or {}).get("displayName") or ""
                        p2 = (comps[1].get("athlete") or {}).get("displayName") or ""
                        if not p1 or not p2 or "tbd" in p1.lower() or "tbd" in p2.lower() or "/" in p1 or "/" in p2:
                            continue
                        state = ((comp.get("status") or {}).get("type") or {}).get("state") or "pre"
                        status = "live" if state == "in" else ("final" if state == "post" else "upcoming")
                        date_et, time_et, iso_utc = format_et_time(comp.get("date") or comp.get("startDate") or ev.get("date"))
                        rnd = (comp.get("round") or {}).get("displayName") or "Main Draw"
                        surf = normalize_surface(None, tname, tourney_surface_map)
                        is_next_gen = "next gen" in tname.lower()
                        best_of = 5 if (gender == "m" and is_major) else 3
                        format_note = (
                            "Next Gen Fast4 format (BO5 sets to 4 games) — model projects standard BO3 equivalent"
                            if is_next_gen else None
                        )
                        actual = parse_espn_score(comps, comp) if status == "final" else None
                        rows.append({
                            "matchId": f"espn-{cid}",
                            "source": "ESPN",
                            "tour": tour.upper(),
                            "gender": gender,
                            "tournament": tname,
                            "surface": surf,
                            "indoor": "indoor" in tname.lower() or "next gen" in tname.lower() or "limoges" in tname.lower(),
                            "tier": 5 if is_major else (4 if "next gen" in tname.lower() else 2),
                            "round": rnd,
                            "bestOf": best_of,
                            "formatNote": format_note,
                            "date": date_et,
                            "startTimeUtc": iso_utc,
                            "startTimeEt": time_et,
                            "status": status,
                            "actual": actual,
                            "nameA": p1,
                            "nameB": p2,
                            "metaA": {
                                "rank": clean_val((comps[0].get("curatedRank") or {}).get("current")),
                                "country": (((comps[0].get("athlete") or {}).get("flag") or {}).get("alt") or "")[:3].upper() or None,
                            },
                            "metaB": {
                                "rank": clean_val((comps[1].get("curatedRank") or {}).get("current")),
                                "country": (((comps[1].get("athlete") or {}).get("flag") or {}).get("alt") or "")[:3].upper() or None,
                            },
                        })
    return rows


def fetch_lta_matches(lta_key: str, existing: list[dict], tourney_surface_map: dict[str, str]) -> tuple[list[dict], bool]:
    if not lta_key:
        return existing, False
    base = "https://api.livetennisapi.com/api/public/v1"
    hdrs = {"X-API-Key": lta_key, "User-Agent": "Mozilla/5.0"}

    # Build dedup index on (date_et, frozenset({norm_a, norm_b})) and ±1d fallback
    by_pair_date: dict[tuple[str, frozenset], dict] = {}
    for m in existing:
        pair = frozenset({norm_text(m["nameA"]), norm_text(m["nameB"])})
        by_pair_date[(m["date"], pair)] = m

    def find_dup(date_et: str, pa: str, pb: str):
        pair = frozenset({norm_text(pa), norm_text(pb)})
        if (date_et, pair) in by_pair_date:
            return by_pair_date[(date_et, pair)]
        try:
            d0 = datetime.strptime(date_et, "%Y-%m-%d").date()
            for off in (-1, 1):
                alt = (d0 + timedelta(days=off)).strftime("%Y-%m-%d")
                if (alt, pair) in by_pair_date:
                    return by_pair_date[(alt, pair)]
        except Exception:
            pass
        return None

    lta_ok = False
    seen_lta_ids: set[str] = set()
    seen_lta_pid_pairs: set[frozenset] = set()
    endpoints = [
        ("live", "atp", "/matches?status=live&draw=singles&tour=atp&limit=50"),
        ("live", "wta", "/matches?status=live&draw=singles&tour=wta&limit=50"),
        ("live", "challenger", "/matches?status=live&draw=singles&tour=challenger&limit=50"),
        ("upcoming", "atp", "/matches?status=upcoming&draw=singles&tour=atp&limit=100"),
        ("upcoming", "wta", "/matches?status=upcoming&draw=singles&tour=wta&limit=100"),
        ("upcoming", "challenger", "/matches?status=upcoming&draw=singles&tour=challenger&limit=100"),
    ]
    for st_label, tour_slug, path in endpoints:
        try:
            r = requests.get(base + path, headers=hdrs, timeout=20)
            if r.status_code != 200:
                continue
            lta_ok = True
            items = r.json().get("data") or []
            for row in items:
                if row.get("is_doubles") or row.get("draw") == "doubles":
                    continue
                lta_mid = str(row.get("id") or "")
                if lta_mid and lta_mid in seen_lta_ids:
                    continue
                pl = row.get("players") or {}
                p1, p2 = pl.get("p1") or {}, pl.get("p2") or {}
                pid1, pid2 = p1.get("id"), p2.get("id")
                pid_pair = frozenset({f"lta:{pid1}", f"lta:{pid2}"}) if (pid1 and pid2) else None
                n1, n2 = (p1.get("name") or "").strip(), (p2.get("name") or "").strip()
                if not n1 or not n2 or "/" in n1 or "/" in n2 or "tbd" in n1.lower() or "tbd" in n2.lower():
                    continue
                date_et, time_et, iso_utc = format_et_time(row.get("scheduled_time"))
                tname = (row.get("tournament") or "Tournament").strip()
                surf = normalize_surface(row.get("surface"), tname, tourney_surface_map)
                tier_str = str(row.get("tier") or "").lower()
                tour_val = (row.get("tour") or tour_slug or "atp").lower()
                if "challenger" in tour_val:
                    tour_lbl = "CHALLENGER"
                    gender = "m"
                elif tour_val == "wta" or row.get("gender") == "women":
                    tour_lbl = "WTA"
                    gender = "w"
                else:
                    tour_lbl = "ATP"
                    gender = "m"

                best_of = 5 if (row.get("format") == "BO5" and "next gen" not in tname.lower()) else 3
                tier_num = 5 if "grand_slam" in tier_str else (4 if "1000" in tier_str or "finals" in tier_str else (3 if "500" in tier_str else (1 if "challenger" in tier_str else 2)))

                if lta_mid:
                    seen_lta_ids.add(lta_mid)
                if pid_pair:
                    if pid_pair in seen_lta_pid_pairs and st_label != "live":
                        continue
                    seen_lta_pid_pairs.add(pid_pair)

                dup = find_dup(date_et, n1, n2)
                if dup:
                    dup["surface"] = surf
                    if row.get("indoor") is not None:
                        dup["indoor"] = bool(row["indoor"])
                    if dup["nameA"] and norm_text(dup["nameA"]) == norm_text(n1):
                        pA_obj, pB_obj = p1, p2
                    else:
                        pA_obj, pB_obj = p2, p1
                    for meta_k, src_obj in (("metaA", pA_obj), ("metaB", pB_obj)):
                        if src_obj.get("ranking"):
                            dup[meta_k]["rank"] = int(src_obj["ranking"])
                        if src_obj.get("ranking_points"):
                            dup[meta_k]["pts"] = float(src_obj["ranking_points"])
                        if src_obj.get("country"):
                            dup[meta_k]["country"] = str(src_obj["country"]).upper()
                        if src_obj.get("hand"):
                            dup[meta_k]["hand"] = str(src_obj["hand"]).upper()[:1]
                    continue

                row_obj = {
                    "matchId": f"lta-{lta_mid}",
                    "source": "LiveTennisAPI",
                    "tour": tour_lbl,
                    "gender": gender,
                    "tournament": tname,
                    "surface": surf,
                    "indoor": bool(row.get("indoor")),
                    "tier": tier_num,
                    "round": row.get("round_code") or row.get("round") or "Main Draw",
                    "bestOf": best_of,
                    "formatNote": (
                        "Next Gen Fast4 format (BO5 sets to 4 games) — model projects standard BO3 equivalent"
                        if "next gen" in tname.lower() else None
                    ),
                    "date": date_et,
                    "startTimeUtc": iso_utc,
                    "startTimeEt": time_et,
                    "status": "live" if st_label == "live" else "upcoming",
                    "actual": None,
                    "nameA": n1,
                    "nameB": n2,
                    "metaA": {
                        "rank": clean_val(p1.get("ranking")),
                        "pts": clean_val(p1.get("ranking_points")),
                        "country": str(p1.get("country") or "").upper() or None,
                        "hand": str(p1.get("hand") or "").upper()[:1] or None,
                    },
                    "metaB": {
                        "rank": clean_val(p2.get("ranking")),
                        "pts": clean_val(p2.get("ranking_points")),
                        "country": str(p2.get("country") or "").upper() or None,
                        "hand": str(p2.get("hand") or "").upper()[:1] or None,
                    },
                }
                existing.append(row_obj)
                pair = frozenset({norm_text(n1), norm_text(n2)})
                by_pair_date[(date_et, pair)] = row_obj
        except Exception:
            continue

    # Also check Challenger fixtures feed for scheduled singles not yet in /matches
    try:
        r = requests.get(base + "/fixtures?draw=singles&tour=challenger&limit=100", headers=hdrs, timeout=20)
        if r.status_code == 200:
            lta_ok = True
            for row in r.json().get("data") or []:
                tour_val = str(row.get("tour") or "")
                if "doubles" in tour_val.lower() or row.get("status") in ("cancelled", "finished", "completed"):
                    continue
                lta_mid = str(row.get("match_id") or row.get("id") or "")
                if lta_mid and lta_mid in seen_lta_ids:
                    continue
                pid1, pid2 = row.get("player1_id"), row.get("player2_id")
                pid_pair = frozenset({f"lta:{pid1}", f"lta:{pid2}"}) if (pid1 and pid2) else None
                if pid_pair and pid_pair in seen_lta_pid_pairs:
                    continue
                n1, n2 = (row.get("player1_name") or "").strip(), (row.get("player2_name") or "").strip()
                if not n1 or not n2 or "/" in n1 or "/" in n2 or "tbd" in n1.lower() or "tbd" in n2.lower():
                    continue
                date_et, time_et, iso_utc = format_et_time(row.get("start_time") or row.get("event_date"))
                if find_dup(date_et, n1, n2):
                    continue
                if lta_mid:
                    seen_lta_ids.add(lta_mid)
                if pid_pair:
                    seen_lta_pid_pairs.add(pid_pair)
                tname = (row.get("tournament") or "Challenger").strip()
                row_obj = {
                    "matchId": f"lta-fix-{lta_mid}",
                    "source": "LiveTennisAPI",
                    "tour": "CHALLENGER",
                    "gender": "w" if row.get("gender") == "women" else "m",
                    "tournament": tname,
                    "surface": normalize_surface(row.get("surface"), tname, tourney_surface_map),
                    "indoor": False,
                    "tier": 1,
                    "round": row.get("round_code") or row.get("round") or "Main Draw",
                    "bestOf": 3,
                    "formatNote": None,
                    "date": date_et,
                    "startTimeUtc": iso_utc,
                    "startTimeEt": time_et,
                    "status": "upcoming",
                    "actual": None,
                    "nameA": n1,
                    "nameB": n2,
                    "metaA": {},
                    "metaB": {},
                }
                existing.append(row_obj)
                by_pair_date[(date_et, frozenset({norm_text(n1), norm_text(n2)}))] = row_obj
    except Exception:
        pass

    return existing, lta_ok


def supplement_lta_h2h(lta_key: str, matches: list[dict], max_calls: int = 10) -> None:
    if not lta_key:
        return
    base = "https://api.livetennisapi.com/api/public/v1/h2h"
    hdrs = {"X-API-Key": lta_key, "User-Agent": "Mozilla/5.0"}
    calls = 0
    for m in matches:
        if calls >= max_calls:
            break
        if m["status"] != "upcoming" or m["h2h"]["total"] > 0:
            continue
        pa_name, pb_name = m["playerA"]["name"], m["playerB"]["name"]
        if len(pa_name) < 3 or len(pb_name) < 3:
            continue
        try:
            calls += 1
            r = requests.get(base, params={"p1": pa_name, "p2": pb_name}, headers=hdrs, timeout=15)
            if r.status_code != 200:
                continue
            j = r.json()
            tot = j.get("totals") or {}
            if not tot.get("meetings"):
                continue
            a_wins = int(tot.get("p1_wins") or 0)
            b_wins = int(tot.get("p2_wins") or 0)
            bs = j.get("by_surface") or {}
            by_surface = {
                "Hard": {"aWins": int((bs.get("hard") or {}).get("p1") or 0), "bWins": int((bs.get("hard") or {}).get("p2") or 0)},
                "Clay": {"aWins": int((bs.get("clay") or {}).get("p1") or 0), "bWins": int((bs.get("clay") or {}).get("p2") or 0)},
                "Grass": {"aWins": int((bs.get("grass") or {}).get("p1") or 0), "bWins": int((bs.get("grass") or {}).get("p2") or 0)},
            }
            meetings = []
            for mt in j.get("meetings") or []:
                ws = "A" if mt.get("winner") == 1 else "B"
                meetings.append({
                    "date": str(mt.get("date") or "")[:10],
                    "tournament": str(mt.get("tournament") or ""),
                    "surface": normalize_surface(mt.get("surface")),
                    "round": str(mt.get("round_code") or mt.get("round") or ""),
                    "score": str(mt.get("score") or "Completed"),
                    "winnerSide": ws,
                    "winnerName": pa_name if ws == "A" else pb_name,
                })
            m["h2h"] = {
                "aWins": a_wins,
                "bWins": b_wins,
                "total": a_wins + b_wins,
                "bySurface": by_surface,
                "meetings": meetings[:25],
            }
        except Exception:
            continue


def fetch_odds_api(odds_key: str) -> tuple[dict[frozenset, dict], list[str]]:
    if not odds_key:
        return {}, []
    odds_by_pair: dict[frozenset, dict] = {}
    active_sports: list[str] = []
    try:
        r = requests.get("https://api.the-odds-api.com/v4/sports/", params={"apiKey": odds_key}, timeout=15)
        if r.status_code != 200:
            return {}, []
        active_sports = [s["key"] for s in r.json() if isinstance(s, dict) and str(s.get("key", "")).startswith("tennis_")]
    except Exception:
        return {}, []

    book_priority = ("draftkings", "fanduel", "betmgm", "caesars", "williamhill_us", "espnbet")
    for skey in active_sports[:6]:
        events = []
        for mkts in ("h2h,spreads,totals", "h2h"):
            try:
                r = requests.get(
                    f"https://api.the-odds-api.com/v4/sports/{skey}/odds",
                    params={"regions": "us", "markets": mkts, "oddsFormat": "american", "apiKey": odds_key},
                    timeout=15,
                )
                if r.status_code == 200:
                    events = r.json()
                    break
            except Exception:
                continue
        for ev in events:
            p1, p2 = ev.get("home_team") or "", ev.get("away_team") or ""
            if not p1 or not p2:
                continue
            bks = ev.get("bookmakers") or []
            if not bks:
                continue
            bks_sorted = sorted(bks, key=lambda b: book_priority.index(b["key"]) if b.get("key") in book_priority else 99)
            chosen = bks_sorted[0]
            h2h_map: dict[str, int] = {}
            tot_line = over_odds = under_odds = None
            sp_line_map: dict[str, tuple[float, int]] = {}
            for mkt in chosen.get("markets") or []:
                mk_key = mkt.get("key")
                outcomes = mkt.get("outcomes") or []
                if mk_key == "h2h":
                    for o in outcomes:
                        if o.get("name") and o.get("price") is not None:
                            h2h_map[norm_text(o["name"])] = int(o["price"])
                elif mk_key == "totals":
                    for o in outcomes:
                        if o.get("point") is not None and o.get("price") is not None:
                            tot_line = float(o["point"])
                            if str(o.get("name", "")).lower().startswith("over"):
                                over_odds = int(o["price"])
                            elif str(o.get("name", "")).lower().startswith("under"):
                                under_odds = int(o["price"])
                elif mk_key == "spreads":
                    for o in outcomes:
                        if o.get("name") and o.get("point") is not None and o.get("price") is not None:
                            sp_line_map[norm_text(o["name"])] = (float(o["point"]), int(o["price"]))
            n1, n2 = norm_text(p1), norm_text(p2)
            odds_by_pair[frozenset({n1, n2})] = {
                "bookmaker": chosen.get("title") or chosen.get("key") or "DraftKings",
                "h2hMap": h2h_map,
                "totalGamesLine": tot_line,
                "overOdds": over_odds,
                "underOdds": under_odds,
                "spreadMap": sp_line_map,
            }
    return odds_by_pair, active_sports


# ---------------------------------------------------------------------------------------------
# Model training & prediction
# ---------------------------------------------------------------------------------------------

def train_production_models(feat: pd.DataFrame, grids: dict) -> dict:
    t0 = time.time()
    max_day = feat["day"].max()
    val_cut = max_day - pd.Timedelta(days=365)
    tr = feat[(feat["day"] >= "2013-01-01") & (feat["day"] < val_cut)]
    va = feat[feat["day"] >= val_cut]
    print(f"Training winner model on {len(tr)} matches | validating on {len(va)} (cutoff {val_cut.date()})", flush=True)

    m_win = fit_clf(tr[ALL_FEATS], tr["y"], va[ALL_FEATS], va["y"])
    p_va_raw = sym_predict(m_win, va, ALL_FEATS)
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0.01, y_max=0.99).fit(p_va_raw, va["y"])

    def predict_win(X: pd.DataFrame) -> np.ndarray:
        p_raw = sym_predict(m_win, X, ALL_FEATS)
        p_iso = np.clip(iso.predict(p_raw), 0.02, 0.98)
        return np.clip(0.5 * p_iso + 0.5 * p_raw, 0.03, 0.97)

    sets_mask = feat["clean"].fillna(False) & feat["total_games"].notna()
    s_tr = feat[sets_mask & (feat["day"] >= "2013-01-01") & (feat["day"] < val_cut)]
    s_va = feat[sets_mask & (feat["day"] >= val_cut)]
    feats_sg = ALL_FEATS + SUM_FEATS

    m_both = fit_clf(s_tr[feats_sg], s_tr["both_win_set"], s_va[feats_sg], s_va["both_win_set"])
    m_games = fit_reg(s_tr[feats_sg], s_tr["total_games"], s_va[feats_sg], s_va["total_games"])

    # Calibrate Markov shifts & games_sd on trailing ~2 years
    s_cal = feat[sets_mask & (feat["day"] >= max_day - pd.Timedelta(days=730))].copy()
    p_cal = predict_win(s_cal)
    g_dir_cal = sym_predict_symmetric(m_games, s_cal, feats_sg, is_clf=False)

    mp_path = ART / "markov_params.json"
    if mp_path.exists():
        mp = json.loads(mp_path.read_text())
        sig_rel = float(mp.get("sig_rel", 0.05))
        sig_tot = float(mp.get("sig_tot", 0.035))
        blend_w = float(mp.get("blend_w_markov_both", 0.20))
    else:
        sig_rel, sig_tot, blend_w = 0.05, 0.035, 0.20

    shifts: dict[tuple[int, str], float] = {}
    for bo in (3, 5):
        for gen in ("m", "w"):
            mk = ((s_cal["best_of"] == bo) & (s_cal["gender"] == gen)).values
            if mk.sum() < 25:
                shifts[(bo, gen)] = 0.0
                continue
            target_mean = float(s_cal["total_games"].values[mk][-4000:].mean())
            gr = grids[bo]
            ea = s_cal["eA"].values[mk][-4000:]
            eb = s_cal["eB"].values[mk][-4000:]
            pt = p_cal[mk][-4000:]
            lo, hi = -0.12, 0.12
            for _ in range(16):
                mid = 0.5 * (lo + hi)
                pa, pb = gr.solve_mix(ea, eb, pt, mid, sig_rel, sig_tot)
                eg = float(gr.summarize(pa, pb, sig_rel, sig_tot)["e_games"].mean())
                if eg < target_mean:
                    lo = mid
                else:
                    hi = mid
            shifts[(bo, gen)] = 0.5 * (lo + hi)

    games_sd = {}
    for bo, default_sd in ((3, 5.77), (5, 8.72)):
        mk = (s_cal["best_of"] == bo).values
        games_sd[bo] = float((s_cal["total_games"].values[mk] - g_dir_cal[mk]).std()) if mk.sum() > 20 else default_sd

    print(
        f"Models trained + trailing 2y calibrated in {time.time() - t0:.1f}s | shifts={ {f'{k[0]}_{k[1]}': round(v, 4) for k, v in shifts.items()} }",
        flush=True,
    )
    return {
        "m_win": m_win,
        "iso": iso,
        "predict_win": predict_win,
        "m_both": m_both,
        "m_games": m_games,
        "feats_sg": feats_sg,
        "grids": grids,
        "shifts": shifts,
        "sig_rel": sig_rel,
        "sig_tot": sig_tot,
        "blend_w": blend_w,
        "games_sd": games_sd,
    }


def predict_five_targets(models: dict, fb: FeatureBuilder, gender: str, a_id: str, b_id: str,
                         surface: str, day_ts: pd.Timestamp, tourney_name: str, tier: int,
                         round_ord: int, best_of: int, indoor: bool, meta_a: dict, meta_b: dict,
                         vegas_match: dict | None = None, name_a: str = "", name_b: str = "") -> dict:
    mu = fb.mu_spw(gender, surface)
    pa_blk, pb_blk, pair = fb.pair_features(gender, a_id, b_id, surface, day_ts, tourney_name, mu)
    st_a, st_b = fb.players[(gender, a_id)], fb.players[(gender, b_id)]

    def info_feats(st, meta):
        rk = clean_val(meta.get("rank")) or clean_val(st.info.get("rank"))
        pts = clean_val(meta.get("pts")) or clean_val(st.info.get("pts"))
        age = clean_val(st.info.get("age"))
        ht = clean_val(st.info.get("ht"))
        hand = clean_val(meta.get("hand")) or clean_val(st.info.get("hand"))
        return dict(
            rank=math.log(rk) if rk and rk > 0 else math.log(400),
            pts=math.log1p(pts) if pts is not None and pts >= 0 else math.log1p(50),
            age=age if age else 25.0,
            ht=ht if ht else (188.0 if gender == "m" else 174.0),
            lefty=1.0 if hand == "L" else 0.0,
        )

    ia, ib = info_feats(st_a, meta_a), info_feats(st_b, meta_b)
    row: dict = {}
    for k in pa_blk:
        if k in ("elo", "elo_o", "elo_s", "spw", "rpw", "ace", "df", "first_in", "first_won", "second_won",
                 "bp_saved", "bp_conv", "hold", "brk", "spw_sd", "rpw_sd", "n_match", "n_surf", "n_serve",
                 "form10", "form5", "win10", "min7", "min14", "n14", "rest", "t_n", "t_wr", "t_resid",
                 "t_best", "e_srv"):
            row[f"d_{k}"] = float(pa_blk[k] - pb_blk[k])
    for k in ("rank", "pts", "age", "ht", "lefty"):
        row[f"d_{k}"] = float(ia[k] - ib[k])
    for k in ("h2h_wr", "h2h_resid", "h2h_s_wr", "h2h_n", "h2h_s_n", "elo_p"):
        row[k] = float(pair[k])
    row["eA"] = float(pa_blk["e_srv"])
    row["eB"] = float(pb_blk["e_srv"])
    row["e_sum"] = row["eA"] + row["eB"]
    row["spw_sum"] = float(pa_blk["spw"] + pb_blk["spw"])
    row["hold_sum"] = float(pa_blk["hold"] + pb_blk["hold"])
    row["rpw_sum"] = float(pa_blk["rpw"] + pb_blk["rpw"])
    row["ace_sum"] = float(pa_blk["ace"] + pb_blk["ace"])
    row["n_serve_min"] = float(min(pa_blk["n_serve"], pb_blk["n_serve"]))
    row["t_n_sum"] = float(pa_blk["t_n"] + pb_blk["t_n"])
    row["surface_code"] = {"Hard": 0, "Clay": 1, "Grass": 2}.get(surface, 0)
    row["tier"] = int(tier)
    row["best_of"] = int(best_of)
    row["indoor"] = 1 if indoor else 0
    row["gender_w"] = 1 if gender == "w" else 0
    row["round_ord"] = int(round_ord)

    X = pd.DataFrame([row])
    pA = float(models["predict_win"](X)[0])
    pB = 1.0 - pA

    p_both_dir = float(sym_predict_symmetric(models["m_both"], X, models["feats_sg"], is_clf=True)[0])
    g_dir = float(sym_predict_symmetric(models["m_games"], X, models["feats_sg"], is_clf=False)[0])

    bo = 5 if best_of == 5 else 3
    gr = models["grids"][bo]
    sh = models["shifts"].get((bo, gender), 0.0)
    pa_mk, pb_mk = gr.solve_mix(np.array([row["eA"]]), np.array([row["eB"]]), np.array([pA]),
                                sh, models["sig_rel"], models["sig_tot"])
    mk = gr.summarize(pa_mk, pb_mk, models["sig_rel"], models["sig_tot"])

    p_both_raw = float(np.clip(models["blend_w"] * mk["p_both_win_set"][0] + (1.0 - models["blend_w"]) * p_both_dir, 0.02, 0.96))

    # Reconcile exact set scores strictly preserving pA, pB and pBothWinSet
    need = bo // 2 + 1
    mk_fin = {fk: float(mk["finals"][fk][0]) for fk in gr.finals}
    mk_win_multi = sum(mk_fin[(need, k)] for k in range(1, need))
    mk_lose_multi = sum(mk_fin[(k, need)] for k in range(1, need))
    mk_multi_tot = max(mk_win_multi + mk_lose_multi, 1e-6)

    m_A = p_both_raw * (mk_win_multi / mk_multi_tot)
    m_B = p_both_raw * (mk_lose_multi / mk_multi_tot)
    cap_A = max(0.0, pA - 0.005)
    cap_B = max(0.0, pB - 0.005)
    if m_A > cap_A:
        excess = m_A - cap_A
        m_A = cap_A
        m_B = min(cap_B, m_B + excess)
    if m_B > cap_B:
        excess = m_B - cap_B
        m_B = cap_B
        m_A = min(cap_A, m_A + excess)

    exact_scores: dict[str, float] = {}
    exact_scores[f"{need}-0"] = max(0.0, pA - m_A)
    for k in range(1, need):
        w_ratio = mk_fin[(need, k)] / max(mk_win_multi, 1e-6)
        exact_scores[f"{need}-{k}"] = m_A * w_ratio
    exact_scores[f"0-{need}"] = max(0.0, pB - m_B)
    for k in range(1, need):
        l_ratio = mk_fin[(k, need)] / max(mk_lose_multi, 1e-6)
        exact_scores[f"{k}-{need}"] = m_B * l_ratio

    p_both_win = m_A + m_B
    p_a_wins_set = 1.0 - exact_scores[f"0-{need}"]
    p_b_wins_set = 1.0 - exact_scores[f"{need}-0"]
    e_sets = sum((int(k.split("-")[0]) + int(k.split("-")[1])) * v for k, v in exact_scores.items())

    if bo == 3:
        set_lines = [
            {
                "line": 2.5,
                "overProb": round(100.0 * p_both_win, 1),
                "underProb": round(100.0 * (1.0 - p_both_win), 1),
                "overFairOdds": prob_to_american(p_both_win),
                "underFairOdds": prob_to_american(1.0 - p_both_win),
            }
        ]
    else:
        p_o45 = exact_scores.get("3-2", 0.0) + exact_scores.get("2-3", 0.0)
        set_lines = [
            {
                "line": 3.5,
                "overProb": round(100.0 * p_both_win, 1),
                "underProb": round(100.0 * (1.0 - p_both_win), 1),
                "overFairOdds": prob_to_american(p_both_win),
                "underFairOdds": prob_to_american(1.0 - p_both_win),
            },
            {
                "line": 4.5,
                "overProb": round(100.0 * p_o45, 1),
                "underProb": round(100.0 * (1.0 - p_o45), 1),
                "overFairOdds": prob_to_american(p_o45),
                "underFairOdds": prob_to_american(1.0 - p_o45),
            },
        ]

    # Total games
    e_games = 0.5 * g_dir + 0.5 * float(mk["e_games"][0])
    pmf = mk["games_pmf"][0]
    g_sd = models["games_sd"][bo]
    base_lines = [19.5, 20.5, 21.5, 22.5, 23.5, 24.5] if bo == 3 else [33.5, 35.5, 37.5, 39.5, 41.5]
    vegas_tot_line = vegas_match.get("totalGamesLine") if vegas_match else None
    if vegas_tot_line is not None and vegas_tot_line not in base_lines:
        base_lines = sorted(set(base_lines + [float(vegas_tot_line)]))

    game_lines = []
    for ln in base_lines:
        idx = min(len(pmf), max(0, int(math.floor(ln)) + 1))
        pmf_over = float(pmf[idx:].sum())
        dir_over = float(1.0 - norm.cdf((ln - g_dir) / g_sd))
        po = float(np.clip(0.5 * pmf_over + 0.5 * dir_over, 0.03, 0.97))
        pu = 1.0 - po
        game_lines.append({
            "line": float(ln),
            "overProb": round(100.0 * po, 1),
            "underProb": round(100.0 * pu, 1),
            "overFairOdds": prob_to_american(po),
            "underFairOdds": prob_to_american(pu),
            "isVegasLine": bool(vegas_tot_line is not None and abs(ln - vegas_tot_line) < 0.01),
        })

    # Choose default headline total games line (nearest to expected games or Vegas line)
    if vegas_tot_line is not None:
        key_gl = next((gl for gl in game_lines if gl["isVegasLine"]), game_lines[len(game_lines) // 2])
    else:
        key_gl = min(game_lines, key=lambda gl: abs(gl["line"] - e_games))

    # Vegas matching + edge
    vegas_out = None
    ml_vegas_a = ml_vegas_b = ml_edge_a = ml_edge_b = None
    tot_edge = tot_pick_side = None
    if vegas_match:
        hmap = vegas_match.get("h2hMap") or {}
        ml_vegas_a = hmap.get(norm_text(name_a))
        ml_vegas_b = hmap.get(norm_text(name_b))
        imp_a, imp_b = novig_pair(ml_vegas_a, ml_vegas_b)
        if imp_a is not None:
            ml_edge_a = round((pA - imp_a) * 100.0, 1)
        if imp_b is not None:
            ml_edge_b = round((pB - imp_b) * 100.0, 1)

        vo_over, vo_under = vegas_match.get("overOdds"), vegas_match.get("underOdds")
        if vegas_tot_line is not None and vo_over is not None and vo_under is not None:
            io, iu = novig_pair(vo_over, vo_under)
            po_line = key_gl["overProb"] / 100.0
            pu_line = key_gl["underProb"] / 100.0
            if io is not None and iu is not None:
                eo = (po_line - io) * 100.0
                eu = (pu_line - iu) * 100.0
                if eo >= eu:
                    tot_pick_side, tot_edge = "OVER", round(eo, 1)
                else:
                    tot_pick_side, tot_edge = "UNDER", round(eu, 1)

        vegas_out = {
            "bookmaker": vegas_match.get("bookmaker"),
            "moneylineA": ml_vegas_a,
            "moneylineB": ml_vegas_b,
            "impliedA": round(100.0 * imp_a, 1) if imp_a is not None else None,
            "impliedB": round(100.0 * imp_b, 1) if imp_b is not None else None,
            "totalGamesLine": vegas_tot_line,
            "overOdds": vo_over,
            "underOdds": vo_under,
            "totPickSide": tot_pick_side,
            "totEdgePct": tot_edge,
        }

    pick_side = "A" if pA >= pB else "B"
    pick_prob = max(pA, pB)
    pick_edge = (ml_edge_a if pick_side == "A" else ml_edge_b) if (ml_edge_a is not None and ml_edge_b is not None) else 0.0
    if ml_edge_a is not None and ml_edge_b is not None and max(ml_edge_a, ml_edge_b) > 0:
        # Highlight highest positive edge side when Vegas odds exist
        best_side = "A" if ml_edge_a >= ml_edge_b else "B"
        best_prob = pA if best_side == "A" else pB
        conf, grade, units = edge_grade(best_prob, max(ml_edge_a, ml_edge_b))
    else:
        conf, grade, units = edge_grade(pick_prob, max(0.0, (pick_prob - 0.5) * 20.0))

    p_set1_a = float(np.clip(mk["p_set1"][0], 0.03, 0.97))
    p_set1_b = 1.0 - p_set1_a

    # Ordered exact set scores for UI
    ordered_keys = ["2-0", "2-1", "1-2", "0-2"] if bo == 3 else ["3-0", "3-1", "3-2", "2-3", "1-3", "0-3"]
    exact_scores_pct = [{"score": k, "prob": round(100.0 * exact_scores.get(k, 0.0), 1)} for k in ordered_keys]

    return {
        "winner": {
            "pA": round(100.0 * pA, 1),
            "pB": round(100.0 * pB, 1),
            "fairOddsA": prob_to_american(pA),
            "fairOddsB": prob_to_american(pB),
            "pickSide": pick_side,
            "pickProb": round(100.0 * pick_prob, 1),
            "vegasOddsA": ml_vegas_a,
            "vegasOddsB": ml_vegas_b,
            "edgeA": ml_edge_a,
            "edgeB": ml_edge_b,
            "confidence": conf,
            "grade": grade,
            "units": units,
        },
        "totalSets": {
            "expectedSets": round(e_sets, 2),
            "exactScores": exact_scores_pct,
            "setLines": set_lines,
            "pickSummary": f"Over {set_lines[0]['line']}" if set_lines[0]["overProb"] >= 50 else f"Under {set_lines[0]['line']}",
        },
        "totalGames": {
            "expectedGames": round(e_games, 1),
            "keyLine": key_gl["line"],
            "keyOverProb": key_gl["overProb"],
            "keyUnderProb": key_gl["underProb"],
            "keyPick": "OVER" if key_gl["overProb"] >= key_gl["underProb"] else "UNDER",
            "gameLines": game_lines,
        },
        "eachWinsSet": {
            "pAWinsSet": round(100.0 * p_a_wins_set, 1),
            "pBWinsSet": round(100.0 * p_b_wins_set, 1),
            "fairOddsA": prob_to_american(p_a_wins_set),
            "fairOddsB": prob_to_american(p_b_wins_set),
        },
        "bothWinSet": {
            "yesProb": round(100.0 * p_both_win, 1),
            "noProb": round(100.0 * (1.0 - p_both_win), 1),
            "fairOddsYes": prob_to_american(p_both_win),
            "fairOddsNo": prob_to_american(1.0 - p_both_win),
            "pick": "Yes" if p_both_win >= 0.5 else "No",
        },
        "set1Winner": {
            "pA": round(100.0 * p_set1_a, 1),
            "pB": round(100.0 * p_set1_b, 1),
            "fairOddsA": prob_to_american(p_set1_a),
            "fairOddsB": prob_to_american(p_set1_b),
            "pickSide": "A" if p_set1_a >= p_set1_b else "B",
        },
        "vegas": vegas_out,
    }


def build_player_block_ui(store: HistoricalStore, fb: FeatureBuilder, gender: str, pid: str,
                          raw_name: str, surface: str, tourney_name: str, match_date: str,
                          round_str: str, meta: dict, is_final: bool) -> dict:
    st = fb.players[(gender, pid)]
    rk_espn = store.espn_ranks.get((gender, pid), {})
    rank = clean_val(meta.get("rank")) or rk_espn.get("rank") or clean_val(st.info.get("rank"))
    pts = clean_val(meta.get("pts")) or rk_espn.get("pts") or clean_val(st.info.get("pts"))
    country = clean_val(meta.get("country")) or rk_espn.get("country") or clean_val(st.info.get("ioc")) or ""
    hand = clean_val(meta.get("hand")) or clean_val(st.info.get("hand")) or "R"
    age = clean_round(st.info.get("age"), 1)
    ht = clean_val(st.info.get("ht"))
    day_ts = pd.Timestamp(match_date)
    blk = fb.player_block(gender, pid, surface, day_ts, fb.mu_spw(gender, surface))

    before_d = match_date if is_final else None
    ex_rnd = round_str if is_final else None

    recent = store.get_recent_matches(gender, pid, n=10, before_date=before_d, exclude_round=ex_rnd)
    w10 = sum(1 for m in recent if m["result"] == "W")
    l10 = len(recent) - w10

    return {
        "id": pid,
        "name": st.info.get("name") or raw_name,
        "country": str(country).upper()[:3],
        "hand": str(hand).upper()[:1],
        "age": age,
        "heightCm": int(round(ht)) if ht else None,
        "rank": int(rank) if rank else None,
        "rankPoints": int(round(pts)) if pts is not None else None,
        "eloOverall": round(float(st.elo_o), 1),
        "eloSurface": round(float(st.elo_s[surface]), 1),
        "win10Pct": round(100.0 * blk["win10"], 1),
        "l10Record": f"{w10}-{l10}" if recent else "0-0",
        "form10": round(float(blk["form10"]), 3),
        "min7": int(round(float(blk["min7"]))),
        "min14": int(round(float(blk["min14"]))),
        "restDays": int(round(float(blk["rest"]))),
        "surfaceStats": fb.surface_profile(gender, pid),
        "tourneyHistory": store.get_tourney_history(gender, pid, tourney_name, before_date=before_d, exclude_round=ex_rnd),
        "recentMatches": recent,
    }


def build_players_payload(store: HistoricalStore, fb: FeatureBuilder, max_day: pd.Timestamp) -> dict:
    cutoff = max_day - pd.Timedelta(days=540)
    buckets: dict[str, list[tuple[str, str, int, float]]] = {"ATP": [], "WTA": [], "CHALLENGER": []}
    for (g, pid), st in fb.players.items():
        if st.n_o < 10:
            continue
        last_d, tour = store.last_seen.get((g, pid), (pd.Timestamp("2010-01-01"), "atp"))
        if last_d < cutoff:
            continue
        espn_rk = store.espn_ranks.get((g, pid), {})
        rk = espn_rk.get("rank") or clean_val(st.info.get("rank")) or 9999
        rk_sort = int(rk) if rk and rk > 0 else 9999
        if g == "w":
            buckets["WTA"].append((g, pid, rk_sort, -float(st.elo_o)))
        elif tour == "chall" and rk_sort > 100:
            buckets["CHALLENGER"].append((g, pid, rk_sort, -float(st.elo_o)))
        else:
            buckets["ATP"].append((g, pid, rk_sort, -float(st.elo_o)))

    chosen: list[tuple[str, str, str]] = []
    for tlabel, cap in (("ATP", 50), ("WTA", 50), ("CHALLENGER", 20)):
        buckets[tlabel].sort(key=lambda x: (x[2], x[3]))
        for g, pid, _, _ in buckets[tlabel][:cap]:
            chosen.append((tlabel, g, pid))

    players_out = []
    chosen_by_gender: dict[str, list[tuple[str, str]]] = {"m": [], "w": []}
    for tlabel, g, pid in chosen:
        chosen_by_gender[g].append((pid, (fb.players[(g, pid)].info.get("name") or pid)))
        st = fb.players[(g, pid)]
        espn_rk = store.espn_ranks.get((g, pid), {})
        rk = espn_rk.get("rank") or clean_val(st.info.get("rank"))
        pts = espn_rk.get("pts") or clean_val(st.info.get("pts"))
        recent10 = store.get_recent_matches(g, pid, n=10)
        recent = recent10[:5]
        w10 = sum(1 for m in recent10 if m["result"] == "W")
        l10 = len(recent10) - w10

        # Top 6 tournaments played by this player (summary only in players.json)
        all_m = store.player_matches.get((g, pid), [])
        by_nt: dict[str, list[dict]] = defaultdict(list)
        for m in all_m:
            if m["normTourney"]:
                by_nt[m["normTourney"]].append(m)
        top_nts = sorted(
            by_nt.items(),
            key=lambda kv: (len(kv[1]), sum(1 for x in kv[1] if x["round"] == "F" and x["result"] == "W")),
            reverse=True,
        )[:6]
        top_tourneys = []
        for _, ms in top_nts:
            disp_name = ms[-1]["tournament"]
            th = store.get_tourney_history(g, pid, disp_name, max_editions=0)
            th["editions"] = []
            top_tourneys.append(th)

        players_out.append({
            "id": pid,
            "name": st.info.get("name") or pid,
            "tour": tlabel,
            "gender": g,
            "country": str(espn_rk.get("country") or st.info.get("ioc") or "").upper()[:3],
            "hand": str(st.info.get("hand") or "R").upper()[:1],
            "age": clean_round(st.info.get("age"), 1),
            "heightCm": int(round(st.info["ht"])) if clean_val(st.info.get("ht")) else None,
            "rank": int(rk) if rk else None,
            "rankPoints": int(round(pts)) if pts is not None else None,
            "eloOverall": round(float(st.elo_o), 1),
            "eloHard": round(float(st.elo_s["Hard"]), 1),
            "eloClay": round(float(st.elo_s["Clay"]), 1),
            "eloGrass": round(float(st.elo_s["Grass"]), 1),
            "win10Pct": round(100.0 * (w10 / max(w10 + l10, 1)), 1),
            "l10Record": f"{w10}-{l10}",
            "surfaceStats": fb.surface_profile(g, pid),
            "topTournaments": top_tourneys,
            "recentMatches": recent,
        })

    # Pairwise H2H across chosen players who have met in history
    h2h_pairs: dict[str, dict] = {}
    for g in ("m", "w"):
        plist = chosen_by_gender[g]
        for i in range(len(plist)):
            id1, nm1 = plist[i]
            for j in range(i + 1, len(plist)):
                id2, nm2 = plist[j]
                lo, hi = (id1, id2) if id1 < id2 else (id2, id1)
                lo_name, hi_name = (nm1, nm2) if id1 < id2 else (nm2, nm1)
                if (g, lo, hi) not in store.h2h_meetings:
                    continue
                h = store.get_h2h(g, lo, lo_name, hi, hi_name)
                if h["total"] <= 0:
                    continue
                cap_m = 10 if h["total"] >= 4 else 5
                h2h_pairs[f"{g}__{lo}__{hi}"] = {
                    "gender": g,
                    "p1Id": lo,
                    "p2Id": hi,
                    "p1Name": lo_name,
                    "p2Name": hi_name,
                    "p1Wins": h["aWins"],
                    "p2Wins": h["bWins"],
                    "total": h["total"],
                    "bySurface": {
                        s: {"p1": h["bySurface"][s]["aWins"], "p2": h["bySurface"][s]["bWins"]}
                        for s in ("Hard", "Clay", "Grass")
                    },
                    "meetings": h["meetings"][:cap_m],
                }

    surface_mu = {f"{g}_{s}": round(fb.mu_spw(g, s), 4) for g in ("m", "w") for s in ("Hard", "Clay", "Grass")}
    return {
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "playerCount": len(players_out),
        "h2hPairCount": len(h2h_pairs),
        "surfaceMu": surface_mu,
        "players": players_out,
        "h2hPairs": h2h_pairs,
    }


def build_research_payload() -> dict:
    rep_path = ART / "research_report.json"
    tune_path = ART / "tune_report.json"
    rep = json.loads(rep_path.read_text()) if rep_path.exists() else {}
    tune = json.loads(tune_path.read_text()) if tune_path.exists() else {}

    feat_labels = {
        "d_rpw": "Return Points Won (Opp-Adj, Surface-Blended)",
        "d_age": "Player Age Gap",
        "d_pts": "Official Ranking Points",
        "d_elo": "Blended Elo (50% Overall + 50% Surface)",
        "elo_p": "Elo Win Probability",
        "d_spw": "Serve Points Won (Opp-Adj, Surface-Blended)",
        "d_elo_s": "Surface-Specific Elo",
        "d_n_serve": "Serve Sample Experience (Surface)",
        "d_n_surf": "Surface Match Experience",
        "d_min7": "Fatigue: Minutes Played Last 7 Days",
        "d_win10": "Recent Form: Last-10 Win Rate",
        "d_elo_o": "Overall Career Elo",
        "d_form5": "Recent 5-Match Elo Residual",
        "d_rank": "Official Tour Rank (log)",
        "d_form10": "Recent 10-Match Elo Residual",
    }
    group_labels = {
        "profile": "Profile & Experience (Age, Ht, Hand, Matches)",
        "rank": "Official Rankings & Points",
        "serve_return": "Serve & Return Point Quality",
        "fatigue": "Schedule Fatigue (7d / 14d Mins & Rest)",
        "form": "Recent Match Form (L5 / L10)",
        "context": "Match Context (Surface, Tier, BO3/BO5, Tour)",
        "h2h": "Head-to-Head History",
        "serve_detail": "Serve Detail (Aces, DFs, 1st/2nd %)",
        "tourney_history": "Tournament History",
        "pressure": "Pressure Stats (Hold %, Break %, BP Saved)",
        "elo": "Elo Ratings (Overall & Surface)",
    }

    perm = rep.get("winner_permutation_importance", {})
    top_perm = [
        {
            "feature": k,
            "label": feat_labels.get(k, k),
            "importance": round(float(v), 5),
        }
        for k, v in list(perm.items())[:12]
    ]

    ab = rep.get("winner_group_ablation", {})
    ab_rows = sorted(
        [
            {
                "group": g,
                "label": group_labels.get(g, g),
                "deltaIfRemoved": round(float(d.get("delta_if_removed", 0.0)), 5),
                "onlyAcc": round(100.0 * float(d.get("only_acc", 0.5)), 1),
                "onlyLogloss": round(float(d.get("only_logloss", 0.69)), 4),
            }
            for g, d in ab.items()
        ],
        key=lambda x: -x["deltaIfRemoved"],
    )

    ou = tune.get("over_under", {})
    ou_rows = [
        {
            "key": k,
            "bestOf": 3 if k.startswith("bo3_") else 5,
            "line": float(k.split("_")[1]),
            "overRate": round(100.0 * float(v.get("over_rate", 0.5)), 1),
            "baseLogloss": round(float(v.get("base", 0.69)), 4),
            "markovLogloss": round(float(v.get("markov", 0.69)), 4),
            "directLogloss": round(float(v.get("direct", 0.69)), 4),
            "blendLogloss": round(float(v.get("blend", 0.69)), 4),
        }
        for k, v in ou.items()
    ]

    win = rep.get("winner", {})
    base = win.get("baselines", {})
    return {
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "split": {
            "warmup": "2010–2012",
            "train": "2013–2021",
            "valid": "2022",
            "test": "2023–Nov 2026",
            "nTrain": int(rep.get("n_train", 84326)),
            "nValid": int(rep.get("n_valid", 10827)),
            "nTest": int(rep.get("n_test", 47941)),
        },
        "winner": {
            "fullAcc": round(100.0 * float(win.get("acc", 0.6508)), 1),
            "fullLogloss": round(float(win.get("logloss", 0.6199)), 4),
            "brier": round(float(win.get("brier", 0.216)), 4),
            "eloAcc": round(100.0 * float(base.get("elo_acc", 0.6363)), 1),
            "eloLogloss": round(float(base.get("elo_only", 0.6384)), 4),
            "rankAcc": round(100.0 * float(base.get("rank_acc", 0.6245)), 1),
            "rankLogloss": round(float(base.get("rank_only", 0.6428)), 4),
            "coinLogloss": round(float(base.get("coin", 0.6931)), 4),
            "byTour": [
                {"tour": "WTA", "acc": round(100.0 * float(win.get("wta_acc", 0.6651)), 1), "logloss": round(float(win.get("wta_logloss", 0.6033)), 4)},
                {"tour": "ATP Tour", "acc": round(100.0 * float(win.get("atp_acc", 0.6594)), 1), "logloss": round(float(win.get("atp_logloss", 0.6024)), 4)},
                {"tour": "Challenger", "acc": round(100.0 * float(win.get("chall_acc", 0.6409)), 1), "logloss": round(float(win.get("chall_logloss", 0.6347)), 4)},
            ],
            "reliability": [
                {
                    "bucket": r["b"],
                    "n": int(r["n"]),
                    "predPct": round(100.0 * float(r["pred"]), 1),
                    "actualPct": round(100.0 * float(r["actual"]), 1),
                }
                for r in win.get("reliability", [])
            ],
        },
        "topFeatures": top_perm,
        "groupAblation": ab_rows,
        "markovDayForm": {
            "sigRel": tune.get("sig_rel", 0.05),
            "sigTot": tune.get("sig_tot", 0.035),
            "bothWinSet": {
                "baseLogloss": round(float((tune.get("both_win_set") or {}).get("base", 0.6552)), 4),
                "directLogloss": round(float((tune.get("both_win_set") or {}).get("direct", 0.6473)), 4),
                "markovLogloss": round(float((tune.get("both_win_set") or {}).get("markov", 0.6480)), 4),
                "blendLogloss": round(float((tune.get("both_win_set") or {}).get("blend", 0.6470)), 4),
                "actualRatePct": round(100.0 * float((tune.get("both_win_set") or {}).get("actual", 0.3628)), 1),
            },
            "totalGames": {
                "baseMae": round(float((tune.get("total_games") or {}).get("base_mae", 5.46)), 2),
                "directMae": round(float((tune.get("total_games") or {}).get("direct_mae", 4.98)), 2),
                "markovMae": round(float((tune.get("total_games") or {}).get("markov_mae", 5.02)), 2),
                "blendMae": round(float((tune.get("total_games") or {}).get("blend_mae", 4.99)), 2),
            },
            "set1": {
                "markovLogloss": round(float((tune.get("set1") or {}).get("markov", 0.6445)), 4),
                "matchProbLogloss": round(float((tune.get("set1") or {}).get("match_prob", 0.6488)), 4),
            },
            "overUnder": ou_rows,
        },
        "takeaways": [
            "Return Points Won (opponent-adjusted, surface-blended) is the #1 predictive stat on the walk-forward test set, outperforming Elo and official rankings alone.",
            "Serve + Return stats alone achieve 64.0% accuracy vs 63.6% Elo alone and 62.5% rankings alone; adding age, experience, and fatigue pushes accuracy to 65.1% (WTA 66.5%, ATP 65.9%, Challenger 64.1%).",
            "Head-to-head and career tournament history add almost zero out-of-sample predictive lift once Elo and serve/return quality are known, so we surface them richly as context without letting small-sample noise distort model odds.",
            "Pure iid Markov chains over-predict competitive 3-setters (47% vs 36% actual) because players have good/bad days. Integrating day-form random effects (σ_rel=0.05, σ_tot=0.035) fixes straight-set rates and aligns total games MAE (4.99 vs 5.46 baseline).",
        ],
    }


MONTH_NAMES = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _classify_level(is_major: bool, raw_code: str | None, tname: str, tour: str) -> str:
    tl = (tname or "").lower()
    rc = (raw_code or "").upper()
    if is_major or rc == "G" or any(k in tl for k in ("australian open", "roland garros", "french open", "wimbledon", "us open")):
        return "Grand Slam"
    if "finals" in tl or rc == "F":
        return "Finals"
    if tour == "CHALLENGER" or rc == "C":
        return "Challenger"
    if rc == "D" or any(k in tl for k in ("davis cup", "billie jean", "united cup", "laver cup")):
        return "Team"
    if rc in ("M", "1000") or any(
        k in tl
        for k in (
            "indian wells", "bnp paribas open", "miami open", "monte-carlo", "monte carlo",
            "madrid open", "mutua madrid", "internazionali", "italian open", "rome",
            "canadian open", "national bank open", "cincinnati", "shanghai",
            "rolex paris", "paris masters", "china open", "wuhan open",
            "qatar totalenergies", "dubai duty free",
        )
    ):
        return "1000"
    if rc == "500":
        return "500"
    if rc in ("250", "A"):
        return "250"
    return "250"


def build_calendar_payload(
    df: pd.DataFrame,
    tourney_surface_map: dict[str, str],
    built_matches: list[dict],
) -> dict:
    today_dt = datetime.now(ET_TZ).date()
    today_str = today_dt.strftime("%Y-%m-%d")
    cur_year = today_dt.year

    # 1. Extract historical tournament metadata & champions from TML (cur_year - 1 & cur_year)
    tml_meta: dict[tuple[str, str], dict] = {}       # (tour, norm_key) -> { level, surface, indoor, drawSize }
    tml_champs: dict[tuple[int, str, str], dict] = {} # (year, tour, norm_key) -> rec
    tml_season_events: dict[int, list[dict]] = defaultdict(list)

    recent_df = df[df["tourney_dt"].dt.year >= cur_year - 1].copy()
    for (tour_raw, tid), grp in recent_df.groupby(["tour", "tourney_id"], sort=False):
        tour = "CHALLENGER" if tour_raw == "chall" else ("WTA" if tour_raw == "wta" else "ATP")
        first = grp.iloc[0]
        tname = str(first.get("tourney_name") or "").strip()
        if not tname:
            continue
        nt = norm_tourney(tname)
        raw_nt = norm_text(tname)
        yr = int(first["tourney_dt"].year)
        start_d = first["tourney_dt"].strftime("%Y-%m-%d")
        end_d = grp["day"].max().strftime("%Y-%m-%d")
        surf = str(first.get("surface") or "Hard")
        raw_lvl = str(first.get("tourney_level") or "")
        lvl = _classify_level(raw_lvl == "G", raw_lvl, tname, tour)
        ind_raw = str(first.get("indoor") or "").strip().lower()
        indoor = True if ind_raw.startswith(("i", "y", "1", "t")) else (False if ind_raw.startswith(("o", "n", "0", "f")) else None)
        draw_sz = clean_val(first.get("draw_size"))

        finals = grp[grp["round"] == "F"]
        champ = runner = fscore = None
        if len(finals) > 0:
            frow = finals.iloc[-1]
            champ = clean_val(frow.get("winner_name"))
            runner = clean_val(frow.get("loser_name"))
            fscore = clean_val(frow.get("score"))

        meta_obj = {
            "level": lvl,
            "surface": surf,
            "indoor": indoor,
            "drawSize": int(draw_sz) if draw_sz else None,
        }
        rec = {
            "id": f"tml-{yr}-{tour.lower()}-{tid}",
            "season": yr,
            "tour": tour,
            "name": tname,
            "normName": nt,
            "rawNorm": raw_nt,
            "startDate": start_d,
            "endDate": end_d,
            "surface": surf,
            "level": lvl,
            "isMajor": lvl == "Grand Slam",
            "indoor": indoor,
            "venue": None,
            "champion": champ,
            "runnerUp": runner,
            "finalScore": fscore,
        }
        for k_str in {nt, raw_nt}:
            if k_str:
                tml_meta[(tour, k_str)] = meta_obj
                tml_champs[(yr, tour, k_str)] = rec
        if yr == cur_year:
            tml_season_events[yr].append(rec)

    # 2. Index active slate matches by tournament name (both exact & normalized)
    active_by_norm: dict[tuple[str, str], dict] = {}
    for m in built_matches:
        nt = norm_tourney(m["tournament"])
        key = (m["tour"], nt)
        if key not in active_by_norm:
            active_by_norm[key] = {"count": 0, "exactName": m["tournament"]}
        active_by_norm[key]["count"] += 1

    # 3. Fetch ESPN full-year schedules for cur_year & cur_year + 1
    espn_venues: dict[tuple[str, str], str] = {}
    espn_by_season: dict[int, list[dict]] = defaultdict(list)

    for yr in (cur_year, cur_year + 1):
        for espn_tour, tour_lbl, win_slug in (("atp", "ATP", "mens-singles"), ("wta", "WTA", "womens-singles")):
            url = f"https://site.api.espn.com/apis/site/v2/sports/tennis/{espn_tour}/scoreboard?dates={yr}"
            try:
                r = requests.get(url, headers=HTTP_HEADERS, timeout=20)
                if r.status_code != 200:
                    continue
                evs = r.json().get("events") or []
            except Exception:
                evs = []

            for ev in evs:
                tname = (ev.get("name") or ev.get("shortName") or "").strip()
                if not tname:
                    continue
                nt = norm_tourney(tname)
                s_date = str(ev.get("date") or "")[:10]
                e_date = str(ev.get("endDate") or s_date)[:10]
                if len(s_date) != 10:
                    continue
                venue = ((ev.get("venue") or {}).get("displayName") or "").strip() or None
                if venue:
                    espn_venues[(tour_lbl, nt)] = venue
                prev_champ = None
                for pw in ev.get("previousWinners") or []:
                    slug = ((pw.get("type") or {}).get("slug") or "").lower()
                    if slug == win_slug and pw.get("displayName"):
                        prev_champ = str(pw["displayName"]).strip()
                        break

                espn_by_season[yr].append({
                    "espnId": str(ev.get("id") or ""),
                    "season": yr,
                    "tour": tour_lbl,
                    "name": tname,
                    "normName": nt,
                    "startDate": s_date,
                    "endDate": e_date,
                    "isMajor": bool(ev.get("major")),
                    "venue": venue,
                    "prevChamp": prev_champ,
                })

    def candidate_keys(tname: str, venue: str | None) -> list[str]:
        keys = [norm_tourney(tname), norm_text(tname)]
        if venue:
            parts = [norm_text(p) for p in venue.split(",") if p.strip()]
            for p in parts[:2]:
                if p:
                    keys.append(p)
        # Also first significant word of norm_tourney (e.g., "brisbane anz" -> "brisbane", "barcelona banc" -> "barcelona")
        nt_words = [w for w in norm_tourney(tname).split() if len(w) >= 4]
        if nt_words:
            keys.append(nt_words[0])
            if len(nt_words) >= 2:
                keys.append(f"{nt_words[0]} {nt_words[1]}")
        out = []
        for k in keys:
            if k and k not in out:
                out.append(k)
        return out

    def match_tml_record(yr_val: int, tour_val: str, tname: str, venue: str | None, start_d: str) -> tuple[dict | None, dict | None]:
        cands = candidate_keys(tname, venue)
        other_tour = "ATP" if tour_val == "WTA" else "WTA"
        meta = None
        for ck in cands:
            if (tour_val, ck) in tml_meta:
                meta = tml_meta[(tour_val, ck)]
                break
        if meta is None:
            for ck in cands:
                if (other_tour, ck) in tml_meta:
                    meta = tml_meta[(other_tour, ck)]
                    break
        champ_rec = None
        for ck in cands:
            rec = tml_champs.get((yr_val, tour_val, ck))
            if rec:
                # Verify date is reasonably close (within 40 days) so e.g. two events in same city don't collide
                try:
                    d1 = datetime.strptime(start_d, "%Y-%m-%d").date()
                    d2 = datetime.strptime(rec["startDate"], "%Y-%m-%d").date()
                    if abs((d1 - d2).days) <= 45:
                        champ_rec = rec
                        break
                except Exception:
                    champ_rec = rec
                    break
        return meta, champ_rec

    # 4. Merge ESPN + TML per season cleanly
    seasons = [cur_year + 1, cur_year] if espn_by_season.get(cur_year + 1) else [cur_year]
    events_out: list[dict] = []

    for yr in seasons:
        seen_keys: set[tuple[str, str]] = set()
        matched_tml_ids: set[str] = set()

        # First: ESPN ATP/WTA calendar entries
        for ev in espn_by_season.get(yr, []):
            tour = ev["tour"]
            nt = ev["normName"]
            key = (tour, nt)
            if key in seen_keys:
                continue
            seen_keys.add(key)

            venue = ev["venue"] or espn_venues.get(key) or espn_venues.get(("ATP" if tour == "WTA" else "WTA", nt))
            meta, tml_cur = match_tml_record(yr, tour, ev["name"], venue, ev["startDate"])
            _, tml_prev = match_tml_record(yr - 1, tour, ev["name"], venue, ev["startDate"].replace(str(yr), str(yr - 1), 1))
            meta = meta or {}
            if tml_cur:
                matched_tml_ids.add(tml_cur["id"])
                seen_keys.add((tour, tml_cur["normName"]))

            surf = meta.get("surface") or normalize_surface(None, f"{ev['name']} {venue or ''}", tourney_surface_map)
            lvl = _classify_level(ev["isMajor"], None, ev["name"], tour)
            if meta.get("level") and meta["level"] != "250" and lvl == "250":
                lvl = meta["level"]

            champ = tml_cur["champion"] if tml_cur else None
            runner = tml_cur["runnerUp"] if tml_cur else None
            fscore = tml_cur["finalScore"] if tml_cur else None
            defending = ev["prevChamp"] or (tml_prev["champion"] if tml_prev else None)

            if ev["startDate"] <= today_str <= ev["endDate"]:
                status = "active"
            elif ev["endDate"] < today_str or champ:
                status = "completed"
            else:
                status = "upcoming"

            act = active_by_norm.get(key) if yr == cur_year else None
            if not act and tml_cur and yr == cur_year:
                act = active_by_norm.get((tour, tml_cur["normName"]))
            try:
                month_num = int(ev["startDate"][5:7])
            except Exception:
                month_num = 1

            events_out.append({
                "id": f"cal-{yr}-{tour.lower()}-{ev['espnId'] or nt}",
                "season": yr,
                "tour": tour,
                "name": ev["name"],
                "startDate": ev["startDate"],
                "endDate": ev["endDate"],
                "month": month_num,
                "monthLabel": MONTH_NAMES[month_num] if 1 <= month_num <= 12 else "Jan",
                "surface": surf,
                "level": lvl,
                "isMajor": lvl == "Grand Slam",
                "indoor": meta.get("indoor"),
                "venue": venue,
                "status": status,
                "defendingChampion": defending,
                "champion": champ,
                "runnerUp": runner,
                "finalScore": fscore,
                "activeMatchCount": act["count"] if act else 0,
                "slateTourneyName": act["exactName"] if act else None,
            })

        # Second: TML cur_year ATP/WTA events missed by ESPN + full Challenger calendar
        if yr == cur_year:
            for tev in tml_season_events.get(yr, []):
                if tev["id"] in matched_tml_ids:
                    continue
                tour = tev["tour"]
                nt = tev["normName"]
                # Skip individual Davis Cup / BJK tie rows (keep main tours & Challengers crisp)
                if tev["level"] == "Team" and (":" in tev["name"] or "play-offs" in tev["name"].lower()):
                    continue
                key = (tour, nt)
                dedup_key = (tour, nt, tev["startDate"][:7]) if tour == "CHALLENGER" else key
                if key in seen_keys or dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                if tour != "CHALLENGER":
                    seen_keys.add(key)

                act = active_by_norm.get(key)
                status = "active" if (tev["startDate"] <= today_str <= tev["endDate"] or (act and not tev["champion"])) else "completed"
                try:
                    month_num = int(tev["startDate"][5:7])
                except Exception:
                    month_num = 1

                events_out.append({
                    "id": tev["id"],
                    "season": yr,
                    "tour": tour,
                    "name": tev["name"],
                    "startDate": tev["startDate"],
                    "endDate": tev["endDate"],
                    "month": month_num,
                    "monthLabel": MONTH_NAMES[month_num] if 1 <= month_num <= 12 else "Jan",
                    "surface": tev["surface"],
                    "level": tev["level"],
                    "isMajor": tev["isMajor"],
                    "indoor": tev["indoor"],
                    "venue": espn_venues.get((tour, nt)),
                    "status": status,
                    "defendingChampion": None,
                    "champion": tev["champion"],
                    "runnerUp": tev["runnerUp"],
                    "finalScore": tev["finalScore"],
                    "activeMatchCount": act["count"] if act else 0,
                    "slateTourneyName": act["exactName"] if act else None,
                })

            # Third: ensure any currently active tournament on built_matches (e.g. Dec live Challengers) is listed
            for (tour, nt), act in active_by_norm.items():
                if (tour, nt) in seen_keys:
                    continue
                sample_m = next((m for m in built_matches if m["tour"] == tour and norm_tourney(m["tournament"]) == nt), None)
                if not sample_m:
                    continue
                seen_keys.add((tour, nt))
                s_date = sample_m["date"]
                try:
                    month_num = int(s_date[5:7])
                except Exception:
                    month_num = today_dt.month
                events_out.append({
                    "id": f"cal-live-{yr}-{tour.lower()}-{nt}",
                    "season": yr,
                    "tour": tour,
                    "name": act["exactName"],
                    "startDate": s_date,
                    "endDate": s_date,
                    "month": month_num,
                    "monthLabel": MONTH_NAMES[month_num] if 1 <= month_num <= 12 else "Dec",
                    "surface": sample_m["surface"],
                    "level": _classify_level(False, None, act["exactName"], tour),
                    "isMajor": False,
                    "indoor": sample_m.get("indoor"),
                    "venue": None,
                    "status": "active",
                    "defendingChampion": None,
                    "champion": None,
                    "runnerUp": None,
                    "finalScore": None,
                    "activeMatchCount": act["count"],
                    "slateTourneyName": act["exactName"],
                })

    tour_order = {"ATP": 0, "WTA": 1, "CHALLENGER": 2}
    events_out.sort(key=lambda x: (x["season"], x["startDate"], tour_order.get(x["tour"], 9), x["name"]))
    default_season = (cur_year + 1) if (today_dt.month >= 11 and (cur_year + 1) in seasons) else cur_year

    return {
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "todayDate": today_str,
        "seasons": seasons,
        "defaultSeason": default_season,
        "totalEvents": len(events_out),
        "events": events_out,
    }


def main() -> None:
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    calendar_only = "--calendar-only" in sys.argv
    lta_key = os.environ.get("LIVETENNISAPI_KEY", "").strip()
    odds_key = os.environ.get("ODDS_API_KEY", "").strip()

    print("1/5 Loading TennisMyLife historical matches (2010–present + ongoing)...", flush=True)
    df = load_matches(from_year=2010, include_ongoing=True)
    print(f"    Loaded {len(df)} matches through {df['day'].max().date()}", flush=True)

    if calendar_only:
        surf_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for tname, surf in zip(df["tourney_name"], df["surface"]):
            nt = norm_tourney(str(tname or ""))
            if nt:
                surf_counts[nt][str(surf)] += 1
        t_surf_map = {nt: max(c.items(), key=lambda kv: kv[1])[0] for nt, c in surf_counts.items() if c}
        existing_matches = []
        mp = OUT_DIR / "matches.json"
        if mp.exists():
            existing_matches = json.loads(mp.read_text()).get("matches", [])
        cal = sanitize_json(build_calendar_payload(df, t_surf_map, existing_matches))
        (OUT_DIR / "calendar.json").write_text(json.dumps(cal, separators=(",", ":"), allow_nan=False))
        print(f"Calendar built in {time.time() - t0:.1f}s | seasons={cal['seasons']} | events={cal['totalEvents']}", flush=True)
        return

    print("2/5 Building leak-free Elo & surface-adjusted feature state...", flush=True)
    feat, fb = build_features(df)
    feat = add_context_cols(feat)
    store = HistoricalStore(df, fb)
    store.fetch_espn_rankings()

    print("3/5 Training production winner + sets/games models & calibrating Markov...", flush=True)
    grids = {3: load_grid(3, ART), 5: load_grid(5, ART)}
    models = train_production_models(feat, grids)

    print("4/5 Fetching live/upcoming/recent matches + odds...", flush=True)
    raw_matches = fetch_espn_matches(store.tourney_surface_map)
    raw_matches, lta_ok = fetch_lta_matches(lta_key, raw_matches, store.tourney_surface_map)
    odds_by_pair, active_odds_sports = fetch_odds_api(odds_key)

    # Keep all live/upcoming matches + up to 12 most recent completed matches for card context
    live_up = [m for m in raw_matches if m["status"] in ("live", "upcoming")]
    finals = sorted([m for m in raw_matches if m["status"] == "final"], key=lambda x: x.get("startTimeUtc") or x["date"], reverse=True)[:12]
    slate_raw = live_up + finals

    today_et = datetime.now(ET_TZ).strftime("%Y-%m-%d")
    yesterday_et = (datetime.now(ET_TZ).date() - timedelta(days=1)).strftime("%Y-%m-%d")

    built_matches = []
    for m in slate_raw:
        g = m["gender"]
        a_id = store.resolve_id(g, m["nameA"]) or f"unseen:{norm_text(m['nameA'])}"
        b_id = store.resolve_id(g, m["nameB"]) or f"unseen:{norm_text(m['nameB'])}"
        pair_key = frozenset({norm_text(m["nameA"]), norm_text(m["nameB"])})
        v_match = odds_by_pair.get(pair_key)

        rnd_code = str(m["round"]).upper()
        rnd_ord = ROUND_ORD.get(rnd_code, 5 if "SEMIFINAL" in rnd_code else (6 if "FINAL" in rnd_code else (4 if "QUARTER" in rnd_code else 3)))
        day_ts = pd.Timestamp(m["date"])

        preds = predict_five_targets(
            models=models,
            fb=fb,
            gender=g,
            a_id=a_id,
            b_id=b_id,
            surface=m["surface"],
            day_ts=day_ts,
            tourney_name=m["tournament"],
            tier=m["tier"],
            round_ord=rnd_ord,
            best_of=m["bestOf"],
            indoor=m["indoor"],
            meta_a=m["metaA"],
            meta_b=m["metaB"],
            vegas_match=v_match,
            name_a=m["nameA"],
            name_b=m["nameB"],
        )

        is_final = m["status"] == "final"
        before_d = m["date"] if is_final else None
        ex_rnd = m["round"] if is_final else None
        if ex_rnd and "group" in ex_rnd.lower():
            ex_rnd = "RR"

        player_a = build_player_block_ui(store, fb, g, a_id, m["nameA"], m["surface"], m["tournament"], m["date"], ex_rnd or "", m["metaA"], is_final)
        player_b = build_player_block_ui(store, fb, g, b_id, m["nameB"], m["surface"], m["tournament"], m["date"], ex_rnd or "", m["metaB"], is_final)
        h2h = store.get_h2h(g, a_id, player_a["name"], b_id, player_b["name"], before_date=before_d, exclude_round=ex_rnd)

        built_matches.append({
            "matchId": m["matchId"],
            "source": m["source"],
            "tour": m["tour"],
            "gender": g,
            "tournament": m["tournament"],
            "surface": m["surface"],
            "indoor": m["indoor"],
            "tier": m["tier"],
            "round": m["round"],
            "bestOf": m["bestOf"],
            "formatNote": m["formatNote"],
            "date": m["date"],
            "startTimeUtc": m["startTimeUtc"],
            "startTimeEt": m["startTimeEt"],
            "status": m["status"],
            "actual": m["actual"],
            "playerA": player_a,
            "playerB": player_b,
            "h2h": h2h,
            "predictions": {k: v for k, v in preds.items() if k != "vegas"},
            "vegas": preds["vegas"],
            "hasVegasOdds": preds["vegas"] is not None,
        })

    # Optional H2H enrichment via LiveTennisAPI for upcoming matches lacking TML meetings
    supplement_lta_h2h(lta_key, built_matches, max_calls=10)

    # Sort matches: live -> upcoming soonest first -> final newest first
    status_order = {"live": 0, "upcoming": 1, "final": 2}
    built_matches.sort(key=lambda x: (status_order.get(x["status"], 9), x["date"] if x["status"] != "final" else "", x["startTimeUtc"]))
    # Reverse final ordering inside final bucket so latest final appears first
    non_finals = [m for m in built_matches if m["status"] != "final"]
    only_finals = sorted([m for m in built_matches if m["status"] == "final"], key=lambda x: (x["date"], x["startTimeUtc"]), reverse=True)
    built_matches = non_finals + only_finals

    date_counts: dict[str, int] = defaultdict(int)
    for m in built_matches:
        date_counts[m["date"]] += 1
    dates_list = [
        {
            "date": d,
            "label": format_date_label(d, today_et, yesterday_et),
            "count": date_counts[d],
            "isToday": d == today_et,
            "isYesterday": d == yesterday_et,
        }
        for d in sorted(date_counts.keys())
    ]

    matches_payload = {
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "todayDate": today_et,
        "dates": dates_list,
        "summary": {
            "totalMatches": len(built_matches),
            "upcomingCount": sum(1 for m in built_matches if m["status"] == "upcoming"),
            "liveCount": sum(1 for m in built_matches if m["status"] == "live"),
            "finalCount": sum(1 for m in built_matches if m["status"] == "final"),
            "tours": {
                "ATP": sum(1 for m in built_matches if m["tour"] == "ATP"),
                "WTA": sum(1 for m in built_matches if m["tour"] == "WTA"),
                "CHALLENGER": sum(1 for m in built_matches if m["tour"] == "CHALLENGER"),
            },
            "hasVegasOdds": any(m["hasVegasOdds"] for m in built_matches),
            "activeOddsSports": active_odds_sports,
            "ltaEnabled": lta_ok,
            "testAcc": 65.1,
            "testMatches": 47941,
        },
        "matches": built_matches,
    }

    print("5/5 Writing JSON payloads to web/public/data/tennis/...", flush=True)
    players_payload = build_players_payload(store, fb, feat["day"].max())
    research_payload = build_research_payload()
    calendar_payload = build_calendar_payload(df, store.tourney_surface_map, built_matches)

    for fname, payload in (
        ("matches.json", matches_payload),
        ("players.json", players_payload),
        ("research.json", research_payload),
        ("calendar.json", calendar_payload),
    ):
        clean_obj = sanitize_json(payload)
        dumped = (
            json.dumps(clean_obj, indent=1, allow_nan=False)
            if fname == "research.json"
            else json.dumps(clean_obj, separators=(",", ":"), allow_nan=False)
        )
        (OUT_DIR / fname).write_text(dumped)

    print(
        f"Done in {time.time() - t0:.1f}s | matches={len(built_matches)} (upcoming={matches_payload['summary']['upcomingCount']}, "
        f"final={matches_payload['summary']['finalCount']}) | players={players_payload['playerCount']} | h2hPairs={players_payload['h2hPairCount']} | calendar={calendar_payload['totalEvents']}",
        flush=True,
    )


if __name__ == "__main__":
    main()

