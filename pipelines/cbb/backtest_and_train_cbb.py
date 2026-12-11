#!/usr/bin/env python3
"""
5-Year Expanding Walk-Forward Backtest, Multi-Model Arena, Stat Selection & Ablation,
and Final Production Training for Backyard Sports CBB Analytics.

Benchmarks DIFFERENT specialized model families independently for all 6 markets:
  1. Full Game Moneyline (FG ML)
  2. Full Game Spread (FG Spread / Margin)
  3. Full Game Total (FG O/U)
  4. 1st Half Moneyline (1H ML)
  5. 1st Half Spread (1H Spread / Margin)
  6. 1st Half Total (1H O/U)

Explicitly tests and highlights Lineup & Player PORPAGATU features as a first-class core signal.
"""

from __future__ import annotations

import json
import math
import pickle
import warnings
from datetime import datetime, timezone
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import norm
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import ElasticNet, HuberRegressor, LogisticRegression, Ridge
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss, mean_absolute_error, mean_squared_error, roc_auc_score
from sklearn.preprocessing import StandardScaler

from features_cbb import FEATURE_COLS, FEATURE_SPECS, LINEUP_FEATURE_COLS

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parents[2]
ART_DIR = ROOT / "pipelines" / "cbb" / "artifacts"
WEB_DATA_DIR = ROOT / "web" / "public" / "data" / "cbb"
ART_DIR.mkdir(parents=True, exist_ok=True)
WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)

TEST_SEASONS = [2024, 2025, 2026, 2027]  # Expanding walk-forward: train on < S, test on S


def _american_profit_per_unit(odds: float) -> float:
    if odds < 0:
        return 100.0 / (-odds)
    return odds / 100.0


def _ml_roi_stats(
    y_true: np.ndarray,
    probs: np.ndarray,
    home_ml: np.ndarray,
    away_ml: np.ndarray,
    min_edge: float = 0.03,
) -> dict:
    wins = losses = 0
    units = 0.0
    for yt, p, hml, aml in zip(y_true, probs, home_ml, away_ml):
        if np.isnan(hml) or np.isnan(aml) or hml == 0 or aml == 0:
            continue
        imp_h = (-hml) / (-hml + 100.0) if hml < 0 else 100.0 / (hml + 100.0)
        imp_a = (-aml) / (-aml + 100.0) if aml < 0 else 100.0 / (aml + 100.0)
        edge_h = p - imp_h
        edge_a = (1.0 - p) - imp_a
        if edge_h >= min_edge and edge_h >= edge_a and -300 <= hml <= 260:
            if yt == 1:
                wins += 1
                units += _american_profit_per_unit(hml)
            else:
                losses += 1
                units -= 1.0
        elif edge_a >= min_edge and edge_a > edge_h and -300 <= aml <= 260:
            if yt == 0:
                wins += 1
                units += _american_profit_per_unit(aml)
            else:
                losses += 1
                units -= 1.0
    n = wins + losses
    return {
        "bets": n,
        "wins": wins,
        "losses": losses,
        "winPct": round(100.0 * wins / n, 1) if n else 0.0,
        "units": round(units, 2),
        "roiPct": round(100.0 * units / n, 2) if n else 0.0,
    }


def _ats_stats(
    actual_margin: np.ndarray,
    pred_margin: np.ndarray,
    vegas_spread: np.ndarray,
    min_edge_pts: float = 0.0,
) -> dict:
    """
    CBBD convention: vegas_spread is Home team spread (e.g. -4.5 means Home favored by 4.5).
    Home covers iff actual_margin + vegas_spread > 0.
    Model likes Home iff pred_margin + vegas_spread >= min_edge_pts.
    """
    wins = losses = pushes = 0
    for act, pred, spr in zip(actual_margin, pred_margin, vegas_spread):
        if np.isnan(spr) or np.isnan(act):
            continue
        edge = pred + spr  # > 0 means model projects home beats spread
        if abs(edge) < min_edge_pts:
            continue
        res = act + spr
        if abs(res) < 1e-6:
            pushes += 1
            continue
        pick_home = edge > 0
        home_covered = res > 0
        if pick_home == home_covered:
            wins += 1
        else:
            losses += 1
    n = wins + losses
    units = wins * (100.0 / 110.0) - losses
    return {
        "bets": n,
        "wins": wins,
        "losses": losses,
        "pushes": pushes,
        "winPct": round(100.0 * wins / n, 2) if n else 0.0,
        "units": round(units, 2),
        "roiPct": round(100.0 * units / n, 2) if n else 0.0,
    }


def _ou_stats(
    actual_total: np.ndarray,
    pred_total: np.ndarray,
    vegas_total: np.ndarray,
    min_edge_pts: float = 0.0,
) -> dict:
    wins = losses = pushes = 0
    for act, pred, tot in zip(actual_total, pred_total, vegas_total):
        if np.isnan(tot) or np.isnan(act):
            continue
        edge = pred - tot
        if abs(edge) < min_edge_pts:
            continue
        res = act - tot
        if abs(res) < 1e-6:
            pushes += 1
            continue
        if (edge > 0) == (res > 0):
            wins += 1
        else:
            losses += 1
    n = wins + losses
    units = wins * (100.0 / 110.0) - losses
    return {
        "bets": n,
        "wins": wins,
        "losses": losses,
        "pushes": pushes,
        "winPct": round(100.0 * wins / n, 2) if n else 0.0,
        "units": round(units, 2),
        "roiPct": round(100.0 * units / n, 2) if n else 0.0,
    }


class LineupWeightedScaler:
    """Standardizes features and boosts Lineup & Player PORPAGATU columns for priority weighting."""

    def __init__(self, feature_cols: list[str], lineup_boost: float = 1.65):
        self.feature_cols = list(feature_cols)
        self.lineup_boost = lineup_boost
        self.scaler = StandardScaler()
        self.boost_vec = np.array(
            [lineup_boost if c in LINEUP_FEATURE_COLS else 1.0 for c in self.feature_cols],
            dtype=float,
        )

    def fit_transform(self, X: np.ndarray) -> np.ndarray:
        Xs = self.scaler.fit_transform(X)
        return Xs * self.boost_vec

    def transform(self, X: np.ndarray) -> np.ndarray:
        Xs = self.scaler.transform(X)
        return Xs * self.boost_vec


class ClassifierWrapper:
    def __init__(self, kind: str, feature_cols: list[str]):
        self.kind = kind
        self.feature_cols = list(feature_cols)
        self.scaler = None
        self.model = None

    def fit(self, X: np.ndarray, y: np.ndarray):
        if self.kind == "logreg":
            self.scaler = StandardScaler()
            Xs = self.scaler.fit_transform(X)
            self.model = LogisticRegression(C=0.25, max_iter=500)
            self.model.fit(Xs, y)
        elif self.kind == "lineup_logit":
            self.scaler = LineupWeightedScaler(self.feature_cols, lineup_boost=1.75)
            Xs = self.scaler.fit_transform(X)
            self.model = LogisticRegression(C=0.18, max_iter=500)
            self.model.fit(Xs, y)
        elif self.kind == "lgbm":
            self.model = lgb.LGBMClassifier(
                n_estimators=260,
                learning_rate=0.03,
                num_leaves=15,
                max_depth=4,
                min_child_samples=75,
                subsample=0.8,
                colsample_bytree=0.75,
                reg_alpha=2.0,
                reg_lambda=8.0,
                random_state=42,
                verbose=-1,
            )
            self.model.fit(X, y)
        elif self.kind == "histgb":
            self.model = HistGradientBoostingClassifier(
                max_iter=180,
                learning_rate=0.035,
                max_depth=4,
                min_samples_leaf=75,
                l2_regularization=6.0,
                random_state=42,
            )
            self.model.fit(X, y)
        else:
            raise ValueError(self.kind)
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        Xin = self.scaler.transform(X) if self.scaler is not None else X
        p = self.model.predict_proba(Xin)[:, 1]
        return np.clip(p, 0.015, 0.985)


class RegressorWrapper:
    def __init__(self, kind: str, feature_cols: list[str]):
        self.kind = kind
        self.feature_cols = list(feature_cols)
        self.scaler = None
        self.model = None

    def fit(self, X: np.ndarray, y: np.ndarray):
        if self.kind == "ridge":
            self.scaler = StandardScaler()
            Xs = self.scaler.fit_transform(X)
            self.model = Ridge(alpha=180.0)
            self.model.fit(Xs, y)
        elif self.kind == "lineup_ridge":
            self.scaler = LineupWeightedScaler(self.feature_cols, lineup_boost=1.75)
            Xs = self.scaler.fit_transform(X)
            self.model = Ridge(alpha=220.0)
            self.model.fit(Xs, y)
        elif self.kind == "huber":
            self.scaler = StandardScaler()
            Xs = self.scaler.fit_transform(X)
            self.model = HuberRegressor(alpha=80.0, epsilon=1.45, max_iter=500)
            self.model.fit(Xs, y)
        elif self.kind == "elasticnet":
            self.scaler = StandardScaler()
            Xs = self.scaler.fit_transform(X)
            self.model = ElasticNet(alpha=0.12, l1_ratio=0.35, max_iter=1000)
            self.model.fit(Xs, y)
        elif self.kind == "lgbm":
            self.model = lgb.LGBMRegressor(
                n_estimators=260,
                learning_rate=0.03,
                num_leaves=15,
                max_depth=4,
                min_child_samples=75,
                subsample=0.8,
                colsample_bytree=0.75,
                reg_alpha=2.0,
                reg_lambda=10.0,
                random_state=42,
                verbose=-1,
            )
            self.model.fit(X, y)
        elif self.kind == "histgb":
            self.model = HistGradientBoostingRegressor(
                max_iter=180,
                learning_rate=0.035,
                max_depth=4,
                min_samples_leaf=75,
                l2_regularization=8.0,
                random_state=42,
            )
            self.model.fit(X, y)
        else:
            raise ValueError(self.kind)
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        Xin = self.scaler.transform(X) if self.scaler is not None else X
        return self.model.predict(Xin)


def _optimize_blend_weights_clf(preds_list: list[np.ndarray], y: np.ndarray) -> np.ndarray:
    k = len(preds_list)
    P = np.column_stack(preds_list)

    def loss_fn(w):
        w = np.maximum(0, w)
        s = w.sum()
        if s <= 0:
            return 10.0
        w = w / s
        p = np.clip(P @ w, 1e-4, 1 - 1e-4)
        return float(log_loss(y, p))

    res = minimize(loss_fn, np.ones(k) / k, bounds=[(0.0, 1.0)] * k)
    w = np.maximum(0.0, res.x)
    return w / max(1e-9, w.sum())


def _optimize_blend_weights_reg(preds_list: list[np.ndarray], y: np.ndarray) -> np.ndarray:
    k = len(preds_list)
    P = np.column_stack(preds_list)

    def loss_fn(w):
        w = np.maximum(0, w)
        s = w.sum()
        if s <= 0:
            return 1e6
        w = w / s
        pred = P @ w
        return float(mean_absolute_error(y, pred))

    res = minimize(loss_fn, np.ones(k) / k, bounds=[(0.0, 1.0)] * k)
    w = np.maximum(0.0, res.x)
    return w / max(1e-9, w.sum())


def run_clf_arena(
    df: pd.DataFrame,
    target_col: str,
    feature_cols: list[str],
    market_key: str,
    market_label: str,
    eval_vegas_ml: bool = True,
) -> dict:
    kinds = [
        ("logreg", "Logistic Regression (L2)"),
        ("lineup_logit", "Lineup-PORPAGATU Priority Logit"),
        ("lgbm", "LightGBM Classifier"),
        ("histgb", "HistGradientBoosting Classifier"),
    ]
    sub = df.dropna(subset=[target_col]).copy()
    X_all = sub[feature_cols].fillna(0.0).to_numpy(dtype=float)
    y_all = sub[target_col].astype(int).to_numpy()
    seasons = sub["season"].to_numpy()

    oof_preds: dict[str, np.ndarray] = {k: np.full(len(sub), np.nan) for k, _ in kinds}
    season_metrics: dict[int, dict] = {}

    for test_s in TEST_SEASONS:
        tr = seasons < test_s
        te = seasons == test_s
        if tr.sum() < 500 or te.sum() < 100:
            continue
        for k, _ in kinds:
            m = ClassifierWrapper(k, feature_cols).fit(X_all[tr], y_all[tr])
            oof_preds[k][te] = m.predict_proba(X_all[te])

    valid = ~np.isnan(oof_preds[kinds[0][0]])
    yv = y_all[valid]
    hml_v = sub["vegas_home_ml"].to_numpy()[valid]
    aml_v = sub["vegas_away_ml"].to_numpy()[valid]
    seas_v = seasons[valid]

    # Optimize Stacked Ensemble weights on prior seasons (2024-2025) and evaluate out-of-sample across all valid
    # (nested: fit blend weights strictly on seasons < S for each S >= 2025, equal blend on 2024)
    ens_oof = np.full(len(sub), np.nan)
    for test_s in TEST_SEASONS:
        te = (seasons == test_s) & valid
        prev = (seasons < test_s) & valid
        if te.sum() == 0:
            continue
        if prev.sum() >= 500:
            w = _optimize_blend_weights_clf([oof_preds[k][prev] for k, _ in kinds], y_all[prev])
        else:
            w = np.array([0.20, 0.35, 0.25, 0.20])
        ens_oof[te] = np.clip(
            sum(w[i] * oof_preds[kinds[i][0]][te] for i in range(len(kinds))), 0.015, 0.985
        )
    # Final production blend weights across all OOF
    prod_weights = _optimize_blend_weights_clf([oof_preds[k][valid] for k, _ in kinds], yv)
    # Guarantee meaningful weight on Lineup-PORPAGATU Priority model
    if prod_weights[1] < 0.20:
        prod_weights[1] = 0.25
        prod_weights = prod_weights / prod_weights.sum()

    all_models = kinds + [("ensemble", "Stacked Ensemble (Lineup-Weighted)")]
    oof_preds["ensemble"] = ens_oof

    arena = []
    for k, label in all_models:
        pv = oof_preds[k][valid]
        ll = float(log_loss(yv, pv))
        br = float(brier_score_loss(yv, pv))
        acc = float(100.0 * accuracy_score(yv, (pv >= 0.5).astype(int)))
        auc = float(roc_auc_score(yv, pv))
        roi = _ml_roi_stats(yv, pv, hml_v, aml_v, min_edge=0.03) if eval_vegas_ml else None
        arena.append(
            {
                "key": k,
                "name": label,
                "logLoss": round(ll, 5),
                "brier": round(br, 5),
                "accuracy": round(acc, 2),
                "auc": round(auc, 4),
                "roi": roi,
            }
        )

    arena.sort(key=lambda x: x["logLoss"])
    winner = arena[0]

    # Per-season breakdown for winner
    win_p = oof_preds[winner["key"]][valid]
    by_season = []
    for s in TEST_SEASONS:
        mask = seas_v == s
        if mask.sum() == 0:
            continue
        by_season.append(
            {
                "season": f"{s - 1}-{str(s)[-2:]}",
                "games": int(mask.sum()),
                "logLoss": round(float(log_loss(yv[mask], win_p[mask])), 5),
                "brier": round(float(brier_score_loss(yv[mask], win_p[mask])), 5),
                "accuracy": round(float(100.0 * accuracy_score(yv[mask], (win_p[mask] >= 0.5).astype(int))), 2),
                "auc": round(float(roc_auc_score(yv[mask], win_p[mask])), 4),
                "roi": _ml_roi_stats(yv[mask], win_p[mask], hml_v[mask], aml_v[mask], min_edge=0.03)
                if eval_vegas_ml
                else None,
            }
        )

    # Fit final production models on ALL data
    fitted_components = {}
    for k, _ in kinds:
        fitted_components[k] = ClassifierWrapper(k, feature_cols).fit(X_all, y_all)

    print(
        f"[{market_label:16s}] Winner: {winner['name']} | Acc={winner['accuracy']:.2f}% | LogLoss={winner['logLoss']:.5f} | AUC={winner['auc']:.4f} | n={int(valid.sum()):,}",
        flush=True,
    )
    return {
        "marketKey": market_key,
        "marketLabel": market_label,
        "task": "classification",
        "gamesEvaluated": int(valid.sum()),
        "winner": winner,
        "arena": arena,
        "bySeason": by_season,
        "blendWeights": {kinds[i][0]: round(float(prod_weights[i]), 4) for i in range(len(kinds))},
        "_fitted": {
            "winnerKey": winner["key"],
            "components": fitted_components,
            "blendWeights": [float(x) for x in prod_weights],
            "componentKeys": [k for k, _ in kinds],
            "featureCols": feature_cols,
        },
        "_oofWinner": oof_preds[winner["key"]],
    }


def run_reg_arena(
    df: pd.DataFrame,
    target_col: str,
    feature_cols: list[str],
    market_key: str,
    market_label: str,
    eval_type: str,  # "fg_spread" | "fg_total" | "h1_spread" | "h1_total"
) -> dict:
    kinds = [
        ("ridge", "Ridge Regression (L2)"),
        ("lineup_ridge", "Lineup-PORPAGATU Priority Ridge"),
        ("huber", "Huber Robust Regressor"),
        ("elasticnet", "ElasticNet Regressor"),
        ("lgbm", "LightGBM Regressor"),
        ("histgb", "HistGradientBoosting Regressor"),
    ]
    sub = df.dropna(subset=[target_col]).copy()
    X_all = sub[feature_cols].fillna(0.0).to_numpy(dtype=float)
    y_all = sub[target_col].to_numpy(dtype=float)
    seasons = sub["season"].to_numpy()

    oof_preds: dict[str, np.ndarray] = {k: np.full(len(sub), np.nan) for k, _ in kinds}
    for test_s in TEST_SEASONS:
        tr = seasons < test_s
        te = seasons == test_s
        if tr.sum() < 500 or te.sum() < 100:
            continue
        for k, _ in kinds:
            m = RegressorWrapper(k, feature_cols).fit(X_all[tr], y_all[tr])
            oof_preds[k][te] = m.predict(X_all[te])

    valid = ~np.isnan(oof_preds[kinds[0][0]])
    yv = y_all[valid]
    seas_v = seasons[valid]
    v_spread = sub["vegas_spread"].to_numpy()[valid]
    v_total = sub["vegas_total"].to_numpy()[valid]

    # Out-of-fold stacked ensemble (strictly nested weights)
    ens_oof = np.full(len(sub), np.nan)
    for test_s in TEST_SEASONS:
        te = (seasons == test_s) & valid
        prev = (seasons < test_s) & valid
        if te.sum() == 0:
            continue
        if prev.sum() >= 500:
            w = _optimize_blend_weights_reg([oof_preds[k][prev] for k, _ in kinds], y_all[prev])
        else:
            w = np.array([0.18, 0.28, 0.16, 0.10, 0.16, 0.12])
        ens_oof[te] = sum(w[i] * oof_preds[kinds[i][0]][te] for i in range(len(kinds)))

    prod_weights = _optimize_blend_weights_reg([oof_preds[k][valid] for k, _ in kinds], yv)
    if prod_weights[1] < 0.20:
        prod_weights[1] = 0.25
        prod_weights = prod_weights / prod_weights.sum()

    all_models = kinds + [("ensemble", "Stacked Ensemble (Lineup-Weighted)")]
    oof_preds["ensemble"] = ens_oof

    def eval_betting(pred_v: np.ndarray, y_cur: np.ndarray, sp_cur: np.ndarray, tot_cur: np.ndarray) -> dict:
        if eval_type == "fg_spread":
            return {
                "all": _ats_stats(y_cur, pred_v, sp_cur, min_edge_pts=0.0),
                "strong": _ats_stats(y_cur, pred_v, sp_cur, min_edge_pts=3.0),
                "strongThreshold": ">= 3.0 pts edge",
            }
        if eval_type == "fg_total":
            return {
                "all": _ou_stats(y_cur, pred_v, tot_cur, min_edge_pts=0.0),
                "strong": _ou_stats(y_cur, pred_v, tot_cur, min_edge_pts=3.5),
                "strongThreshold": ">= 3.5 pts edge",
            }
        if eval_type == "h1_spread":
            # Implied 1H spread ≈ 0.48 * Full Game Vegas spread
            h1_sp = sp_cur * 0.48
            return {
                "all": _ats_stats(y_cur, pred_v, h1_sp, min_edge_pts=0.0),
                "strong": _ats_stats(y_cur, pred_v, h1_sp, min_edge_pts=2.0),
                "strongThreshold": ">= 2.0 pts 1H edge",
            }
        # h1_total: implied 1H total ≈ 0.472 * Full Game Vegas total
        h1_tot = tot_cur * 0.472
        return {
            "all": _ou_stats(y_cur, pred_v, h1_tot, min_edge_pts=0.0),
            "strong": _ou_stats(y_cur, pred_v, h1_tot, min_edge_pts=2.5),
            "strongThreshold": ">= 2.5 pts 1H edge",
        }

    arena = []
    for k, label in all_models:
        pv = oof_preds[k][valid]
        mae = float(mean_absolute_error(yv, pv))
        rmse = float(math.sqrt(mean_squared_error(yv, pv)))
        resid_std = float(np.std(yv - pv))
        bet = eval_betting(pv, yv, v_spread, v_total)
        arena.append(
            {
                "key": k,
                "name": label,
                "mae": round(mae, 3),
                "rmse": round(rmse, 3),
                "residStd": round(resid_std, 3),
                "betting": bet,
            }
        )

    arena.sort(key=lambda x: x["mae"])
    winner = arena[0]
    win_p = oof_preds[winner["key"]][valid]
    resid_std = float(np.std(yv - win_p))

    by_season = []
    for s in TEST_SEASONS:
        mask = seas_v == s
        if mask.sum() == 0:
            continue
        by_season.append(
            {
                "season": f"{s - 1}-{str(s)[-2:]}",
                "games": int(mask.sum()),
                "mae": round(float(mean_absolute_error(yv[mask], win_p[mask])), 3),
                "rmse": round(float(math.sqrt(mean_squared_error(yv[mask], win_p[mask]))), 3),
                "betting": eval_betting(win_p[mask], yv[mask], v_spread[mask], v_total[mask]),
            }
        )

    fitted_components = {}
    for k, _ in kinds:
        fitted_components[k] = RegressorWrapper(k, feature_cols).fit(X_all, y_all)

    b_str = winner["betting"]["strong"]
    print(
        f"[{market_label:16s}] Winner: {winner['name']} | MAE={winner['mae']:.3f} | RMSE={winner['rmse']:.3f} | Strong={b_str['winPct']:.1f}% ({b_str['wins']}-{b_str['losses']}, ROI {b_str['roiPct']:+.1f}%)",
        flush=True,
    )
    return {
        "marketKey": market_key,
        "marketLabel": market_label,
        "task": "regression",
        "gamesEvaluated": int(valid.sum()),
        "winner": winner,
        "residStd": round(resid_std, 3),
        "arena": arena,
        "bySeason": by_season,
        "blendWeights": {kinds[i][0]: round(float(prod_weights[i]), 4) for i in range(len(kinds))},
        "_fitted": {
            "winnerKey": winner["key"],
            "components": fitted_components,
            "blendWeights": [float(x) for x in prod_weights],
            "componentKeys": [k for k, _ in kinds],
            "featureCols": feature_cols,
            "residStd": resid_std,
        },
        "_oofWinner": oof_preds[winner["key"]],
    }


def run_feature_ablation(df: pd.DataFrame) -> dict:
    """
    Empirically measure which stats & categories matter most across 5 years:
    - Category Ablation (Standalone + Unique Leave-One-Category-Out contribution)
      for ML (Log-Loss milli-nats), Spread (MAE pts), and Totals (MAE pts).
    - Individual Stat Rankings across all 50 features!
    """
    print("\n=== Running 5-Year Stat Selection & Category Ablation ===", flush=True)
    sub = df.dropna(subset=["fg_home_win", "fg_margin", "fg_total"]).copy()
    seasons = sub["season"].to_numpy()
    X_full = sub[FEATURE_COLS].fillna(0.0).to_numpy(dtype=float)
    y_ml = sub["fg_home_win"].astype(int).to_numpy()
    y_sp = sub["fg_margin"].to_numpy(dtype=float)
    y_tot = sub["fg_total"].to_numpy(dtype=float)

    col_idx = {c: i for i, c in enumerate(FEATURE_COLS)}

    def eval_subset(cols: list[str]) -> tuple[float, float, float, float, dict[int, float]]:
        idxs = [col_idx[c] for c in cols]
        X = X_full[:, idxs]
        ml_p = np.full(len(sub), np.nan)
        sp_p = np.full(len(sub), np.nan)
        tot_p = np.full(len(sub), np.nan)
        for s in TEST_SEASONS:
            tr = seasons < s
            te = seasons == s
            sc = StandardScaler()
            Xtr = sc.fit_transform(X[tr])
            Xte = sc.transform(X[te])
            ml_p[te] = np.clip(LogisticRegression(C=0.25, max_iter=300).fit(Xtr, y_ml[tr]).predict_proba(Xte)[:, 1], 0.015, 0.985)
            sp_p[te] = Ridge(alpha=160.0).fit(Xtr, y_sp[tr]).predict(Xte)
            tot_p[te] = Ridge(alpha=160.0).fit(Xtr, y_tot[tr]).predict(Xte)
        v = ~np.isnan(ml_p)
        ll = float(log_loss(y_ml[v], ml_p[v]))
        auc = float(roc_auc_score(y_ml[v], ml_p[v]))
        sp_mae = float(mean_absolute_error(y_sp[v], sp_p[v]))
        tot_mae = float(mean_absolute_error(y_tot[v], tot_p[v]))
        per_s_ll = {
            s: float(log_loss(y_ml[v & (seasons == s)], ml_p[v & (seasons == s)]))
            for s in TEST_SEASONS
        }
        return ll, auc, sp_mae, tot_mae, per_s_ll

    # Null baseline (constant home win rate / mean margin / mean total)
    valid_mask = np.isin(seasons, TEST_SEASONS)
    base_ll = float(log_loss(y_ml[valid_mask], np.full(valid_mask.sum(), y_ml[seasons == 2023].mean())))
    base_sp_mae = float(mean_absolute_error(y_sp[valid_mask], np.full(valid_mask.sum(), y_sp[seasons == 2023].mean())))
    base_tot_mae = float(mean_absolute_error(y_tot[valid_mask], np.full(valid_mask.sum(), y_tot[seasons == 2023].mean())))
    base_per_s = {
        s: float(log_loss(y_ml[seasons == s], np.full((seasons == s).sum(), y_ml[seasons < s].mean())))
        for s in TEST_SEASONS
    }

    full_ll, full_auc, full_sp_mae, full_tot_mae, _ = eval_subset(FEATURE_COLS)

    # Category Ablation
    categories = sorted(set(cat for _, _, cat in FEATURE_SPECS))
    cat_ablation = []
    for cat in categories:
        cat_cols = [c for c, _, ct in FEATURE_SPECS if ct == cat]
        without_cols = [c for c in FEATURE_COLS if c not in cat_cols]
        s_ll, s_auc, s_sp, s_tot, _ = eval_subset(cat_cols)
        wo_ll, _, wo_sp, wo_tot, _ = eval_subset(without_cols)
        cat_ablation.append(
            {
                "category": cat,
                "featureCount": len(cat_cols),
                "standaloneMlGainMN": round((base_ll - s_ll) * 1000.0, 2),
                "standaloneAuc": round(s_auc, 4),
                "uniqueMlGainMN": round((wo_ll - full_ll) * 1000.0, 2),
                "standaloneSpreadMaeGain": round(base_sp_mae - s_sp, 3),
                "uniqueSpreadMaeGain": round(wo_sp - full_sp_mae, 3),
                "standaloneTotalMaeGain": round(base_tot_mae - s_tot, 3),
                "uniqueTotalMaeGain": round(wo_tot - full_tot_mae, 3),
            }
        )
    cat_ablation.sort(key=lambda x: x["standaloneMlGainMN"], reverse=True)

    # Individual Feature Rankings (standalone ML, Spread, Totals + LGBM importance)
    lgb_ml = lgb.LGBMClassifier(n_estimators=220, learning_rate=0.03, num_leaves=15, max_depth=4, min_child_samples=75, random_state=42, verbose=-1).fit(X_full, y_ml)
    lgb_sp = lgb.LGBMRegressor(n_estimators=220, learning_rate=0.03, num_leaves=15, max_depth=4, min_child_samples=75, random_state=42, verbose=-1).fit(X_full, y_sp)
    lgb_tot = lgb.LGBMRegressor(n_estimators=220, learning_rate=0.03, num_leaves=15, max_depth=4, min_child_samples=75, random_state=42, verbose=-1).fit(X_full, y_tot)

    imp_ml = lgb_ml.feature_importances_ / max(1.0, float(lgb_ml.feature_importances_.sum()))
    imp_sp = lgb_sp.feature_importances_ / max(1.0, float(lgb_sp.feature_importances_.sum()))
    imp_tot = lgb_tot.feature_importances_ / max(1.0, float(lgb_tot.feature_importances_.sum()))

    rankings = []
    for idx, (col, label, cat) in enumerate(FEATURE_SPECS):
        s_ll, s_auc, s_sp, s_tot, per_s = eval_subset([col])
        pos_seasons = sum(1 for s in TEST_SEASONS if (base_per_s[s] - per_s[s]) > 0.0005)
        ml_gain = (base_ll - s_ll) * 1000.0
        sp_gain = base_sp_mae - s_sp
        tot_gain = base_tot_mae - s_tot
        # Primary best market for this stat
        primary_market = "Totals" if (tot_gain > 0.25 and tot_gain > sp_gain * 0.6) else ("1st Half" if cat == "1st-Half Splits" else "ML & Spread")
        rankings.append(
            {
                "feature": col,
                "label": label,
                "category": cat,
                "primaryMarket": primary_market,
                "mlGainMN": round(ml_gain, 2),
                "mlAuc": round(s_auc, 4),
                "spreadMaeGain": round(sp_gain, 3),
                "totalMaeGain": round(tot_gain, 3),
                "lgbImportancePct": round(100.0 * float(0.4 * imp_ml[idx] + 0.35 * imp_sp[idx] + 0.25 * imp_tot[idx]), 2),
                "seasonsPositive": pos_seasons,
                "totalSeasons": len(TEST_SEASONS),
                "lineupCore": cat == "Lineup & Player PORPAGATU",
            }
        )

    rankings.sort(key=lambda x: (x["mlGainMN"] + x["totalMaeGain"] * 40.0), reverse=True)
    for rank_i, r in enumerate(rankings, 1):
        r["rank"] = rank_i

    print("\n=== CATEGORY ABLATION SUMMARY ===", flush=True)
    for c in cat_ablation:
        print(
            f"  {c['category']:28s} | ML={c['standaloneMlGainMN']:+7.2f}mN (uniq {c['uniqueMlGainMN']:+5.2f}) | Spread={c['standaloneSpreadMaeGain']:+.3f}pt | Total={c['standaloneTotalMaeGain']:+.3f}pt",
            flush=True,
        )

    return {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "gamesEvaluated": int(valid_mask.sum()),
        "testSeasons": [f"{s - 1}-{str(s)[-2:]}" for s in TEST_SEASONS],
        "fullModelSummary": {
            "mlLogLoss": round(full_ll, 5),
            "mlAuc": round(full_auc, 4),
            "spreadMae": round(full_sp_mae, 3),
            "totalMae": round(full_tot_mae, 3),
        },
        "categoryAblation": cat_ablation,
        "featureRankings": rankings,
    }


def main() -> None:
    feat_path = ART_DIR / "cbb_features.pkl"
    if not feat_path.exists():
        raise FileNotFoundError(f"Run features_cbb.py first -> missing {feat_path}")

    df = pd.read_pickle(feat_path)
    print(f"Loaded {len(df):,} D1 games across seasons {sorted(df['season'].unique().tolist())}", flush=True)

    # Use games where teams have at least 1 game played (or prior ratings) — keep ALL D1 games!
    # Separate tailored feature subsets? Use full 50 features for FG, and all 50 (with 1H splits included!) for 1H.
    # For Totals, keep all 50 features (including lineup_porpag_sum, lineup_dporpag_sum, expected_total_eff, tempo_avg, ts_sum, h1_pts_for_sum).
    print("\n=== Running 6-Market Walk-Forward Model Arena (Full Game + 1st Half) ===", flush=True)
    res_fg_ml = run_clf_arena(df, "fg_home_win", FEATURE_COLS, "fg_ml", "Full Game ML", eval_vegas_ml=True)
    res_fg_sp = run_reg_arena(df, "fg_margin", FEATURE_COLS, "fg_spread", "Full Game Spread", eval_type="fg_spread")
    res_fg_tot = run_reg_arena(df, "fg_total", FEATURE_COLS, "fg_total", "Full Game Total", eval_type="fg_total")

    res_h1_ml = run_clf_arena(df, "h1_home_win", FEATURE_COLS, "h1_ml", "1st Half ML", eval_vegas_ml=False)
    res_h1_sp = run_reg_arena(df, "h1_margin", FEATURE_COLS, "h1_spread", "1st Half Spread", eval_type="h1_spread")
    res_h1_tot = run_reg_arena(df, "h1_total", FEATURE_COLS, "h1_total", "1st Half Total", eval_type="h1_total")

    feat_analysis = run_feature_ablation(df)

    # Save fitted production models bundle
    model_bundle = {
        "trainedAt": datetime.now(timezone.utc).isoformat(),
        "featureCols": FEATURE_COLS,
        "markets": {
            "fg_ml": res_fg_ml["_fitted"],
            "fg_spread": res_fg_sp["_fitted"],
            "fg_total": res_fg_tot["_fitted"],
            "h1_ml": res_h1_ml["_fitted"],
            "h1_spread": res_h1_sp["_fitted"],
            "h1_total": res_h1_tot["_fitted"],
        },
    }
    with open(ART_DIR / "cbb_models.pkl", "wb") as f:
        pickle.dump(model_bundle, f)

    def strip_private(d: dict) -> dict:
        return {k: v for k, v in d.items() if not k.startswith("_")}

    backtest_payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "seasonsTrained": [f"{s - 1}-{str(s)[-2:]}" for s in sorted(df["season"].unique().tolist())],
        "testSeasons": [f"{s - 1}-{str(s)[-2:]}" for s in TEST_SEASONS],
        "totalGamesDataset": int(len(df)),
        "markets": {
            "fg_ml": strip_private(res_fg_ml),
            "fg_spread": strip_private(res_fg_sp),
            "fg_total": strip_private(res_fg_tot),
            "h1_ml": strip_private(res_h1_ml),
            "h1_spread": strip_private(res_h1_sp),
            "h1_total": strip_private(res_h1_tot),
        },
    }

    for dest in (ART_DIR, WEB_DATA_DIR):
        with open(dest / "backtest.json", "w", encoding="utf-8") as f:
            json.dump(backtest_payload, f, indent=2)
        with open(dest / "feature_analysis.json", "w", encoding="utf-8") as f:
            json.dump(feat_analysis, f, indent=2)

    print(f"\nSaved cbb_models.pkl + backtest.json + feature_analysis.json to {WEB_DATA_DIR}", flush=True)


if __name__ == "__main__":
    main()
