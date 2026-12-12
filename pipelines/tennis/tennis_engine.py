"""Tennis feature engine + Markov point-model.

Two halves:
  1. `FeatureBuilder` - walks every match chronologically (ATP tour + Challenger + WTA) and builds
     leak-free pre-match features: Elo (overall + per surface), opponent-adjusted serve/return
     point stats (surface-blended), hold/break rates, form, fatigue, head-to-head,
     tournament history, rank/age/height/hand.
  2. `MarkovGrid` - exact set/game distributions from serve-point probabilities, used for
     total sets, total games, P(win a set) and P(both players win a set).
"""
from __future__ import annotations

import math
import re
from collections import defaultdict, deque
from pathlib import Path

import numpy as np
import pandas as pd

CACHE = Path(__file__).parent / "cache"

ROUND_ORD = {"Q1": -3, "Q2": -2, "Q3": -1, "R128": 0, "R64": 1, "R32": 2, "R16": 3, "RR": 3, "QF": 4,
             "SF": 5, "BR": 5, "F": 6}
TIER = {"G": 5, "F": 4, "M": 4, "1000": 4, "500": 3, "A": 2, "250": 2, "D": 2, "C": 1}
STAT_COLS = ["w_ace", "w_df", "w_svpt", "w_1stIn", "w_1stWon", "w_2ndWon", "w_SvGms", "w_bpSaved", "w_bpFaced",
             "l_ace", "l_df", "l_svpt", "l_1stIn", "l_1stWon", "l_2ndWon", "l_SvGms", "l_bpSaved", "l_bpFaced"]

# ---------------------------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------------------------

_SET_RE = re.compile(r"(\d+)-(\d+)(?:\((\d+)\))?")


def parse_score(score: str, best_of: int) -> dict:
    """-> dict(status, sets_w, sets_l, games_w, games_l, first_set_w(bool), clean)."""
    out = dict(status="ok", sets_w=np.nan, sets_l=np.nan, games_w=np.nan, games_l=np.nan, set1_w=np.nan,
               tiebreaks=np.nan, clean=False)
    if not isinstance(score, str) or not score.strip():
        out["status"] = "missing"
        return out
    s = score.upper()
    if "W/O" in s or "WO" == s.strip() or "WALKOVER" in s:
        out["status"] = "wo"
        return out
    if "RET" in s or "DEF" in s or "ABD" in s or "UNF" in s:
        out["status"] = "ret"
    toks = score.replace("[", " [").split()
    sw = sl = gw = gl = tb = 0
    first = None
    ok = True
    for t in toks:
        if t.startswith("["):  # match tiebreak / super-tiebreak
            ok = False
            continue
        m = _SET_RE.match(t)
        if not m:
            continue
        a, b = int(m.group(1)), int(m.group(2))
        gw += a
        gl += b
        if m.group(3) is not None:
            tb += 1
        if first is None:
            first = a > b
        if a > b:
            sw += 1
        else:
            sl += 1
        # sanity: legal completed set
        hi, lo = max(a, b), min(a, b)
        if not ((hi == 6 and lo <= 4) or (hi == 7 and lo in (5, 6)) or (hi > 7 and hi - lo == 2)):
            if out["status"] != "ret":
                ok = False
    need = best_of // 2 + 1
    if out["status"] == "ok" and ok and sw == need and sl < need:
        out.update(sets_w=sw, sets_l=sl, games_w=gw, games_l=gl, set1_w=bool(first), tiebreaks=tb, clean=True)
    elif out["status"] == "ret" and first is not None:
        out.update(set1_w=bool(first))
    return out


def load_matches(from_year: int = 2010, include_ongoing: bool = False) -> pd.DataFrame:
    frames = []
    ongoing_map = {
        "ongoing_tourneys.csv": "atp",
        "ch_ongoing_tourney.csv": "chall",
        "wta_ongoing_tourneys.csv": "wta",
    }
    for p in sorted(CACHE.glob("*.csv")):
        n = p.name
        if n in ongoing_map:
            if not include_ongoing:
                continue
            df = pd.read_csv(p, low_memory=False)
            df["tour"] = ongoing_map[n]
            df["gender"] = np.where(df["tour"] == "wta", "w", "m")
            df["_ongoing"] = True
            frames.append(df)
            continue
        if n.startswith(("ongoing", "ch_ongoing", "wta_ongoing")):
            continue
        try:
            year = int(n[:4])
        except ValueError:
            continue
        if year < from_year:
            continue
        df = pd.read_csv(p, low_memory=False)
        if n.endswith("_challenger.csv"):
            df["tour"] = "chall"
        elif n.endswith("_wta.csv"):
            df["tour"] = "wta"
        else:
            df["tour"] = "atp"
        df["gender"] = np.where(df["tour"] == "wta", "w", "m")
        df["_ongoing"] = False
        frames.append(df)
    d = pd.concat(frames, ignore_index=True)
    d = d.dropna(subset=["winner_id", "loser_id", "surface", "tourney_date"]).copy()
    d["surface"] = d["surface"].replace({"Carpet": "Hard"})
    d = d[d["surface"].isin(["Hard", "Clay", "Grass"])].copy()
    d["winner_id"] = d["winner_id"].astype(str)
    d["loser_id"] = d["loser_id"].astype(str)
    d["best_of"] = pd.to_numeric(d["best_of"], errors="coerce").fillna(3).astype(int)
    d["tourney_dt"] = pd.to_datetime(d["tourney_date"].astype(int).astype(str), format="%Y%m%d", errors="coerce")
    d = d.dropna(subset=["tourney_dt"])
    d["round_ord"] = d["round"].map(ROUND_ORD).fillna(3).astype(int)
    adj_day = d["tourney_dt"] + pd.to_timedelta(d["round_ord"].clip(lower=0), unit="D")
    d["day"] = pd.to_datetime(np.where(d["_ongoing"], d["tourney_dt"], adj_day))
    d = d.drop(columns=["_ongoing"])
    d["tier"] = d["tourney_level"].astype(str).map(TIER).fillna(2).astype(int)
    d = d.drop_duplicates(subset=["tourney_id", "match_num", "winner_id", "loser_id", "round"])
    d = d.sort_values(["day", "tourney_dt", "round_ord", "match_num"], kind="mergesort").reset_index(drop=True)
    sc = [parse_score(s, b) for s, b in zip(d["score"], d["best_of"])]
    sdf = pd.DataFrame(sc)
    d = pd.concat([d, sdf], axis=1)
    d = d[d["status"] != "wo"].reset_index(drop=True)
    for c in STAT_COLS + ["minutes", "winner_rank", "loser_rank", "winner_rank_points", "loser_rank_points",
                          "winner_age", "loser_age", "winner_ht", "loser_ht"]:
        d[c] = pd.to_numeric(d[c], errors="coerce")
    return d


# ---------------------------------------------------------------------------------------------
# Feature builder
# ---------------------------------------------------------------------------------------------

DECAY_O = 0.985     # per-match decay of overall serve/return accumulators (half-life ~46 matches)
DECAY_S = 0.975     # per-match decay on a single surface
K_SERVE = 400.0     # prior strength (points) toward tour mean
K_SURF = 350.0      # prior strength (points) toward player's own overall rate
NS = 18             # accumulator width


def elo_k(n: int) -> float:
    return 250.0 / ((n + 5) ** 0.4)


def p_elo(ra: float, rb: float) -> float:
    return 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))


class PState:
    __slots__ = ("elo_o", "n_o", "elo_s", "n_s", "acc_o", "acc_s", "recent", "last", "info")

    def __init__(self):
        self.elo_o = 1500.0
        self.n_o = 0
        self.elo_s = {"Hard": 1500.0, "Clay": 1500.0, "Grass": 1500.0}
        self.n_s = {"Hard": 0, "Clay": 0, "Grass": 0}
        self.acc_o = [0.0] * NS
        self.acc_s = {"Hard": [0.0] * NS, "Clay": [0.0] * NS, "Grass": [0.0] * NS}
        self.recent = deque(maxlen=40)   # (day, minutes, resid, won)
        self.last = None
        self.info = {}


def _acc_vec(stats: dict, opp: dict, adj_s: float, adj_r: float) -> list[float] | None:
    """Accumulator contribution of one match for one player.
    stats/opp: dict with ace, df, svpt, in1, won1, won2, svgms, bps, bpf of that player/opponent."""
    sv, osv = stats["svpt"], opp["svpt"]
    if not (sv and sv > 0 and osv and osv > 0):
        return None
    try:
        sv_won = stats["won1"] + stats["won2"]
        rt_won = osv - (opp["won1"] + opp["won2"])
        second_pts = sv - stats["in1"]
        svg, osvg = stats["svgms"], opp["svgms"]
        lost_hold = stats["bpf"] - stats["bps"]
        opp_lost_hold = opp["bpf"] - opp["bps"]
    except TypeError:
        return None
    vec = [sv, adj_s * sv, osv, adj_r * osv, stats["ace"], stats["df"], stats["in1"], stats["won1"],
           second_pts, stats["won2"], stats["bpf"], stats["bps"], opp["bpf"], opp["bpf"] - opp["bps"],
           svg, svg - lost_hold, osvg, opp_lost_hold]
    if any(v != v for v in vec):
        return None
    return vec


class FeatureBuilder:
    def __init__(self, mu: dict | None = None):
        self.players: dict[tuple, PState] = defaultdict(PState)
        self.h2h: dict[tuple, list] = defaultdict(lambda: [0, 0, 0.0])          # (g,lo,hi) -> [w_lo, w_hi, resid_lo]
        self.h2h_s: dict[tuple, list] = defaultdict(lambda: [0, 0, 0.0])        # + surface
        self.tourney: dict[tuple, list] = defaultdict(lambda: [0, 0, 0.0, -1])  # (g,tname,pid)->[n,w,resid,best]
        self.mu = mu or {}   # (gender, surface) -> mean serve points won

    # -- league-average serve points won ----------------------------------------------------
    def mu_spw(self, gender: str, surface: str) -> float:
        return self.mu.get((gender, surface), 0.64 if gender == "m" else 0.57)

    # -- ratio helpers ------------------------------------------------------------------------
    @staticmethod
    def _ratio(num: float, den: float, prior: float, k: float) -> float:
        return (num + prior * k) / (den + k)

    def _player_rates(self, st: PState, surface: str, mu: float) -> dict:
        ao, as_ = st.acc_o, st.acc_s[surface]
        r = {}

        def blend(i_num, i_den, prior, k_o=K_SERVE, k_s=K_SURF, scale=1.0):
            ov = self._ratio(ao[i_num], ao[i_den] * scale, prior, k_o)
            sv = self._ratio(as_[i_num], as_[i_den] * scale, ov, k_s)
            return ov, sv

        # prior league values (rough tour means; shrinkage keeps tiny samples sane)
        ov, sv = blend(1, 0, mu)
        r["spw"], r["spw_o"] = sv, ov
        ov, sv = blend(3, 2, 1 - mu)
        r["rpw"], r["rpw_o"] = sv, ov
        ov, sv = blend(4, 0, 0.06 if mu > 0.6 else 0.04)
        r["ace"] = sv
        ov, sv = blend(5, 0, 0.028)
        r["df"] = sv
        ov, sv = blend(6, 0, 0.62)
        r["first_in"] = sv
        ov, sv = blend(7, 6, 0.72 if mu > 0.6 else 0.66)
        r["first_won"] = sv
        ov, sv = blend(9, 8, 0.53 if mu > 0.6 else 0.48)
        r["second_won"] = sv
        ov, sv = blend(11, 10, 0.62 if mu > 0.6 else 0.55, 60, 60)
        r["bp_saved"] = sv
        ov, sv = blend(13, 12, 0.38 if mu > 0.6 else 0.45, 60, 60)
        r["bp_conv"] = sv
        ov, sv = blend(15, 14, 0.80 if mu > 0.6 else 0.66, 40, 40)
        r["hold"] = sv
        ov, sv = blend(17, 16, 0.20 if mu > 0.6 else 0.34, 40, 40)
        r["brk"] = sv
        r["spw_sd"] = r["spw"] - r["spw_o"]
        r["rpw_sd"] = r["rpw"] - r["rpw_o"]
        r["n_serve"] = math.log1p(as_[0])
        r["n_serve_o"] = math.log1p(ao[0])
        return r

    # -- per-player block ---------------------------------------------------------------------
    def player_block(self, gender: str, pid: str, surface: str, day: pd.Timestamp, mu: float) -> dict:
        st = self.players[(gender, pid)]
        rates = self._player_rates(st, surface, mu)
        b = dict(rates)
        b["elo_o"] = st.elo_o
        b["elo_s"] = st.elo_s[surface]
        b["elo"] = 0.5 * (st.elo_o + st.elo_s[surface])
        b["n_match"] = math.log1p(st.n_o)
        b["n_surf"] = math.log1p(st.n_s[surface])
        rec = list(st.recent)
        last10 = rec[-10:]
        last5 = rec[-5:]
        b["form10"] = sum(x[2] for x in last10) / (len(last10) + 4) if last10 else 0.0
        b["form5"] = sum(x[2] for x in last5) / (len(last5) + 3) if last5 else 0.0
        b["win10"] = (sum(x[3] for x in last10) + 4 * 0.5) / (len(last10) + 4)
        m7 = m14 = n14 = 0.0
        for d0, mins, _, _ in reversed(rec):
            gap = (day - d0).days
            if gap < 0:
                continue
            if gap > 14:
                break
            m14 += mins
            n14 += 1
            if gap <= 7:
                m7 += mins
        b["min7"], b["min14"], b["n14"] = m7, m14, n14
        b["rest"] = float(min((day - st.last).days, 30)) if st.last is not None else 30.0
        return b

    # -- pair features (read-only) -----------------------------------------------------------
    def pair_features(self, gender: str, a: str, b: str, surface: str, day, tname: str, mu: float) -> tuple[dict, dict, dict]:
        pa = self.player_block(gender, a, surface, day, mu)
        pb = self.player_block(gender, b, surface, day, mu)
        # head-to-head (from A's perspective)
        lo, hi = (a, b) if a < b else (b, a)
        h = self.h2h[(gender, lo, hi)]
        hs = self.h2h_s[(gender, lo, hi, surface)]
        if a == lo:
            wa, wb, ra = h[0], h[1], h[2]
            swa, swb, sra = hs[0], hs[1], hs[2]
        else:
            wa, wb, ra = h[1], h[0], -h[2]
            swa, swb, sra = hs[1], hs[0], -hs[2]
        pair = dict(
            h2h_wr=(wa - wb) / (wa + wb + 3.0), h2h_n=wa + wb, h2h_resid=ra / (wa + wb + 3.0),
            h2h_s_wr=(swa - swb) / (swa + swb + 3.0), h2h_s_n=swa + swb,
        )
        # tournament history
        ta = self.tourney[(gender, tname, a)]
        tb = self.tourney[(gender, tname, b)]
        pa["t_n"], pb["t_n"] = ta[0], tb[0]
        pa["t_wr"] = (ta[1] + 1.0) / (ta[0] + 2.0)
        pb["t_wr"] = (tb[1] + 1.0) / (tb[0] + 2.0)
        pa["t_resid"] = ta[2] / (ta[0] + 4.0)
        pb["t_resid"] = tb[2] / (tb[0] + 4.0)
        pa["t_best"], pb["t_best"] = ta[3], tb[3]
        # opponent-adjusted expected serve point probability (Barnett-Clarke style)
        pa["e_srv"] = mu + (pa["spw"] - mu) + (pb["rpw"] - (1 - mu))
        pb["e_srv"] = mu + (pb["spw"] - mu) + (pa["rpw"] - (1 - mu))
        pair["elo_p"] = p_elo(pa["elo"], pb["elo"])
        return pa, pb, pair

    def surface_profile(self, gender: str, pid: str) -> dict[str, dict]:
        """Return Overall, Hard, Clay, and Grass serve/return/Elo stats for UI display."""
        st = self.players[(gender, pid)]
        ao = st.acc_o
        mu_avg = sum(self.mu_spw(gender, s) for s in ("Hard", "Clay", "Grass")) / 3.0
        pct = lambda x: round(float(x) * 100.0, 1)
        out: dict[str, dict] = {
            "Overall": {
                "elo": round(float(st.elo_o), 1),
                "matches": int(st.n_o),
                "servePtsSample": int(round(float(ao[0]))),
                "spw": pct(self._ratio(ao[1], ao[0], mu_avg, K_SERVE)),
                "rpw": pct(self._ratio(ao[3], ao[2], 1.0 - mu_avg, K_SERVE)),
                "ace": pct(self._ratio(ao[4], ao[0], 0.06 if mu_avg > 0.6 else 0.04, K_SERVE)),
                "df": pct(self._ratio(ao[5], ao[0], 0.028, K_SERVE)),
                "firstIn": pct(self._ratio(ao[6], ao[0], 0.62, K_SERVE)),
                "firstWon": pct(self._ratio(ao[7], ao[6], 0.72 if mu_avg > 0.6 else 0.66, K_SERVE)),
                "secondWon": pct(self._ratio(ao[9], ao[8], 0.53 if mu_avg > 0.6 else 0.48, K_SERVE)),
                "bpSaved": pct(self._ratio(ao[11], ao[10], 0.62 if mu_avg > 0.6 else 0.55, 60.0)),
                "bpConv": pct(self._ratio(ao[13], ao[12], 0.38 if mu_avg > 0.6 else 0.45, 60.0)),
                "hold": pct(self._ratio(ao[15], ao[14], 0.80 if mu_avg > 0.6 else 0.66, 40.0)),
                "brk": pct(self._ratio(ao[17], ao[16], 0.20 if mu_avg > 0.6 else 0.34, 40.0)),
            }
        }
        for surf in ("Hard", "Clay", "Grass"):
            mu = self.mu_spw(gender, surf)
            rates = self._player_rates(st, surf, mu)
            out[surf] = {
                "elo": round(float(st.elo_s[surf]), 1),
                "matches": int(st.n_s[surf]),
                "servePtsSample": int(round(float(st.acc_s[surf][0]))),
                "spw": pct(rates["spw"]),
                "rpw": pct(rates["rpw"]),
                "ace": pct(rates["ace"]),
                "df": pct(rates["df"]),
                "firstIn": pct(rates["first_in"]),
                "firstWon": pct(rates["first_won"]),
                "secondWon": pct(rates["second_won"]),
                "bpSaved": pct(rates["bp_saved"]),
                "bpConv": pct(rates["bp_conv"]),
                "hold": pct(rates["hold"]),
                "brk": pct(rates["brk"]),
            }
        return out

    # -- update (after the match) ------------------------------------------------------------
    def update(self, row: dict, pw: dict, pl: dict, pair_w: dict, mu: float) -> None:
        g, surf, day = row["gender"], row["surface"], row["day"]
        w, l = row["winner_id"], row["loser_id"]
        sw, sl = self.players[(g, w)], self.players[(g, l)]
        p_w = pair_w["elo_p"]
        resid_w, resid_l = 1.0 - p_w, -(1.0 - p_w)
        mins = row.get("minutes")
        mins = float(mins) if mins == mins and mins else 95.0

        # Elo (retirements still count as a result)
        eo_w, eo_l = sw.elo_o, sl.elo_o
        es_w, es_l = sw.elo_s[surf], sl.elo_s[surf]
        exp_o = p_elo(eo_w, eo_l)
        exp_s = p_elo(es_w, es_l)
        sw.elo_o += elo_k(sw.n_o) * (1 - exp_o)
        sl.elo_o -= elo_k(sl.n_o) * (1 - exp_o)
        sw.elo_s[surf] += elo_k(sw.n_s[surf]) * (1 - exp_s)
        sl.elo_s[surf] -= elo_k(sl.n_s[surf]) * (1 - exp_s)
        sw.n_o += 1
        sl.n_o += 1
        sw.n_s[surf] += 1
        sl.n_s[surf] += 1

        # serve/return accumulators (only for matches with full stats and a finished match)
        if row["status"] == "ok" and row["has_stats"]:
            ws = dict(ace=row["w_ace"], df=row["w_df"], svpt=row["w_svpt"], in1=row["w_1stIn"], won1=row["w_1stWon"],
                      won2=row["w_2ndWon"], svgms=row["w_SvGms"], bps=row["w_bpSaved"], bpf=row["w_bpFaced"])
            ls = dict(ace=row["l_ace"], df=row["l_df"], svpt=row["l_svpt"], in1=row["l_1stIn"], won1=row["l_1stWon"],
                      won2=row["l_2ndWon"], svgms=row["l_SvGms"], bps=row["l_bpSaved"], bpf=row["l_bpFaced"])
            # opponent-adjusted observed rates
            try:
                obs_sw = (ws["won1"] + ws["won2"]) / ws["svpt"]
                obs_sl = (ls["won1"] + ls["won2"]) / ls["svpt"]
            except ZeroDivisionError:
                obs_sw = obs_sl = None
            if obs_sw is not None:
                # winner's serve vs loser's return strength; winner's return vs loser's serve strength
                adj_sw = obs_sw + (pl["rpw"] - (1 - mu))
                adj_rw = (1 - obs_sl) + (pl["spw"] - mu)
                adj_sl = obs_sl + (pw["rpw"] - (1 - mu))
                adj_rl = (1 - obs_sw) + (pw["spw"] - mu)
                vw = _acc_vec(ws, ls, adj_sw, adj_rw)
                vl = _acc_vec(ls, ws, adj_sl, adj_rl)
                if vw is not None and vl is not None:
                    for st, v in ((sw, vw), (sl, vl)):
                        ao, as_ = st.acc_o, st.acc_s[surf]
                        for i in range(NS):
                            ao[i] = ao[i] * DECAY_O + v[i]
                            as_[i] = as_[i] * DECAY_S + v[i]

        sw.recent.append((day, mins, resid_w, 1))
        sl.recent.append((day, mins, resid_l, 0))
        sw.last = sl.last = day
        for st, pid, pre in ((sw, w, "winner"), (sl, l, "loser")):
            st.info = dict(name=row[f"{pre}_name"], hand=row[f"{pre}_hand"], ht=row[f"{pre}_ht"], ioc=row[f"{pre}_ioc"],
                           rank=row[f"{pre}_rank"], pts=row[f"{pre}_rank_points"], age=row[f"{pre}_age"], day=day)

        # h2h
        lo, hi = (w, l) if w < l else (l, w)
        h = self.h2h[(g, lo, hi)]
        hs = self.h2h_s[(g, lo, hi, surf)]
        sign = 1 if w == lo else -1
        if w == lo:
            h[0] += 1
            hs[0] += 1
        else:
            h[1] += 1
            hs[1] += 1
        h[2] += sign * (1 - p_w)
        hs[2] += sign * (1 - p_w)
        # tournament history
        tn = row["tourney_name"]
        for pid, won, rd in ((w, 1, resid_w), (l, 0, resid_l)):
            t = self.tourney[(g, tn, pid)]
            t[0] += 1
            t[1] += won
            t[2] += rd
            t[3] = max(t[3], row["round_ord"] + (1 if won and row["round"] == "F" else 0))


PLAYER_KEYS = ["elo", "elo_o", "elo_s", "spw", "rpw", "ace", "df", "first_in", "first_won", "second_won", "bp_saved",
               "bp_conv", "hold", "brk", "spw_sd", "rpw_sd", "n_match", "n_surf", "n_serve", "form10", "form5",
               "win10", "min7", "min14", "n14", "rest", "t_n", "t_wr", "t_resid", "t_best", "e_srv"]
INFO_KEYS = ["rank", "pts", "age", "ht", "lefty"]


def build_features(df: pd.DataFrame, mu_cut: str = "2020-01-01", seed: int = 7) -> tuple[pd.DataFrame, FeatureBuilder]:
    """Walk matches in time order. Returns the oriented feature frame and the final builder state."""
    df = df.copy()
    df["has_stats"] = df[["w_svpt", "l_svpt", "w_1stIn", "l_1stIn", "w_SvGms", "l_SvGms", "w_bpFaced", "l_bpFaced"]].notna().all(axis=1)
    pre = df[(df["day"] < mu_cut) & df["has_stats"] & (df["status"] == "ok")]
    mu = {}
    for (g, s), grp in pre.groupby(["gender", "surface"]):
        won = (grp["w_1stWon"] + grp["w_2ndWon"] + grp["l_1stWon"] + grp["l_2ndWon"]).sum()
        pts = (grp["w_svpt"] + grp["l_svpt"]).sum()
        mu[(g, s)] = float(won / pts)
    fb = FeatureBuilder(mu)
    rng = np.random.RandomState(seed)
    flips = rng.rand(len(df)) < 0.5
    rows = []
    recs = df.to_dict("records")
    for i, r in enumerate(recs):
        g, surf = r["gender"], r["surface"]
        m = fb.mu_spw(g, surf)
        w, l = r["winner_id"], r["loser_id"]
        pw, pl, pair = fb.pair_features(g, w, l, surf, r["day"], r["tourney_name"], m)
        # info for rank/age etc. comes straight from the row (valid at match time)
        out = dict(idx=i, day=r["day"], tour=r["tour"], gender=g, surface=surf, tier=r["tier"], round_ord=r["round_ord"],
                   best_of=r["best_of"], indoor=1 if str(r.get("indoor", "")).lower().startswith(("i", "y", "1", "t")) else 0,
                   tourney=r["tourney_name"], status=r["status"], clean=r["clean"], mu=m,
                   sets_w=r["sets_w"], sets_l=r["sets_l"], games_w=r["games_w"], games_l=r["games_l"],
                   set1_w=r["set1_w"], tiebreaks=r["tiebreaks"], minutes=r["minutes"],
                   w_id=w, l_id=l, w_name=r["winner_name"], l_name=r["loser_name"])
        for k in PLAYER_KEYS:
            out[f"w_{k}"] = pw[k]
            out[f"l_{k}"] = pl[k]
        for pre_, suf in (("winner", "w"), ("loser", "l")):
            rk = r[f"{pre_}_rank"]
            pts = r[f"{pre_}_rank_points"]
            out[f"{suf}_rank"] = np.log(rk) if rk == rk and rk > 0 else np.log(400)
            out[f"{suf}_pts"] = np.log1p(pts) if pts == pts else np.log1p(50)
            out[f"{suf}_age"] = r[f"{pre_}_age"] if r[f"{pre_}_age"] == r[f"{pre_}_age"] else 25.0
            out[f"{suf}_ht"] = r[f"{pre_}_ht"] if r[f"{pre_}_ht"] == r[f"{pre_}_ht"] else (188 if g == "m" else 174)
            out[f"{suf}_lefty"] = 1.0 if r[f"{pre_}_hand"] == "L" else 0.0
        for k, v in pair.items():
            out[f"w_{k}"] = v
        out["flip"] = bool(flips[i])
        rows.append(out)
        fb.update(r, pw, pl, pair, m)
    feat = pd.DataFrame(rows)
    return orient(feat), fb


DIFF_KEYS = PLAYER_KEYS + ["rank", "pts", "age", "ht", "lefty"]
PAIR_KEYS = ["h2h_wr", "h2h_n", "h2h_resid", "h2h_s_wr", "h2h_s_n", "elo_p"]


def orient(f: pd.DataFrame) -> pd.DataFrame:
    """Randomly orient each match as A vs B so the label is balanced. Diff features = A - B."""
    sign = np.where(f["flip"], -1.0, 1.0)   # flip -> A is the loser
    o = f[["idx", "day", "tour", "gender", "surface", "tier", "round_ord", "best_of", "indoor", "tourney", "status",
           "clean", "mu", "minutes", "w_id", "l_id", "w_name", "l_name"]].copy()
    flip = f["flip"].values
    o["y"] = np.where(flip, 0, 1)
    o["A_id"] = np.where(flip, f["l_id"], f["w_id"])
    o["B_id"] = np.where(flip, f["w_id"], f["l_id"])
    o["A_name"] = np.where(flip, f["l_name"], f["w_name"])
    o["B_name"] = np.where(flip, f["w_name"], f["l_name"])
    for k in DIFF_KEYS:
        o[f"d_{k}"] = (f[f"w_{k}"] - f[f"l_{k}"]) * sign
    for k in ["h2h_wr", "h2h_resid", "h2h_s_wr"]:
        o[k] = f[f"w_{k}"] * sign
    o["h2h_n"] = f["w_h2h_n"]
    o["h2h_s_n"] = f["w_h2h_s_n"]
    o["elo_p"] = np.where(flip, 1 - f["w_elo_p"], f["w_elo_p"])
    # serve-point expectations in A/B orientation
    o["eA"] = np.where(flip, f["l_e_srv"], f["w_e_srv"])
    o["eB"] = np.where(flip, f["w_e_srv"], f["l_e_srv"])
    o["e_sum"] = o["eA"] + o["eB"]
    # symmetric context
    o["spw_sum"] = f["w_spw"] + f["l_spw"]
    o["hold_sum"] = f["w_hold"] + f["l_hold"]
    o["rpw_sum"] = f["w_rpw"] + f["l_rpw"]
    o["ace_sum"] = f["w_ace"] + f["l_ace"]
    o["n_serve_min"] = np.minimum(f["w_n_serve"], f["l_n_serve"])
    o["t_n_sum"] = f["w_t_n"] + f["l_t_n"]
    # result in A/B orientation
    sw, sl = f["sets_w"].values, f["sets_l"].values
    o["sets_A"] = np.where(flip, sl, sw)
    o["sets_B"] = np.where(flip, sw, sl)
    o["games_A"] = np.where(flip, f["games_l"], f["games_w"])
    o["games_B"] = np.where(flip, f["games_w"], f["games_l"])
    o["total_games"] = f["games_w"] + f["games_l"]
    o["total_sets"] = f["sets_w"] + f["sets_l"]
    o["both_win_set"] = (f["sets_l"] >= 1).astype(float).where(f["clean"])
    s1w = f["set1_w"]
    o["A_wins_set1"] = np.where(flip, 1 - s1w, s1w)
    return o.reset_index(drop=True)


FEATURE_GROUPS = {
    "elo": ["d_elo", "d_elo_o", "d_elo_s", "elo_p"],
    "rank": ["d_rank", "d_pts"],
    "serve_return": ["d_spw", "d_rpw", "d_spw_sd", "d_rpw_sd", "d_e_srv", "d_n_serve", "eA", "eB"],
    "serve_detail": ["d_ace", "d_df", "d_first_in", "d_first_won", "d_second_won"],
    "pressure": ["d_bp_saved", "d_bp_conv", "d_hold", "d_brk"],
    "form": ["d_form10", "d_form5", "d_win10"],
    "fatigue": ["d_min7", "d_min14", "d_n14", "d_rest"],
    "h2h": ["h2h_wr", "h2h_resid", "h2h_s_wr", "h2h_n", "h2h_s_n"],
    "tourney_history": ["d_t_n", "d_t_wr", "d_t_resid", "d_t_best"],
    "profile": ["d_age", "d_ht", "d_lefty", "d_n_match", "d_n_surf"],
    "context": ["surface_code", "tier", "best_of", "indoor", "gender_w", "round_ord"],
}


def add_context_cols(o: pd.DataFrame) -> pd.DataFrame:
    o = o.copy()
    o["surface_code"] = o["surface"].map({"Hard": 0, "Clay": 1, "Grass": 2})
    o["gender_w"] = (o["gender"] == "w").astype(int)
    return o


# ---------------------------------------------------------------------------------------------
# Markov point model
# ---------------------------------------------------------------------------------------------

def game_win(p: float) -> float:
    q = 1 - p
    return p ** 4 * (1 + 4 * q + 10 * q * q) + 20 * p ** 3 * q ** 3 * (p * p / (p * p + q * q))


def tb_win(ps: float, pr: float) -> float:
    """P(first server wins a 7-pt tiebreak). ps = wins own serve pt; pr = wins when opponent serves."""
    # state (a,b) points of first server / other; serve order: 0: first, then pairs B,B,A,A,...
    memo = {}

    def server_first(n: int) -> bool:
        return ((n + 1) // 2) % 2 == 0

    def f(a: int, b: int) -> float:
        if a >= 7 and a - b >= 2:
            return 1.0
        if b >= 7 and b - a >= 2:
            return 0.0
        if a == 6 and b == 6:
            x, y = ps, pr
            return x * y / (x * y + (1 - x) * (1 - y))
        key = (a, b)
        if key in memo:
            return memo[key]
        p = ps if server_first(a + b) else pr
        v = p * f(a + 1, b) + (1 - p) * f(a, b + 1)
        memo[key] = v
        return v

    return f(0, 0)


def set_dist(pA: float, pB: float, first_is_A: bool) -> list[tuple[int, int, bool, float]]:
    """Distribution of a set: list of (gamesA, gamesB, next_first_is_A, prob)."""
    hA, hB = game_win(pA), game_win(pB)
    tbA = tb_win(pA, 1 - pB)           # A serves first in the tiebreak
    tbB = 1 - tb_win(pB, 1 - pA)       # B serves first -> A's win prob
    memo = {}

    def f(a: int, b: int, a_serves: bool) -> dict:
        key = (a, b, a_serves)
        if key in memo:
            return memo[key]
        res: dict = {}
        if (a >= 6 and a - b >= 2) or (b >= 6 and b - a >= 2) or (a == 7 and b == 5) or (b == 7 and a == 5):
            res[(a, b)] = 1.0
        elif a == 6 and b == 6:
            pa_tb = tbA if first_is_A else tbB
            res[(7, 6)] = pa_tb
            res[(6, 7)] = 1 - pa_tb
        else:
            pa = hA if a_serves else 1 - hB
            for (k, v) in f(a + 1, b, not a_serves).items():
                res[k] = res.get(k, 0.0) + pa * v
            for (k, v) in f(a, b + 1, not a_serves).items():
                res[k] = res.get(k, 0.0) + (1 - pa) * v
        memo[key] = res
        return res

    out = []
    for (a, b), pr in f(0, 0, first_is_A).items():
        n = a + b
        next_first_a = first_is_A if n % 2 == 0 else (not first_is_A)
        out.append((a, b, next_first_a, pr))
    return out


GMAX = 80


def match_dist(pA: float, pB: float, best_of: int) -> dict:
    """Exact match distribution averaged over who serves first."""
    need = best_of // 2 + 1
    result = {"final": defaultdict(float), "games": np.zeros(GMAX), "set1": 0.0}
    for first_is_A in (True, False):
        sd = {fa: set_dist(pA, pB, fa) for fa in (True, False)}
        # state (sa, sb, first_is_A) -> vector over total games
        cur = {(0, 0, first_is_A): np.eye(1, GMAX, 0)[0] * 0.5}
        # iterate by sets played
        for _ in range(best_of):
            nxt: dict = {}
            for (sa, sb, fa), vec in cur.items():
                if sa == need or sb == need:
                    result["final"][(sa, sb)] += vec.sum()
                    result["games"] += vec
                    continue
                for (a, b, nfa, pr) in sd[fa]:
                    key = (sa + (1 if a > b else 0), sb + (1 if b > a else 0), nfa)
                    sh = np.roll(vec, a + b) * pr
                    if key in nxt:
                        nxt[key] += sh
                    else:
                        nxt[key] = sh
                    if sa == 0 and sb == 0:
                        if a > b:
                            result["set1"] += vec.sum() * pr
            cur = nxt
        for (sa, sb, fa), vec in cur.items():
            result["final"][(sa, sb)] += vec.sum()
            result["games"] += vec
    return result


class MarkovGrid:
    """Pre-computed (pA, pB) -> outcome distribution grid with bilinear interpolation."""

    LO, HI, STEP = 0.35, 0.85, 0.01

    def __init__(self, best_of: int):
        self.best_of = best_of
        self.ps = np.round(np.arange(self.LO, self.HI + 1e-9, self.STEP), 4)
        need = best_of // 2 + 1
        self.finals = [(need, k) for k in range(need)] + [(k, need) for k in range(need)]
        n = len(self.ps)
        self.K = 1 + len(self.finals) + 1 + GMAX
        self.tab = np.zeros((n, n, self.K))
        for i, pa in enumerate(self.ps):
            for j, pb in enumerate(self.ps):
                d = match_dist(float(pa), float(pb), best_of)
                v = np.zeros(self.K)
                v[0] = sum(p for (sa, sb), p in d["final"].items() if sa > sb)
                for t, fk in enumerate(self.finals):
                    v[1 + t] = d["final"].get(fk, 0.0)
                v[1 + len(self.finals)] = d["set1"]
                v[2 + len(self.finals):] = d["games"]
                self.tab[i, j] = v

    def interp(self, pa: np.ndarray, pb: np.ndarray) -> np.ndarray:
        pa = np.clip(pa, self.LO, self.HI - 1e-6)
        pb = np.clip(pb, self.LO, self.HI - 1e-6)
        fi = (pa - self.LO) / self.STEP
        fj = (pb - self.LO) / self.STEP
        i0, j0 = fi.astype(int), fj.astype(int)
        ti, tj = (fi - i0)[:, None], (fj - j0)[:, None]
        t = self.tab
        return ((1 - ti) * (1 - tj) * t[i0, j0] + ti * (1 - tj) * t[i0 + 1, j0] +
                (1 - ti) * tj * t[i0, j0 + 1] + ti * tj * t[i0 + 1, j0 + 1])

    def solve(self, eA: np.ndarray, eB: np.ndarray, target: np.ndarray, shift: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
        """Find delta so P(A wins) == target, keeping the serve-strength sum fixed.
        pA' = eA + shift + d ; pB' = eB + shift - d."""
        lo = np.full(len(eA), -0.25)
        hi = np.full(len(eA), 0.25)
        for _ in range(22):
            mid = (lo + hi) / 2
            w = self.interp(eA + shift + mid, eB + shift - mid)[:, 0]
            up = w < target
            lo = np.where(up, mid, lo)
            hi = np.where(up, hi, mid)
        d = (lo + hi) / 2
        return eA + shift + d, eB + shift - d

    # -- day-form mixture -------------------------------------------------------------------
    # Real matches are not iid points: players have good/bad days (relative form) and conditions shift
    # both players' serve level together. Integrating over those random effects makes straight sets
    # and lopsided scores more common than a pure Markov chain for the same win probability.
    @staticmethod
    def _gh(n: int):
        x, w = np.polynomial.hermite_e.hermegauss(n)
        return x, w / w.sum()

    def interp_mix(self, pa, pb, sig_rel: float, sig_tot: float, n_rel: int = 5, n_tot: int = 3) -> np.ndarray:
        xr, wr = self._gh(n_rel)
        xt, wt = self._gh(n_tot) if sig_tot > 0 else (np.array([0.0]), np.array([1.0]))
        acc = 0.0
        for z, w1 in zip(xr if sig_rel > 0 else [0.0], wr if sig_rel > 0 else [1.0]):
            for u, w2 in zip(xt, wt):
                acc = acc + w1 * w2 * self.interp(pa + z * sig_rel + u * sig_tot, pb - z * sig_rel + u * sig_tot)
        return acc

    def solve_mix(self, eA, eB, target, shift=0.0, sig_rel=0.0, sig_tot=0.0):
        """Center delta such that the form-mixed P(A wins) equals `target`."""
        xr, wr = self._gh(5)
        lo = np.full(len(eA), -0.25)
        hi = np.full(len(eA), 0.25)
        for _ in range(20):
            mid = (lo + hi) / 2
            w = 0.0
            for z, w1 in zip(xr if sig_rel > 0 else [0.0], wr if sig_rel > 0 else [1.0]):
                w = w + w1 * self.interp(eA + shift + mid + z * sig_rel, eB + shift - mid - z * sig_rel)[:, 0]
            up = w < target
            lo = np.where(up, mid, lo)
            hi = np.where(up, hi, mid)
        d = (lo + hi) / 2
        return eA + shift + d, eB + shift - d

    def summarize_vec(self, v: np.ndarray) -> dict:
        nf = len(self.finals)
        games = v[:, 2 + nf:]
        ks = np.arange(GMAX)
        need = self.best_of // 2 + 1
        fin = {fk: v[:, 1 + t] for t, fk in enumerate(self.finals)}
        return dict(p_win=v[:, 0], p_set1=v[:, 1 + nf], finals=fin,
                    p_both_win_set=1 - fin[(need, 0)] - fin[(0, need)],
                    p_a_wins_set=1 - fin[(0, need)], p_b_wins_set=1 - fin[(need, 0)],
                    e_sets=sum((sa + sb) * p for (sa, sb), p in fin.items()),
                    e_games=(games * ks).sum(1), games_pmf=games)

    def summarize(self, pa: np.ndarray, pb: np.ndarray, sig_rel: float = 0.0, sig_tot: float = 0.0) -> dict:
        return self.summarize_vec(self.interp_mix(pa, pb, sig_rel, sig_tot) if (sig_rel or sig_tot) else self.interp(pa, pb))


def load_grid(best_of: int, art_dir: Path | None = None) -> MarkovGrid:
    """Load precomputed markov_bo{best_of}.npy from art_dir or compute and cache it."""
    dest_dir = art_dir or (Path(__file__).parent / "artifacts")
    dest_dir.mkdir(parents=True, exist_ok=True)
    fn = dest_dir / f"markov_bo{best_of}.npy"
    if fn.exists():
        g = MarkovGrid.__new__(MarkovGrid)
        g.best_of = best_of
        g.ps = np.round(np.arange(MarkovGrid.LO, MarkovGrid.HI + 1e-9, MarkovGrid.STEP), 4)
        need = best_of // 2 + 1
        g.finals = [(need, k) for k in range(need)] + [(k, need) for k in range(need)]
        g.K = 1 + len(g.finals) + 1 + GMAX
        g.tab = np.load(fn)
        return g
    g = MarkovGrid(best_of)
    np.save(fn, g.tab)
    return g

