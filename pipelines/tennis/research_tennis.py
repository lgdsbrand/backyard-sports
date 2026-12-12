"""Research: which tennis stats actually matter, and how good are the 5 target models?

Walk-forward split (no leakage - all features are pre-match):
  warm-up 2010-2012 | train 2013-2021 | validation 2022 | test 2023-today
Reports to artifacts/research_report.json and prints a markdown summary.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import log_loss, brier_score_loss, mean_absolute_error

from tennis_engine import (FEATURE_GROUPS, GMAX, MarkovGrid, add_context_cols, build_features, load_matches)

ART = Path(__file__).parent / "artifacts"
ART.mkdir(exist_ok=True)

ALL_FEATS = [c for g in FEATURE_GROUPS.values() for c in g]
SUM_FEATS = ["e_sum", "spw_sum", "hold_sum", "rpw_sum", "ace_sum", "n_serve_min", "t_n_sum"]

PARAMS = dict(n_estimators=900, learning_rate=0.02, num_leaves=15, min_child_samples=120, subsample=0.8,
              subsample_freq=1, colsample_bytree=0.7, reg_lambda=5.0, verbose=-1, n_jobs=2)


def fit_clf(Xtr, ytr, Xva, yva):
    m = lgb.LGBMClassifier(**PARAMS)
    m.fit(Xtr, ytr, eval_set=[(Xva, yva)], callbacks=[lgb.early_stopping(80, verbose=False)])
    return m


def fit_reg(Xtr, ytr, Xva, yva):
    m = lgb.LGBMRegressor(**{**PARAMS, "objective": "regression"})
    m.fit(Xtr, ytr, eval_set=[(Xva, yva)], callbacks=[lgb.early_stopping(80, verbose=False)])
    return m


def sym_predict(model, X: pd.DataFrame, feats: list[str], swap_cols: dict[str, str] | None = None) -> np.ndarray:
    """Average prediction over both A/B orientations (negate diff features, swap eA/eB)."""
    p1 = model.predict_proba(X[feats])[:, 1]
    Xf = X[feats].copy()
    for c in feats:
        if c.startswith("d_") or c in ("h2h_wr", "h2h_resid", "h2h_s_wr"):
            Xf[c] = -Xf[c]
    if "eA" in feats:
        Xf["eA"], Xf["eB"] = X["eB"].values, X["eA"].values
    if "elo_p" in feats:
        Xf["elo_p"] = 1 - X["elo_p"].values
    p2 = 1 - model.predict_proba(Xf)[:, 1]
    return (p1 + p2) / 2


def main() -> None:
    t0 = time.time()
    df = load_matches(2010)
    feat, fb = build_features(df)
    feat = add_context_cols(feat)
    print(f"features built: {feat.shape} in {time.time()-t0:.0f}s", flush=True)

    year = feat["day"].dt.year
    tr = feat[(year >= 2013) & (year <= 2021)]
    va = feat[year == 2022]
    te = feat[year >= 2023]
    print(f"train {len(tr)} | valid {len(va)} | test {len(te)}", flush=True)
    report: dict = {"n_train": len(tr), "n_valid": len(va), "n_test": len(te)}

    # ---------------- 1. WINNER MODEL -------------------------------------------------------
    base = {
        "coin": log_loss(te["y"], np.full(len(te), 0.5)),
        "rank_only": None, "elo_only": log_loss(te["y"], te["elo_p"].clip(0.01, 0.99)),
    }
    m_rank = fit_clf(tr[["d_rank", "d_pts"]], tr["y"], va[["d_rank", "d_pts"]], va["y"])
    base["rank_only"] = log_loss(te["y"], m_rank.predict_proba(te[["d_rank", "d_pts"]])[:, 1])
    acc = lambda p, y: float(((p > 0.5) == (y == 1)).mean())
    base["elo_acc"] = acc(te["elo_p"], te["y"])
    base["rank_acc"] = acc(m_rank.predict_proba(te[["d_rank", "d_pts"]])[:, 1], te["y"])

    full = fit_clf(tr[ALL_FEATS], tr["y"], va[ALL_FEATS], va["y"])
    p_va_raw = sym_predict(full, va, ALL_FEATS)
    p_te_raw = sym_predict(full, te, ALL_FEATS)
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0.01, y_max=0.99).fit(p_va_raw, va["y"])
    p_te = np.clip(iso.predict(p_te_raw), 0.02, 0.98)
    p_te = 0.5 * p_te + 0.5 * p_te_raw   # iso is step-like; blend keeps it smooth
    win = dict(logloss=log_loss(te["y"], p_te), brier=brier_score_loss(te["y"], p_te), acc=acc(p_te, te["y"]),
               best_iter=int(full.best_iteration_ or PARAMS["n_estimators"]), baselines=base)
    for t in ("atp", "chall", "wta"):
        mk = (te["tour"] == t).values
        win[f"{t}_acc"] = acc(p_te[mk], te["y"][mk])
        win[f"{t}_logloss"] = log_loss(te["y"][mk], p_te[mk])
    # reliability buckets
    bins = pd.cut(p_te, [0, .3, .4, .5, .6, .7, .8, .9, 1.0])
    win["reliability"] = (pd.DataFrame({"b": bins, "p": p_te, "y": te["y"].values}).groupby("b", observed=True)
                          .agg(n=("y", "size"), pred=("p", "mean"), actual=("y", "mean")).round(4).reset_index()
                          .astype({"b": str}).to_dict("records"))
    report["winner"] = win
    print(f"WINNER  logloss={win['logloss']:.4f} acc={win['acc']:.4f} | elo-only ll={base['elo_only']:.4f} "
          f"acc={base['elo_acc']:.4f} | rank-only ll={base['rank_only']:.4f} acc={base['rank_acc']:.4f}", flush=True)

    # ---------------- 2. WHAT MATTERS: ablation + permutation --------------------------------
    ab = {}
    for g, cols in FEATURE_GROUPS.items():
        keep = [c for c in ALL_FEATS if c not in cols]
        m = fit_clf(tr[keep], tr["y"], va[keep], va["y"])
        p = sym_predict(m, te, keep)
        only = fit_clf(tr[cols], tr["y"], va[cols], va["y"])
        po = sym_predict(only, te, cols)
        ab[g] = dict(drop_logloss=log_loss(te["y"], p), delta_if_removed=log_loss(te["y"], p) - log_loss(te["y"], p_te_raw),
                     only_logloss=log_loss(te["y"], po), only_acc=acc(po, te["y"]))
        print(f"  group {g:16s} removed Δll={ab[g]['delta_if_removed']:+.5f} | alone ll={ab[g]['only_logloss']:.4f}", flush=True)
    report["winner_group_ablation"] = ab

    rng = np.random.RandomState(0)
    samp = te.sample(min(14000, len(te)), random_state=1)
    ref = log_loss(samp["y"], sym_predict(full, samp, ALL_FEATS))
    perm = {}
    for c in ALL_FEATS:
        Xp = samp.copy()
        Xp[c] = rng.permutation(Xp[c].values)
        perm[c] = log_loss(samp["y"], sym_predict(full, Xp, ALL_FEATS)) - ref
    report["winner_permutation_importance"] = dict(sorted(perm.items(), key=lambda kv: -kv[1]))
    gain = dict(zip(ALL_FEATS, full.booster_.feature_importance("gain")))
    tot = sum(gain.values())
    report["winner_gain_share"] = dict(sorted({k: v / tot for k, v in gain.items()}.items(), key=lambda kv: -kv[1]))

    # ---------------- 3. SETS / GAMES -------------------------------------------------------
    sets_te = te[te["clean"] & te["total_games"].notna()].copy()
    sets_tr = tr[tr["clean"] & tr["total_games"].notna()]
    sets_va = va[va["clean"] & va["total_games"].notna()].copy()
    feats_sg = ALL_FEATS + SUM_FEATS

    # direct models (benchmark)
    both_m = fit_clf(sets_tr[feats_sg], sets_tr["both_win_set"], sets_va[feats_sg], sets_va["both_win_set"])
    p_both_direct = both_m.predict_proba(sets_te[feats_sg])[:, 1]
    games_m = fit_reg(sets_tr[feats_sg], sets_tr["total_games"], sets_va[feats_sg], sets_va["total_games"])
    g_direct = games_m.predict(sets_te[feats_sg])
    set1_m = fit_clf(sets_tr[ALL_FEATS], sets_tr["A_wins_set1"].astype(int), sets_va[ALL_FEATS], sets_va["A_wins_set1"].astype(int))
    set1_direct = set1_m.predict_proba(sets_te[ALL_FEATS])[:, 1]

    # markov model (grid cached)
    grids = {}
    for bo in (3, 5):
        fn = ART / f"markov_bo{bo}.npy"
        t1 = time.time()
        g = MarkovGrid.__new__(MarkovGrid)
        g.best_of = bo
        g.ps = np.round(np.arange(MarkovGrid.LO, MarkovGrid.HI + 1e-9, MarkovGrid.STEP), 4)
        need = bo // 2 + 1
        g.finals = [(need, k) for k in range(need)] + [(k, need) for k in range(need)]
        g.K = 1 + len(g.finals) + 1 + GMAX
        if fn.exists():
            g.tab = np.load(fn)
        else:
            g = MarkovGrid(bo)
            np.save(fn, g.tab)
        grids[bo] = g
        print(f"  markov grid bo{bo} ready ({time.time()-t1:.0f}s)", flush=True)

    # calibrated winner prob for these matches
    p_win_sets = np.clip(0.5 * np.clip(iso.predict(sym_predict(full, sets_te, ALL_FEATS)), 0.02, 0.98)
                         + 0.5 * sym_predict(full, sets_te, ALL_FEATS), 0.03, 0.97)
    p_win_va = np.clip(0.5 * np.clip(iso.predict(sym_predict(full, sets_va, ALL_FEATS)), 0.02, 0.98)
                       + 0.5 * sym_predict(full, sets_va, ALL_FEATS), 0.03, 0.97)

    def markov_predict(frame, ptarget, shifts):
        out = {k: np.zeros(len(frame)) for k in ("both", "games", "set1", "e_sets")}
        pmf = np.zeros((len(frame), GMAX))
        for bo in (3, 5):
            for gen in ("m", "w"):
                mk = ((frame["best_of"] == bo) & (frame["gender"] == gen)).values
                if not mk.any():
                    continue
                gr = grids[bo]
                pa, pb = gr.solve(frame["eA"].values[mk], frame["eB"].values[mk], ptarget[mk], shifts.get((bo, gen), 0.0))
                s = gr.summarize(pa, pb)
                out["both"][mk] = s["p_both_win_set"]
                out["games"][mk] = s["e_games"]
                out["set1"][mk] = s["p_set1"]
                out["e_sets"][mk] = s["e_sets"]
                pmf[mk] = s["games_pmf"]
        return out, pmf

    # calibrate serve-strength shift per (best_of, gender) so mean predicted games matches validation reality
    shifts = {}
    for bo in (3, 5):
        for gen in ("m", "w"):
            mk = ((sets_va["best_of"] == bo) & (sets_va["gender"] == gen)).values
            if mk.sum() < 200:
                continue
            gr = grids[bo]
            tgt = sets_va.loc[mk, "total_games"].mean()
            lo, hi = -0.10, 0.10
            for _ in range(14):
                mid = (lo + hi) / 2
                pa, pb = gr.solve(sets_va["eA"].values[mk], sets_va["eB"].values[mk], p_win_va[mk], mid)
                eg = gr.summarize(pa, pb)["e_games"].mean()
                if eg < tgt:
                    lo = mid
                else:
                    hi = mid
            shifts[(bo, gen)] = (lo + hi) / 2
    report["markov_shifts"] = {f"bo{k[0]}_{k[1]}": round(v, 4) for k, v in shifts.items()}
    print("  calibrated serve shifts:", report["markov_shifts"], flush=True)

    mk_out, mk_pmf = markov_predict(sets_te, p_win_sets, shifts)

    y_both = sets_te["both_win_set"].values
    y_games = sets_te["total_games"].values
    y_set1 = sets_te["A_wins_set1"].astype(int).values
    ks = np.arange(GMAX)
    sets_res = dict(n=len(sets_te))
    sets_res["both_win_set"] = dict(
        base_rate_ll=log_loss(y_both, np.full(len(y_both), sets_tr["both_win_set"].mean())),
        direct_ll=log_loss(y_both, p_both_direct.clip(0.02, 0.98)),
        markov_ll=log_loss(y_both, mk_out["both"].clip(0.02, 0.98)),
        blend_ll=log_loss(y_both, (0.5 * p_both_direct + 0.5 * mk_out["both"]).clip(0.02, 0.98)),
        actual_rate=float(y_both.mean()), markov_mean=float(mk_out["both"].mean()), direct_mean=float(p_both_direct.mean()))
    sets_res["total_games"] = dict(
        mean_baseline_mae=float(mean_absolute_error(y_games, np.full(len(y_games), sets_tr["total_games"].mean()))),
        direct_mae=float(mean_absolute_error(y_games, g_direct)), markov_mae=float(mean_absolute_error(y_games, mk_out["games"])),
        blend_mae=float(mean_absolute_error(y_games, 0.5 * g_direct + 0.5 * mk_out["games"])),
        actual_mean=float(y_games.mean()), markov_mean=float(mk_out["games"].mean()), direct_mean=float(g_direct.mean()))
    sets_res["set1_winner"] = dict(
        direct_ll=log_loss(y_set1, set1_direct.clip(0.02, 0.98)), markov_ll=log_loss(y_set1, mk_out["set1"].clip(0.02, 0.98)),
        match_prob_ll=log_loss(y_set1, p_win_sets.clip(0.02, 0.98)))
    # over/under at lines around the median, by best_of
    ou = {}
    for bo, lines in ((3, [19.5, 20.5, 21.5, 22.5, 23.5, 24.5]), (5, [33.5, 35.5, 37.5, 39.5, 41.5])):
        mk = (sets_te["best_of"] == bo).values
        if not mk.any():
            continue
        for ln in lines:
            over = (y_games[mk] > ln).astype(int)
            pm = mk_pmf[mk][:, int(ln + 0.5):].sum(1)
            # direct model: normal approx around its prediction w/ residual sd from validation
            sd = float(np.std(sets_va.loc[(sets_va["best_of"] == bo), "total_games"] - games_m.predict(sets_va.loc[(sets_va["best_of"] == bo), feats_sg])))
            from scipy.stats import norm
            pd_ = 1 - norm.cdf((ln - g_direct[mk]) / sd)
            ou[f"bo{bo}_{ln}"] = dict(n=int(mk.sum()), over_rate=float(over.mean()),
                                      markov_ll=float(log_loss(over, pm.clip(0.02, 0.98))),
                                      direct_ll=float(log_loss(over, pd_.clip(0.02, 0.98))),
                                      blend_ll=float(log_loss(over, (0.5 * pm + 0.5 * pd_).clip(0.02, 0.98))),
                                      base_ll=float(log_loss(over, np.full(len(over), over.mean()))))
    sets_res["over_under"] = ou
    report["sets_games"] = sets_res

    # what drives total games / both-win-set (permutation on direct models)
    perm_g = {}
    ref_g = mean_absolute_error(sets_te["total_games"], g_direct)
    sub = sets_te.sample(min(8000, len(sets_te)), random_state=3)
    ref_g = mean_absolute_error(sub["total_games"], games_m.predict(sub[feats_sg]))
    for c in feats_sg:
        Xp = sub.copy()
        Xp[c] = rng.permutation(Xp[c].values)
        perm_g[c] = float(mean_absolute_error(sub["total_games"], games_m.predict(Xp[feats_sg])) - ref_g)
    report["total_games_permutation_mae"] = dict(sorted(perm_g.items(), key=lambda kv: -kv[1]))

    (ART / "research_report.json").write_text(json.dumps(report, indent=1, default=float))
    print("\n=========== SUMMARY ===========")
    print(json.dumps({k: report[k] for k in ("winner", "sets_games") if k in report}, indent=1, default=float)[:6000])
    print("\nTop permutation importance (winner):")
    for k, v in list(report["winner_permutation_importance"].items())[:15]:
        print(f"  {k:14s} {v:+.5f}")
    print("\nTop permutation importance (total games, MAE increase):")
    for k, v in list(report["total_games_permutation_mae"].items())[:12]:
        print(f"  {k:14s} {v:+.5f}")
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
