"""Tune the Markov point model's random-effect widths on 2022 validation, report on 2023+ test.

Uses the cached oriented feature frame (artifacts/tennis_features.pkl) so it runs in ~2-3 minutes.
Writes artifacts/markov_params.json (sig_rel, sig_tot, shifts, blend weights) used by predict_tennis.py.
"""
from __future__ import annotations

import itertools
import json
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import log_loss, mean_absolute_error

warnings.filterwarnings("ignore")
from research_tennis import ALL_FEATS, SUM_FEATS, fit_clf, fit_reg, sym_predict   # noqa: E402
from tennis_engine import GMAX, MarkovGrid, add_context_cols, build_features, load_matches   # noqa: E402

ART = Path(__file__).parent / "artifacts"
FEAT_PKL = ART / "tennis_features.pkl"


def load_grid(bo: int) -> MarkovGrid:
    g = MarkovGrid.__new__(MarkovGrid)
    g.best_of = bo
    g.ps = np.round(np.arange(MarkovGrid.LO, MarkovGrid.HI + 1e-9, MarkovGrid.STEP), 4)
    need = bo // 2 + 1
    g.finals = [(need, k) for k in range(need)] + [(k, need) for k in range(need)]
    g.K = 1 + len(g.finals) + 1 + GMAX
    fn = ART / f"markov_bo{bo}.npy"
    if fn.exists():
        g.tab = np.load(fn)
    else:
        g = MarkovGrid(bo)
        np.save(fn, g.tab)
    return g


def get_features() -> pd.DataFrame:
    if FEAT_PKL.exists():
        return pd.read_pickle(FEAT_PKL)
    feat, _ = build_features(load_matches(2010))
    feat = add_context_cols(feat)
    feat.to_pickle(FEAT_PKL)
    return feat


def mk_predict(grids, frame, ptarget, sig_rel, sig_tot, shifts):
    out = dict(both=np.zeros(len(frame)), games=np.zeros(len(frame)), set1=np.zeros(len(frame)),
               e_sets=np.zeros(len(frame)), pmf=np.zeros((len(frame), GMAX)))
    for bo in (3, 5):
        for gen in ("m", "w"):
            mk = ((frame["best_of"] == bo) & (frame["gender"] == gen)).values
            if not mk.any():
                continue
            gr = grids[bo]
            sh = shifts.get((bo, gen), 0.0)
            pa, pb = gr.solve_mix(frame["eA"].values[mk], frame["eB"].values[mk], ptarget[mk], sh, sig_rel, sig_tot)
            s = gr.summarize(pa, pb, sig_rel, sig_tot)
            out["both"][mk] = s["p_both_win_set"]
            out["games"][mk] = s["e_games"]
            out["set1"][mk] = s["p_set1"]
            out["e_sets"][mk] = s["e_sets"]
            out["pmf"][mk] = s["games_pmf"]
    return out


def calibrate_shifts(grids, frame, ptarget, sig_rel, sig_tot):
    shifts = {}
    for bo in (3, 5):
        for gen in ("m", "w"):
            mk = ((frame["best_of"] == bo) & (frame["gender"] == gen)).values
            if mk.sum() < 200:
                continue
            gr = grids[bo]
            tgt = frame.loc[mk, "total_games"].mean()
            lo, hi = -0.12, 0.12
            for _ in range(12):
                mid = (lo + hi) / 2
                pa, pb = gr.solve_mix(frame["eA"].values[mk], frame["eB"].values[mk], ptarget[mk], mid, sig_rel, sig_tot)
                eg = gr.summarize(pa, pb, sig_rel, sig_tot)["e_games"].mean()
                lo, hi = (mid, hi) if eg < tgt else (lo, mid)
            shifts[(bo, gen)] = (lo + hi) / 2
    return shifts


def score(frame, out):
    yb = frame["both_win_set"].values
    ll_b = log_loss(yb, out["both"].clip(0.02, 0.98))
    mae = mean_absolute_error(frame["total_games"], out["games"])
    lls = []
    for bo, lines in ((3, [20.5, 21.5, 22.5, 23.5]), (5, [35.5, 37.5, 39.5])):
        mk = (frame["best_of"] == bo).values
        for ln in lines:
            over = (frame["total_games"].values[mk] > ln).astype(int)
            pm = out["pmf"][mk][:, int(ln + 0.5):].sum(1)
            lls.append(log_loss(over, pm.clip(0.02, 0.98)) - log_loss(over, np.full(len(over), over.mean())))
    return ll_b, mae, float(np.mean(lls))


def main() -> None:
    t0 = time.time()
    feat = get_features()
    year = feat["day"].dt.year
    tr, va, te = feat[(year >= 2013) & (year <= 2021)], feat[year == 2022], feat[year >= 2023]
    full = fit_clf(tr[ALL_FEATS], tr["y"], va[ALL_FEATS], va["y"])

    def pw(frame):
        return np.clip(sym_predict(full, frame, ALL_FEATS), 0.03, 0.97)

    sets = lambda d: d[d["clean"] & d["total_games"].notna()].copy()
    s_tr, s_va, s_te = sets(tr), sets(va), sets(te)
    grids = {bo: load_grid(bo) for bo in (3, 5)}
    p_va, p_te = pw(s_va), pw(s_te)
    print(f"setup {time.time()-t0:.0f}s | val sets {len(s_va)} test sets {len(s_te)}", flush=True)

    best = None
    for sr, st in itertools.product([0.0, 0.03, 0.05, 0.07, 0.09], [0.0, 0.02, 0.035]):
        shifts = calibrate_shifts(grids, s_va, p_va, sr, st)
        out = mk_predict(grids, s_va, p_va, sr, st, shifts)
        ll_b, mae, ou = score(s_va, out)
        crit = ll_b + ou
        print(f"  sig_rel={sr:.2f} sig_tot={st:.3f} | both-ll={ll_b:.4f} games-MAE={mae:.3f} OU-vs-base={ou:+.4f} "
              f"| meanBoth={out['both'].mean():.3f} (actual {s_va['both_win_set'].mean():.3f}) "
              f"shifts={ {k: round(v, 3) for k, v in shifts.items()} }", flush=True)
        if best is None or crit < best[0]:
            best = (crit, sr, st, shifts)
    _, sr, st, shifts = best
    print("BEST:", sr, st, shifts, flush=True)

    # --- direct models + final evaluation on test --------------------------------------------
    F = ALL_FEATS + SUM_FEATS
    both_m = fit_clf(s_tr[F], s_tr["both_win_set"], s_va[F], s_va["both_win_set"])
    games_m = fit_reg(s_tr[F], s_tr["total_games"], s_va[F], s_va["total_games"])
    sd = {bo: float(np.std(s_va.loc[s_va["best_of"] == bo, "total_games"] - games_m.predict(s_va.loc[s_va["best_of"] == bo, F])))
          for bo in (3, 5)}
    out_va = mk_predict(grids, s_va, p_va, sr, st, shifts)
    # blend weights on validation
    bd_va = both_m.predict_proba(s_va[F])[:, 1]
    wb = min(((w, log_loss(s_va["both_win_set"], (w * out_va["both"] + (1 - w) * bd_va).clip(0.02, 0.98)))
              for w in np.linspace(0, 1, 11)), key=lambda t: t[1])[0]
    out = mk_predict(grids, s_te, p_te, sr, st, shifts)
    bd = both_m.predict_proba(s_te[F])[:, 1]
    gd = games_m.predict(s_te[F])
    yb = s_te["both_win_set"].values
    yg = s_te["total_games"].values
    res = dict(sig_rel=sr, sig_tot=st, blend_w_markov_both=float(wb),
               both_win_set=dict(base=log_loss(yb, np.full(len(yb), s_tr["both_win_set"].mean())),
                                 direct=log_loss(yb, bd.clip(.02, .98)), markov=log_loss(yb, out["both"].clip(.02, .98)),
                                 blend=log_loss(yb, (wb * out["both"] + (1 - wb) * bd).clip(.02, .98)),
                                 actual=float(yb.mean()), markov_mean=float(out["both"].mean())),
               total_games=dict(base_mae=mean_absolute_error(yg, np.full(len(yg), s_tr["total_games"].mean())),
                                direct_mae=mean_absolute_error(yg, gd), markov_mae=mean_absolute_error(yg, out["games"]),
                                blend_mae=mean_absolute_error(yg, 0.5 * gd + 0.5 * out["games"]),
                                actual_mean=float(yg.mean()), markov_mean=float(out["games"].mean())))
    ou = {}
    for bo, lines in ((3, [19.5, 20.5, 21.5, 22.5, 23.5, 24.5]), (5, [33.5, 35.5, 37.5, 39.5, 41.5])):
        mk = (s_te["best_of"] == bo).values
        for ln in lines:
            over = (yg[mk] > ln).astype(int)
            pm = out["pmf"][mk][:, int(ln + 0.5):].sum(1)
            pdir = 1 - norm.cdf((ln - gd[mk]) / sd[bo])
            pbl = 0.5 * pm + 0.5 * pdir
            base = log_loss(over, np.full(len(over), over.mean()))
            ou[f"bo{bo}_{ln}"] = dict(over_rate=float(over.mean()), base=base, markov=log_loss(over, pm.clip(.02, .98)),
                                      direct=log_loss(over, pdir.clip(.02, .98)), blend=log_loss(over, pbl.clip(.02, .98)))
    res["over_under"] = ou
    # P(A wins set 1) and reliability of both-win-set
    y1 = s_te["A_wins_set1"].astype(int).values
    res["set1"] = dict(markov=log_loss(y1, out["set1"].clip(.02, .98)), match_prob=log_loss(y1, p_te.clip(.02, .98)))
    rel = pd.DataFrame({"p": (wb * out["both"] + (1 - wb) * bd), "y": yb})
    rel["b"] = pd.cut(rel["p"], [0, .2, .3, .4, .5, .6, 1])
    res["both_reliability"] = rel.groupby("b", observed=True).agg(n=("y", "size"), pred=("p", "mean"), actual=("y", "mean")).round(3).reset_index().astype({"b": str}).to_dict("records")
    (ART / "markov_params.json").write_text(json.dumps(
        dict(sig_rel=sr, sig_tot=st, shifts={f"{k[0]}_{k[1]}": v for k, v in shifts.items()}, blend_w_markov_both=float(wb),
             games_sd={str(k): v for k, v in sd.items()}), indent=1))
    (ART / "tune_report.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))
    print(f"done {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
