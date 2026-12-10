"""
5-Year strict walk-forward backtest, individual feature predictive power rankings,
category ablation study, greedy forward feature selection, and ensemble calibration.

Evaluation design:
  - 5 completed walk-forward seasons: 2021-22, 2022-23, 2023-24, 2024-25, 2025-26
    (each trained strictly on seasons < eval_season)
  - Out-of-sample current season holdout: 2026-27 YTD
    (trained strictly on 2019-20 through 2025-26; feature selection & ensemble weights
    are NEVER tuned on 2026-27)
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import nbinom
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss, mean_absolute_error, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from fetch_data import CURRENT_SEASON_START
from features import BTTS2_FEATURE_COLS, FEATURE_CATALOG, FEATURE_COLS, FEATURE_META, TOTAL_FEATURE_COLS

warnings.filterwarnings("ignore", category=UserWarning)
warnings.filterwarnings("ignore", category=FutureWarning)

EVAL_SEASONS_5YR = [2021, 2022, 2023, 2024, 2025]
ALL_EVAL_SEASONS = EVAL_SEASONS_5YR + [CURRENT_SEASON_START]


def _season_label(yr: int) -> str:
    return f"{yr}-{str(yr + 1)[-2:]}"


def _make_logreg(c_val: float = 0.25) -> Pipeline:
    return Pipeline(
        [
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(C=c_val, max_iter=1000, solver="lbfgs")),
        ]
    )


def _make_lgbm() -> lgb.LGBMClassifier:
    return lgb.LGBMClassifier(
        n_estimators=180,
        learning_rate=0.025,
        num_leaves=11,
        max_depth=4,
        min_child_samples=60,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.75,
        reg_alpha=2.0,
        reg_lambda=8.0,
        random_state=42,
        verbose=-1,
    )


def _make_totals_ridge() -> Pipeline:
    return Pipeline(
        [
            ("scaler", StandardScaler()),
            ("reg", Ridge(alpha=120.0)),
        ]
    )


def _make_totals_lgbm() -> lgb.LGBMRegressor:
    return lgb.LGBMRegressor(
        n_estimators=140,
        learning_rate=0.025,
        num_leaves=10,
        max_depth=3,
        min_child_samples=80,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.8,
        reg_alpha=3.0,
        reg_lambda=10.0,
        random_state=42,
        verbose=-1,
    )


def totals_line_probs(
    proj_total: float,
    line: float,
    residuals_5yr: np.ndarray | list[float] | None = None,
) -> dict[str, float]:
    """
    Convert continuous projected NHL total goals into calibrated P(Over), P(Under),
    and P(Push) using the exact empirical residual distribution (actual_total - proj_total)
    from the 2021-2025 walk-forward seasons (captures true NHL OT/SO & empty-net skew).
    """
    mu = float(np.clip(proj_total, 4.5, 8.0))
    if residuals_5yr is not None and len(residuals_5yr) >= 100:
        res = np.asarray(residuals_5yr, dtype=float)
        # Simulated empirical outcomes centered at mu
        sim = np.round(mu + res)
        p_over = float(np.mean(sim > line))
        p_under = float(np.mean(sim < line))
        p_push = float(np.mean(np.isclose(sim, line)))
    else:
        # Clean fallback if residuals unavailable
        sigma = 2.32
        z = (mu - line) / sigma
        p_over = float(1.0 / (1.0 + np.exp(-1.702 * z)))
        p_under = 1.0 - p_over
        p_push = 0.0

    non_push = max(p_over + p_under, 1e-6)
    return {
        "overProb": p_over / non_push,
        "underProb": p_under / non_push,
        "rawOverProb": p_over,
        "rawUnderProb": p_under,
        "pushProb": p_push,
    }


def _eval_probs(y_true: np.ndarray, probs: np.ndarray) -> dict[str, float]:
    p = np.clip(probs, 1e-6, 1.0 - 1e-6)
    preds = (p >= 0.5).astype(int)
    return {
        "games": int(len(y_true)),
        "logLoss": float(log_loss(y_true, p)),
        "brier": float(brier_score_loss(y_true, p)),
        "accuracy": float(accuracy_score(y_true, preds)),
        "auc": float(roc_auc_score(y_true, p)),
    }


def _walkforward_logreg_preds(
    df: pd.DataFrame,
    cols: list[str],
    seasons: list[int],
    c_val: float = 0.25,
) -> dict[int, np.ndarray]:
    preds: dict[int, np.ndarray] = {}
    for s in seasons:
        tr = df[df["season"] < s]
        te = df[df["season"] == s]
        if len(te) == 0:
            continue
        if not cols:
            base_rate = float(tr["home_win"].mean())
            preds[s] = np.full(len(te), base_rate, dtype=float)
            continue
        model = _make_logreg(c_val=c_val)
        model.fit(tr[cols].to_numpy(), tr["home_win"].to_numpy())
        preds[s] = model.predict_proba(te[cols].to_numpy())[:, 1]
    return preds


def _walkforward_lgbm_preds(
    df: pd.DataFrame,
    cols: list[str],
    seasons: list[int],
) -> dict[int, np.ndarray]:
    preds: dict[int, np.ndarray] = {}
    for s in seasons:
        tr = df[df["season"] < s]
        te = df[df["season"] == s]
        if len(te) == 0:
            continue
        model = _make_lgbm()
        model.fit(tr[cols].to_numpy(), tr["home_win"].to_numpy())
        preds[s] = model.predict_proba(te[cols].to_numpy())[:, 1]
    return preds


def _aggregate_metrics(
    df: pd.DataFrame,
    preds_by_season: dict[int, np.ndarray],
    seasons: list[int],
) -> dict[str, float]:
    ys = []
    ps = []
    for s in seasons:
        if s not in preds_by_season:
            continue
        ys.append(df[df["season"] == s]["home_win"].to_numpy())
        ps.append(preds_by_season[s])
    if not ys:
        return {"games": 0, "logLoss": 0.69315, "brier": 0.25, "accuracy": 0.5, "auc": 0.5}
    return _eval_probs(np.concatenate(ys), np.concatenate(ps))


def run_feature_selection_and_analysis(df: pd.DataFrame) -> dict[str, Any]:
    """
    Run:
      1. Individual feature predictive power rankings (milli-nats gain)
      2. Category ablation study (standalone + unique drop-one contribution)
      3. Strict walk-forward greedy forward feature selection on 2021-2025
      4. Multi-model walk-forward comparison & ensemble weight optimization
    """
    print("=== Running 5-Year Strict Walk-Forward Backtest & Stat Selection ===")

    # 0. Home-ice baseline
    base_preds = _walkforward_logreg_preds(df, [], ALL_EVAL_SEASONS)
    base_5yr = _aggregate_metrics(df, base_preds, EVAL_SEASONS_5YR)
    base_2026 = _aggregate_metrics(df, base_preds, [CURRENT_SEASON_START])
    base_ll_by_season = {
        s: _eval_probs(df[df["season"] == s]["home_win"].to_numpy(), base_preds[s])["logLoss"]
        for s in ALL_EVAL_SEASONS
        if s in base_preds
    }

    # 1. Individual feature univariate walk-forward rankings
    print("  Evaluating 56 individual features...")
    raw_feature_stats: dict[str, dict[str, Any]] = {}
    for col in FEATURE_COLS:
        f_preds = _walkforward_logreg_preds(df, [col], ALL_EVAL_SEASONS, c_val=1.0)
        m5 = _aggregate_metrics(df, f_preds, EVAL_SEASONS_5YR)
        m26 = _aggregate_metrics(df, f_preds, [CURRENT_SEASON_START])
        pos_seasons = 0
        total_seasons = 0
        for s in ALL_EVAL_SEASONS:
            if s in f_preds:
                total_seasons += 1
                s_ll = _eval_probs(df[df["season"] == s]["home_win"].to_numpy(), f_preds[s])["logLoss"]
                if s_ll < base_ll_by_season[s]:
                    pos_seasons += 1
        raw_feature_stats[col] = {
            "feature": col,
            "label": FEATURE_META[col]["label"],
            "category": FEATURE_META[col]["category"],
            "description": FEATURE_META[col]["description"],
            "logLossGain5yr": round((base_5yr["logLoss"] - m5["logLoss"]) * 1000.0, 2),
            "logLossGain2026": round((base_2026["logLoss"] - m26["logLoss"]) * 1000.0, 2),
            "auc5yr": round(m5["auc"], 4),
            "auc2026": round(m26["auc"], 4),
            "acc5yr": round(m5["accuracy"] * 100.0, 2),
            "seasonsPositive": pos_seasons,
            "totalSeasons": total_seasons,
        }

    # 2. Tune L2 regularization C for All-56 LogReg strictly on 5-year walk-forward
    best_c_all = 0.05
    best_ll_all = 999.0
    for c_cand in [0.005, 0.01, 0.02, 0.05, 0.1, 0.25]:
        p_cand = _walkforward_logreg_preds(df, FEATURE_COLS, EVAL_SEASONS_5YR, c_val=c_cand)
        ll_cand = _aggregate_metrics(df, p_cand, EVAL_SEASONS_5YR)["logLoss"]
        if ll_cand < best_ll_all:
            best_ll_all = ll_cand
            best_c_all = c_cand
    print(f"  All-56 LogReg optimal C (5-yr WF): {best_c_all} (LL={best_ll_all:.5f})")

    all56_preds = _walkforward_logreg_preds(df, FEATURE_COLS, ALL_EVAL_SEASONS, c_val=best_c_all)
    all56_5yr = _aggregate_metrics(df, all56_preds, EVAL_SEASONS_5YR)
    all56_2026 = _aggregate_metrics(df, all56_preds, [CURRENT_SEASON_START])

    # 3. Category Ablation Study (Standalone + Unique Drop-One Contribution)
    print("  Running 9-category ablation study...")
    categories: list[str] = []
    for _, _, cat, _ in FEATURE_CATALOG:
        if cat not in categories:
            categories.append(cat)

    category_ablation: list[dict[str, Any]] = []
    for cat in categories:
        cat_cols = [c for c in FEATURE_COLS if FEATURE_META[c]["category"] == cat]
        other_cols = [c for c in FEATURE_COLS if FEATURE_META[c]["category"] != cat]

        # Standalone
        st_preds = _walkforward_logreg_preds(df, cat_cols, ALL_EVAL_SEASONS, c_val=0.08)
        st_5yr = _aggregate_metrics(df, st_preds, EVAL_SEASONS_5YR)
        st_26 = _aggregate_metrics(df, st_preds, [CURRENT_SEASON_START])

        # Drop-one ablation
        drop_preds = _walkforward_logreg_preds(df, other_cols, ALL_EVAL_SEASONS, c_val=best_c_all)
        drop_5yr = _aggregate_metrics(df, drop_preds, EVAL_SEASONS_5YR)
        drop_26 = _aggregate_metrics(df, drop_preds, [CURRENT_SEASON_START])

        category_ablation.append(
            {
                "category": cat,
                "featureCount": len(cat_cols),
                "standaloneGain5yr": round((base_5yr["logLoss"] - st_5yr["logLoss"]) * 1000.0, 2),
                "standaloneGain2026": round((base_2026["logLoss"] - st_26["logLoss"]) * 1000.0, 2),
                "standaloneAuc5yr": round(st_5yr["auc"], 4),
                "standaloneAuc2026": round(st_26["auc"], 4),
                "uniqueGain5yr": round((drop_5yr["logLoss"] - all56_5yr["logLoss"]) * 1000.0, 2),
                "uniqueGain2026": round((drop_26["logLoss"] - all56_2026["logLoss"]) * 1000.0, 2),
            }
        )
    category_ablation.sort(key=lambda x: x["standaloneGain5yr"], reverse=True)

    # 4. Strict Walk-Forward Greedy Forward Feature Selection (on 2021-2025 ONLY)
    print("  Running greedy walk-forward forward feature selection (2021-2025)...")
    # Pre-scale train/test matrices per season for ultra-fast greedy selection
    season_mats: dict[int, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
    for s in EVAL_SEASONS_5YR:
        tr = df[df["season"] < s]
        te = df[df["season"] == s]
        scaler = StandardScaler()
        X_tr = scaler.fit_transform(tr[FEATURE_COLS].to_numpy())
        X_te = scaler.transform(te[FEATURE_COLS].to_numpy())
        season_mats[s] = (X_tr, tr["home_win"].to_numpy(), X_te, te["home_win"].to_numpy())

    selected_indices: list[int] = []
    remaining_indices: list[int] = list(range(len(FEATURE_COLS)))
    current_best_ll = base_5yr["logLoss"]
    selection_curve: list[dict[str, Any]] = [
        {
            "step": 0,
            "feature": "baseline",
            "label": "Home-Ice Base Rate",
            "category": "Baseline",
            "logLoss5yr": round(current_best_ll, 5),
            "deltaMilliNats": 0.0,
        }
    ]

    MAX_SELECTED = 16
    MIN_GAIN = 0.00004  # 0.04 milli-nats stopping tolerance

    for step in range(1, MAX_SELECTED + 1):
        best_idx = -1
        best_ll = current_best_ll
        for cand_idx in remaining_indices:
            trial = selected_indices + [cand_idx]
            ys_all = []
            ps_all = []
            for s in EVAL_SEASONS_5YR:
                X_tr, y_tr, X_te, y_te = season_mats[s]
                clf = LogisticRegression(C=0.12, max_iter=500, solver="lbfgs")
                clf.fit(X_tr[:, trial], y_tr)
                ps_all.append(clf.predict_proba(X_te[:, trial])[:, 1])
                ys_all.append(y_te)
            trial_ll = float(log_loss(np.concatenate(ys_all), np.clip(np.concatenate(ps_all), 1e-6, 1 - 1e-6)))
            if trial_ll < best_ll:
                best_ll = trial_ll
                best_idx = cand_idx

        improvement = current_best_ll - best_ll
        if best_idx == -1 or improvement < MIN_GAIN:
            break

        selected_indices.append(best_idx)
        remaining_indices.remove(best_idx)
        col = FEATURE_COLS[best_idx]
        selection_curve.append(
            {
                "step": step,
                "feature": col,
                "label": FEATURE_META[col]["label"],
                "category": FEATURE_META[col]["category"],
                "logLoss5yr": round(best_ll, 5),
                "deltaMilliNats": round(improvement * 1000.0, 2),
            }
        )
        current_best_ll = best_ll
        print(f"    Step {step:2d}: +{FEATURE_META[col]['label']:42s} -> 5yr LL={best_ll:.5f} (-{improvement*1000:.2f} mn)")

    selected_features = [FEATURE_COLS[i] for i in selected_indices]
    selected_set = set(selected_features)

    # Mark selected features in featureRankings & sort by 5yr gain descending
    feature_rankings = []
    for col, info in raw_feature_stats.items():
        info["selected"] = col in selected_set
        info["selectionOrder"] = (selected_features.index(col) + 1) if col in selected_set else None
        feature_rankings.append(info)
    feature_rankings.sort(key=lambda x: x["logLossGain5yr"], reverse=True)

    # 5. Multi-Model Walk-Forward Evaluation & Ensemble Blend
    print("  Evaluating models (Elo, LogReg Selected, LogReg All-56, LightGBM, Ensemble)...")
    elo_preds = _walkforward_logreg_preds(df, ["diff_elo"], ALL_EVAL_SEASONS, c_val=1.0)
    lr_sel_preds = _walkforward_logreg_preds(df, selected_features, ALL_EVAL_SEASONS, c_val=0.12)
    lgb_preds = _walkforward_lgbm_preds(df, selected_features, ALL_EVAL_SEASONS)

    # Learn optimal convex ensemble weights strictly on 5-year OOF (2021-2025)
    y_5yr = np.concatenate([df[df["season"] == s]["home_win"].to_numpy() for s in EVAL_SEASONS_5YR])
    p_lr_sel_5 = np.concatenate([lr_sel_preds[s] for s in EVAL_SEASONS_5YR])
    p_lr_all_5 = np.concatenate([all56_preds[s] for s in EVAL_SEASONS_5YR])
    p_lgb_5 = np.concatenate([lgb_preds[s] for s in EVAL_SEASONS_5YR])

    def blend_loss(w: np.ndarray) -> float:
        w = np.maximum(w, 0.0)
        w = w / np.sum(w)
        p = w[0] * p_lr_sel_5 + w[1] * p_lr_all_5 + w[2] * p_lgb_5
        return float(log_loss(y_5yr, np.clip(p, 1e-6, 1 - 1e-6)))

    res = minimize(
        blend_loss,
        x0=np.array([0.50, 0.35, 0.15]),
        bounds=[(0.15, 0.85), (0.10, 0.70), (0.05, 0.40)],
        method="SLSQP",
        constraints={"type": "eq", "fun": lambda w: np.sum(w) - 1.0},
    )
    ens_weights = res.x / np.sum(res.x)
    w_lr_sel, w_lr_all, w_lgb = float(ens_weights[0]), float(ens_weights[1]), float(ens_weights[2])
    print(f"  Ensemble weights (learned on 2021-25 OOF): LogReg-Sel={w_lr_sel:.3f}, LogReg-All56={w_lr_all:.3f}, LightGBM={w_lgb:.3f}")

    ens_preds: dict[int, np.ndarray] = {}
    for s in ALL_EVAL_SEASONS:
        if s in lr_sel_preds:
            ens_preds[s] = (
                w_lr_sel * lr_sel_preds[s]
                + w_lr_all * all56_preds[s]
                + w_lgb * lgb_preds[s]
            )

    model_map = {
        "baseline": ("Home-Ice Baseline", base_preds),
        "elo_only": ("Elo Rating Only", elo_preds),
        "logreg_selected": (f"LogReg (Selected {len(selected_features)})", lr_sel_preds),
        "logreg_all56": ("LogReg (All 56 Features)", all56_preds),
        "lgbm_selected": (f"LightGBM (Selected {len(selected_features)})", lgb_preds),
        "ensemble": ("NHLML Production Ensemble", ens_preds),
    }

    model_summary: list[dict[str, Any]] = []
    for key, (label, pmap) in model_map.items():
        m5 = _aggregate_metrics(df, pmap, EVAL_SEASONS_5YR)
        m26 = _aggregate_metrics(df, pmap, [CURRENT_SEASON_START])
        model_summary.append(
            {
                "id": key,
                "name": label,
                "logLoss5yr": round(m5["logLoss"], 5),
                "brier5yr": round(m5["brier"], 5),
                "accuracy5yr": round(m5["accuracy"] * 100.0, 2),
                "auc5yr": round(m5["auc"], 4),
                "games5yr": m5["games"],
                "logLoss2026": round(m26["logLoss"], 5),
                "brier2026": round(m26["brier"], 5),
                "accuracy2026": round(m26["accuracy"] * 100.0, 2),
                "auc2026": round(m26["auc"], 4),
                "games2026": m26["games"],
            }
        )

    # Season-by-season breakdown for Ensemble, LogReg-Sel, LogReg-All56, Elo, Baseline
    season_breakdown: list[dict[str, Any]] = []
    for s in ALL_EVAL_SEASONS:
        if s not in ens_preds:
            continue
        y_s = df[df["season"] == s]["home_win"].to_numpy()
        m_ens = _eval_probs(y_s, ens_preds[s])
        m_sel = _eval_probs(y_s, lr_sel_preds[s])
        m_all = _eval_probs(y_s, all56_preds[s])
        m_elo = _eval_probs(y_s, elo_preds[s])
        m_base = _eval_probs(y_s, base_preds[s])
        season_breakdown.append(
            {
                "season": _season_label(s),
                "seasonYear": s,
                "isCurrentYTD": s == CURRENT_SEASON_START,
                "games": m_ens["games"],
                "homeWinRate": round(float(y_s.mean()) * 100.0, 1),
                "ensembleLogLoss": round(m_ens["logLoss"], 5),
                "ensembleAccuracy": round(m_ens["accuracy"] * 100.0, 2),
                "ensembleAuc": round(m_ens["auc"], 4),
                "ensembleBrier": round(m_ens["brier"], 5),
                "selectedLogLoss": round(m_sel["logLoss"], 5),
                "all56LogLoss": round(m_all["logLoss"], 5),
                "eloLogLoss": round(m_elo["logLoss"], 5),
                "baselineLogLoss": round(m_base["logLoss"], 5),
                "gainVsBaselineMn": round((m_base["logLoss"] - m_ens["logLoss"]) * 1000.0, 2),
            }
        )

    # Calibration curve (10 bins on 5yr + 2026 OOF ensemble predictions)
    y_all_eval = np.concatenate([df[df["season"] == s]["home_win"].to_numpy() for s in ALL_EVAL_SEASONS if s in ens_preds])
    p_all_eval = np.concatenate([ens_preds[s] for s in ALL_EVAL_SEASONS if s in ens_preds])

    bin_edges = np.linspace(0.25, 0.80, 12)
    calibration_bins: list[dict[str, Any]] = []
    for b_lo, b_hi in zip(bin_edges[:-1], bin_edges[1:]):
        mask = (p_all_eval >= b_lo) & (p_all_eval < b_hi)
        if np.sum(mask) < 15:
            continue
        calibration_bins.append(
            {
                "binLabel": f"{int(round(b_lo*100))}-{int(round(b_hi*100))}%",
                "predictedMean": round(float(p_all_eval[mask].mean()) * 100.0, 1),
                "actualRate": round(float(y_all_eval[mask].mean()) * 100.0, 1),
                "count": int(np.sum(mask)),
            }
        )

    # Confidence Tier Performance (on pick probability = max(p, 1-p))
    pick_prob = np.maximum(p_all_eval, 1.0 - p_all_eval)
    pick_correct = ((p_all_eval >= 0.5).astype(int) == y_all_eval).astype(int)
    tiers = [
        ("50–55% (Toss-Up)", 0.50, 0.55),
        ("55–60% (Lean)", 0.55, 0.60),
        ("60–65% (Strong)", 0.60, 0.65),
        ("65%+ (High Conviction)", 0.65, 1.01),
    ]
    confidence_tiers: list[dict[str, Any]] = []
    for t_label, lo, hi in tiers:
        mask = (pick_prob >= lo) & (pick_prob < hi)
        n = int(np.sum(mask))
        confidence_tiers.append(
            {
                "tier": t_label,
                "games": n,
                "avgPredicted": round(float(pick_prob[mask].mean()) * 100.0, 1) if n > 0 else 0.0,
                "actualWinRate": round(float(pick_correct[mask].mean()) * 100.0, 1) if n > 0 else 0.0,
            }
        )

    # Recent completed 2026-27 game log with actual starting goalies & OOF model predictions
    recent_log: list[dict[str, Any]] = []
    cur_df = df[df["season"] == CURRENT_SEASON_START].copy()
    if CURRENT_SEASON_START in ens_preds and len(cur_df) > 0:
        cur_df["ens_prob_home"] = ens_preds[CURRENT_SEASON_START]
        cur_df = cur_df.sort_values(["gameDate_dt", "gameId"], ascending=[False, False]).head(60)
        for row in cur_df.itertuples(index=False):
            p_h = float(row.ens_prob_home)
            pred_home = p_h >= 0.5
            pred_winner = row.home_team if pred_home else row.away_team
            actual_winner = row.home_team if int(row.home_win) == 1 else row.away_team
            conf = max(p_h, 1.0 - p_h)
            recent_log.append(
                {
                    "gameId": int(row.gameId),
                    "date": str(row.game_date),
                    "awayTeam": str(row.away_team),
                    "homeTeam": str(row.home_team),
                    "awayGoals": int(row.away_goals),
                    "homeGoals": int(row.home_goals),
                    "awayGoalie": str(row.goalie_name_a),
                    "homeGoalie": str(row.goalie_name_h),
                    "awayGoalieBackup": bool(row.g_is_backup_a >= 0.5),
                    "homeGoalieBackup": bool(row.g_is_backup_h >= 0.5),
                    "homeWinProb": round(p_h * 100.0, 1),
                    "predictedWinner": str(pred_winner),
                    "actualWinner": str(actual_winner),
                    "confidence": round(conf * 100.0, 1),
                    "correct": bool(pred_winner == actual_winner),
                }
            )

    # Standardized coefficients from LogReg-Selected trained on all historical data (for explainability)
    full_lr = _make_logreg(c_val=0.12)
    full_lr.fit(df[selected_features].to_numpy(), df["home_win"].to_numpy())
    coefs = full_lr.named_steps["clf"].coef_[0]
    selected_weights = [
        {
            "feature": col,
            "label": FEATURE_META[col]["label"],
            "category": FEATURE_META[col]["category"],
            "weight": round(float(w), 4),
        }
        for col, w in sorted(zip(selected_features, coefs), key=lambda x: abs(x[1]), reverse=True)
    ]

    # 6. Strict Walk-Forward Over/Under Total Goals Model (Ridge + LightGBM blend)
    print("  Evaluating walk-forward Over/Under Total Goals model...")
    tot_preds: dict[int, np.ndarray] = {}
    for s in ALL_EVAL_SEASONS:
        tr = df[df["season"] < s]
        te = df[df["season"] == s]
        if len(te) == 0:
            continue
        r_mod = _make_totals_ridge()
        r_mod.fit(tr[TOTAL_FEATURE_COLS].to_numpy(), tr["total_goals"].to_numpy())
        g_mod = _make_totals_lgbm()
        g_mod.fit(tr[TOTAL_FEATURE_COLS].to_numpy(), tr["total_goals"].to_numpy())
        p_tot = 0.70 * r_mod.predict(te[TOTAL_FEATURE_COLS].to_numpy()) + 0.30 * g_mod.predict(
            te[TOTAL_FEATURE_COLS].to_numpy()
        )
        tot_preds[s] = np.clip(p_tot, 4.5, 8.0)

    # Calibrate total-goals dispersion variance strictly on 2021-2025 OOF
    y_tot_5 = np.concatenate([df[df["season"] == s]["total_goals"].to_numpy() for s in EVAL_SEASONS_5YR])
    p_tot_5 = np.concatenate([tot_preds[s] for s in EVAL_SEASONS_5YR])
    totals_var = float(np.var(y_tot_5 - p_tot_5))
    totals_mae_5yr = float(mean_absolute_error(y_tot_5, p_tot_5))
    totals_mae_26 = (
        float(mean_absolute_error(df[df["season"] == CURRENT_SEASON_START]["total_goals"].to_numpy(), tot_preds[CURRENT_SEASON_START]))
        if CURRENT_SEASON_START in tot_preds
        else 0.0
    )
    print(f"  Totals Model: 5yr MAE={totals_mae_5yr:.3f} (var={totals_var:.2f}) | 2026-27 YTD MAE={totals_mae_26:.3f}")

    # 7. Strict Walk-Forward Both Teams to Score 2+ Goals (BTTS 2+) Model
    print("  Evaluating walk-forward Both Teams to Score 2+ Goals (BTTS 2+) model...")
    btts_preds: dict[int, np.ndarray] = {}
    for s in ALL_EVAL_SEASONS:
        tr = df[df["season"] < s]
        te = df[df["season"] == s]
        if len(te) == 0:
            continue
        b_lr = _make_logreg(c_val=0.08)
        b_lr.fit(tr[BTTS2_FEATURE_COLS].to_numpy(), tr["btts_2plus"].to_numpy())
        b_lgb = _make_lgbm()
        b_lgb.fit(tr[BTTS2_FEATURE_COLS].to_numpy(), tr["btts_2plus"].to_numpy())
        p_btts = 0.70 * b_lr.predict_proba(te[BTTS2_FEATURE_COLS].to_numpy())[:, 1] + 0.30 * b_lgb.predict_proba(
            te[BTTS2_FEATURE_COLS].to_numpy()
        )[:, 1]
        btts_preds[s] = np.clip(p_btts, 0.15, 0.92)

    y_btts_5 = np.concatenate([df[df["season"] == s]["btts_2plus"].to_numpy() for s in EVAL_SEASONS_5YR])
    p_btts_5 = np.concatenate([btts_preds[s] for s in EVAL_SEASONS_5YR])
    btts_5yr_base = float(y_btts_5.mean())
    btts_5yr_ll = float(log_loss(y_btts_5, p_btts_5))
    mask_65_5 = p_btts_5 >= 0.65
    btts_65_hit_5 = float(y_btts_5[mask_65_5].mean() * 100.0) if np.any(mask_65_5) else 0.0
    print(
        f"  BTTS 2+ Model (5-yr WF): Base={btts_5yr_base*100:.1f}% | LL={btts_5yr_ll:.5f} | "
        f"65%+ Hit Rate={btts_65_hit_5:.1f}% (n={int(np.sum(mask_65_5))})"
    )

    # Build complete 2026-27 out-of-sample game DataFrame for Snapshot & Yesterday's Outcomes
    oof_2026_rows: list[dict[str, Any]] = []
    cur_all = df[df["season"] == CURRENT_SEASON_START].copy()
    if CURRENT_SEASON_START in ens_preds and len(cur_all) > 0:
        cur_all["ens_prob_home"] = ens_preds[CURRENT_SEASON_START]
        cur_all["lr_sel_prob_home"] = lr_sel_preds[CURRENT_SEASON_START]
        cur_all["lr_all_prob_home"] = all56_preds[CURRENT_SEASON_START]
        cur_all["lgb_prob_home"] = lgb_preds[CURRENT_SEASON_START]
        cur_all["proj_total"] = tot_preds[CURRENT_SEASON_START]
        cur_all["btts2_prob"] = btts_preds[CURRENT_SEASON_START]
        for row in cur_all.itertuples(index=False):
            oof_2026_rows.append(
                {
                    "gameId": int(row.gameId),
                    "date": str(row.game_date),
                    "awayTeam": str(row.away_team),
                    "homeTeam": str(row.home_team),
                    "awayGoals": int(row.away_goals),
                    "homeGoals": int(row.home_goals),
                    "totalGoals": int(row.total_goals),
                    "btts2Actual": bool(int(row.btts_2plus) == 1),
                    "btts2Prob": float(row.btts2_prob),
                    "homeSog": int(row.home_sog),
                    "awaySog": int(row.away_sog),
                    "homePp": f"{int(row.home_pp_goals)}-{int(row.home_pp_opp)}",
                    "awayPp": f"{int(row.away_pp_goals)}-{int(row.away_pp_opp)}",
                    "homeWin": int(row.home_win),
                    "awayGoalie": str(row.goalie_name_a),
                    "homeGoalie": str(row.goalie_name_h),
                    "awayGoalieId": int(row.goalie_id_a),
                    "homeGoalieId": int(row.goalie_id_h),
                    "awayGoalieBackup": bool(row.g_is_backup_a >= 0.5),
                    "homeGoalieBackup": bool(row.g_is_backup_h >= 0.5),
                    "awayGoalieSvPct2Yr": round(float(row.g_svpct_2yr_shrunk_a), 3),
                    "homeGoalieSvPct2Yr": round(float(row.g_svpct_2yr_shrunk_h), 3),
                    "awayGoalieGsax2Yr": round(float(row.g_gsax60_2yr_shrunk_a), 2),
                    "homeGoalieGsax2Yr": round(float(row.g_gsax60_2yr_shrunk_h), 2),
                    "homeElo": round(float(row.home_elo), 1),
                    "awayElo": round(float(row.away_elo), 1),
                    "homeB2B": bool(row.is_b2b_h >= 0.5),
                    "awayB2B": bool(row.is_b2b_a >= 0.5),
                    "homeRestDays": int(row.rest_days_h),
                    "awayRestDays": int(row.rest_days_a),
                    "homeWinProb": float(row.ens_prob_home),
                    "lrSelProb": float(row.lr_sel_prob_home),
                    "lrAllProb": float(row.lr_all_prob_home),
                    "lgbProb": float(row.lgb_prob_home),
                    "projectedTotal": float(row.proj_total),
                }
            )

    # Print key headline summary
    ens_row = next(m for m in model_summary if m["id"] == "ensemble")
    sel_row = next(m for m in model_summary if m["id"] == "logreg_selected")
    all_row = next(m for m in model_summary if m["id"] == "logreg_all56")
    print(f"  5-Year Walk-Forward: Selected LogReg LL={sel_row['logLoss5yr']:.5f} | Ensemble LL={ens_row['logLoss5yr']:.5f} ({ens_row['accuracy5yr']:.2f}% Acc, {ens_row['auc5yr']:.4f} AUC)")
    print(f"  2026-27 Holdout YTD: Ensemble LL={ens_row['logLoss2026']:.5f} ({ens_row['accuracy2026']:.2f}% Acc, {ens_row['auc2026']:.4f} AUC) | All-56 LL={all_row['logLoss2026']:.5f}")

    return {
        "selectedFeatures": selected_features,
        "bestCAll56": best_c_all,
        "totalsDispersionVar": round(totals_var, 4),
        "totalsResiduals5yr": (y_tot_5 - p_tot_5).tolist(),
        "totalsMae5yr": round(totals_mae_5yr, 3),
        "totalsMae2026": round(totals_mae_26, 3),
        "oof2026": oof_2026_rows,
        "ensembleWeights": {
            "logreg_selected": round(w_lr_sel, 4),
            "logreg_all56": round(w_lr_all, 4),
            "lgbm_selected": round(w_lgb, 4),
        },
        "featureAnalysis": {
            "totalFeatures": len(FEATURE_COLS),
            "selectedCount": len(selected_features),
            "featureRankings": feature_rankings,
            "categoryAblation": category_ablation,
            "selectionCurve": selection_curve,
            "selectedWeights": selected_weights,
        },
        "backtest": {
            "evalSeasons5yr": [_season_label(s) for s in EVAL_SEASONS_5YR],
            "currentSeason": _season_label(CURRENT_SEASON_START),
            "models": model_summary,
            "seasonBreakdown": season_breakdown,
            "calibrationBins": calibration_bins,
            "confidenceTiers": confidence_tiers,
            "totalsMae5yr": round(totals_mae_5yr, 3),
            "totalsMae2026": round(totals_mae_26, 3),
            "ensembleWeights": {
                "logregSelected": round(w_lr_sel * 100.0, 1),
                "logregAll56": round(w_lr_all * 100.0, 1),
                "lgbmSelected": round(w_lgb * 100.0, 1),
            },
        },
        "recentGamesLog": recent_log,
    }
