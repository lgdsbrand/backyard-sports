"""Render-safe multi-model tournament (Decision Tree, Random Forest, HistGB, GradBoost, Logistic, Dixon-Coles, Ensembles) + Walk-Forward Backtester."""

from __future__ import annotations

import inspect
from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import poisson
from sklearn.ensemble import (
    GradientBoostingClassifier,
    HistGradientBoostingClassifier,
    RandomForestClassifier,
)
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier, export_text

from .features import ALL_FEATURES, STATS_FEATURES

FEATURE_LABELS = {
    "elo_diff": "Club Elo Diff (w/ Home Adv)",
    "elo_home": "Home Team Elo",
    "elo_away": "Away Team Elo",
    "h_ppg_5": "Home Form PPG (L5)",
    "a_ppg_5": "Away Form PPG (L5)",
    "ppg_5_diff": "Form PPG Diff (L5)",
    "h_ppg_10": "Home Form PPG (L10)",
    "a_ppg_10": "Away Form PPG (L10)",
    "h_home_ppg_8": "Home Venue PPG (L8)",
    "a_away_ppg_8": "Away Road PPG (L8)",
    "h_gf_5": "Home Goals Scored (L5)",
    "h_ga_5": "Home Goals Allowed (L5)",
    "a_gf_5": "Away Goals Scored (L5)",
    "a_ga_5": "Away Goals Allowed (L5)",
    "h_gf_10": "Home Goals Scored (L10)",
    "h_ga_10": "Home Goals Allowed (L10)",
    "a_gf_10": "Away Goals Scored (L10)",
    "a_ga_10": "Away Goals Allowed (L10)",
    "h_xg_5": "Home xG Created (L5)",
    "h_xga_5": "Home xG Allowed (L5)",
    "a_xg_5": "Away xG Created (L5)",
    "a_xga_5": "Away xG Allowed (L5)",
    "h_xg_10": "Home xG Created (L10)",
    "h_xga_10": "Home xG Allowed (L10)",
    "a_xg_10": "Away xG Created (L10)",
    "a_xga_10": "Away xG Allowed (L10)",
    "xg_diff_5": "Net xG Diff (L5)",
    "xg_diff_10": "Net xG Diff (L10)",
    "combined_xg_5": "Combined Match xG Pace (L5)",
    "combined_xg_10": "Combined Match xG Pace (L10)",
    "combined_goals_5": "Combined Goals Pace (L5)",
    "combined_goals_10": "Combined Goals Pace (L10)",
    "h_xg_overperf_10": "Home Finishing vs xG (L10)",
    "a_xg_overperf_10": "Away Finishing vs xG (L10)",
    "h_sot_5": "Home Shots on Target (L5)",
    "a_sot_5": "Away Shots on Target (L5)",
    "h_sot_against_5": "Home SOT Allowed (L5)",
    "a_sot_against_5": "Away SOT Allowed (L5)",
    "h_shots_5": "Home Shots (L5)",
    "a_shots_5": "Away Shots (L5)",
    "h_corners_5": "Home Corners (L5)",
    "a_corners_5": "Away Corners (L5)",
    "h_btts_rate_10": "Home BTTS Rate (L10)",
    "a_btts_rate_10": "Away BTTS Rate (L10)",
    "combined_btts_rate_10": "Combined BTTS Rate (L10)",
    "h_over25_rate_10": "Home Over 2.5 Rate (L10)",
    "a_over25_rate_10": "Away Over 2.5 Rate (L10)",
    "combined_over25_rate_10": "Combined Over 2.5 Rate (L10)",
    "h_cs_rate_10": "Home Clean Sheet Rate (L10)",
    "a_cs_rate_10": "Away Clean Sheet Rate (L10)",
    "h_fts_rate_10": "Home Failed-to-Score (L10)",
    "a_fts_rate_10": "Away Failed-to-Score (L10)",
    "h_rest_days": "Home Rest Days",
    "a_rest_days": "Away Rest Days",
    "rest_diff": "Rest Days Advantage",
    "h_games_14d": "Home Fixture Load (14d)",
    "a_games_14d": "Away Fixture Load (14d)",
    "league_avg_goals": "League Scoring Environment",
    "h2h_avg_goals": "H2H Avg Total Goals",
    "mkt_prob_h": "Vegas Home Implied %",
    "mkt_prob_d": "Vegas Draw Implied %",
    "mkt_prob_a": "Vegas Away Implied %",
    "mkt_prob_over25": "Vegas Over 2.5 Implied %",
}


def _make_logistic() -> LogisticRegression:
    """Compatible with both scikit-learn 1.6.x (Render Python 3.11) and 1.10+ (local)."""
    params = inspect.signature(LogisticRegression.__init__).parameters
    if "alpha" in params:
        return LogisticRegression(alpha=4.0, max_iter=500, random_state=42)
    return LogisticRegression(C=0.25, max_iter=500, random_state=42)


class DixonColesModel:
    """Time-decayed Dixon-Coles bivariate Poisson model for exact scoreline & total-goal distributions."""

    def __init__(self, half_life_days: float = 240.0, rho: float = -0.06) -> None:
        self.half_life_days = half_life_days
        self.rho = rho
        self.attack: dict[str, float] = {}
        self.defense: dict[str, float] = {}
        self.home_adv: float = 0.24
        self.base_rate: float = 0.28

    def fit(self, df: pd.DataFrame) -> "DixonColesModel":
        if df.empty:
            return self
        teams = sorted(set(df["home_team"]).union(set(df["away_team"])))
        idx_map = {t: i for i, t in enumerate(teams)}
        n_teams = len(teams)

        h_idx = df["home_team"].map(idx_map).to_numpy()
        a_idx = df["away_team"].map(idx_map).to_numpy()
        hg = 0.72 * df["home_goals"].to_numpy(dtype=float) + 0.28 * df["home_xg_eff"].fillna(df["home_goals"]).to_numpy(dtype=float)
        ag = 0.72 * df["away_goals"].to_numpy(dtype=float) + 0.28 * df["away_xg_eff"].fillna(df["away_goals"]).to_numpy(dtype=float)

        max_date = df["date"].max()
        days_ago = (max_date - df["date"]).dt.days.clip(lower=0).to_numpy(dtype=float)
        weights = np.exp(-np.log(2.0) * days_ago / self.half_life_days)
        weights = weights / np.mean(weights)

        x0 = np.zeros(2 * n_teams + 2, dtype=float)
        x0[-2] = 0.22
        x0[-1] = np.log(max(0.5, float(np.mean(ag))))
        l2 = 1.8

        def loss_and_grad(params: np.ndarray) -> tuple[float, np.ndarray]:
            att = params[:n_teams]
            dfn = params[n_teams : 2 * n_teams]
            ha = params[-2]
            mu = params[-1]

            eta_h = np.clip(mu + ha + att[h_idx] + dfn[a_idx], -2.5, 2.2)
            eta_a = np.clip(mu + att[a_idx] + dfn[h_idx], -2.5, 2.2)
            lam_h = np.exp(eta_h)
            lam_a = np.exp(eta_a)

            nll = np.sum(weights * ((lam_h - hg * eta_h) + (lam_a - ag * eta_a)))
            reg = 0.5 * l2 * (np.sum(att ** 2) + np.sum(dfn ** 2))

            dh = weights * (lam_h - hg)
            da = weights * (lam_a - ag)
            grad = np.zeros_like(params)
            np.add.at(grad[:n_teams], h_idx, dh)
            np.add.at(grad[:n_teams], a_idx, da)
            np.add.at(grad[n_teams : 2 * n_teams], a_idx, dh)
            np.add.at(grad[n_teams : 2 * n_teams], h_idx, da)
            grad[:n_teams] += l2 * att
            grad[n_teams : 2 * n_teams] += l2 * dfn
            grad[-2] = np.sum(dh)
            grad[-1] = np.sum(dh + da)
            return float(nll + reg), grad

        res = minimize(loss_and_grad, x0, jac=True, method="L-BFGS-B", options={"maxiter": 120})
        p = res.x
        att = p[:n_teams] - np.mean(p[:n_teams])
        dfn = p[n_teams : 2 * n_teams] - np.mean(p[n_teams : 2 * n_teams])
        self.attack = {t: float(att[i]) for i, t in enumerate(teams)}
        self.defense = {t: float(dfn[i]) for i, t in enumerate(teams)}
        self.home_adv = float(p[-2])
        self.base_rate = float(p[-1])
        return self

    def expected_goals(self, home: str, away: str, league_avg_goals: float | None = None) -> tuple[float, float]:
        att_h = self.attack.get(home, 0.0)
        def_h = self.defense.get(home, 0.0)
        att_a = self.attack.get(away, 0.0)
        def_a = self.defense.get(away, 0.0)
        lam_h = float(np.exp(np.clip(self.base_rate + self.home_adv + att_h + def_a, -1.5, 1.7)))
        lam_a = float(np.exp(np.clip(self.base_rate + att_a + def_h, -1.5, 1.7)))
        if league_avg_goals and not np.isnan(league_avg_goals):
            base_tot = np.exp(self.base_rate + self.home_adv) + np.exp(self.base_rate)
            scale = np.clip(0.55 + 0.45 * (league_avg_goals / max(1.8, base_tot)), 0.85, 1.18)
            lam_h *= scale
            lam_a *= scale
        return float(np.clip(lam_h, 0.25, 4.2)), float(np.clip(lam_a, 0.2, 3.8))

    def score_matrix(self, lam_h: float, lam_a: float, max_goals: int = 8) -> np.ndarray:
        g = np.arange(max_goals + 1)
        mat = np.outer(poisson.pmf(g, lam_h), poisson.pmf(g, lam_a))
        rho = self.rho
        mat[0, 0] *= max(0.05, 1.0 - lam_h * lam_a * rho)
        mat[0, 1] *= max(0.05, 1.0 + lam_h * rho)
        mat[1, 0] *= max(0.05, 1.0 + lam_a * rho)
        mat[1, 1] *= max(0.05, 1.0 - rho)
        mat = np.clip(mat, 0.0, None)
        mat /= np.sum(mat)
        return mat

    def predict_distribution(self, home: str, away: str, league_avg_goals: float | None = None) -> dict[str, Any]:
        lam_h, lam_a = self.expected_goals(home, away, league_avg_goals)
        return self.distribution_from_lambdas(lam_h, lam_a)

    def distribution_from_lambdas(self, lam_h: float, lam_a: float) -> dict[str, Any]:
        mat = self.score_matrix(lam_h, lam_a, max_goals=8)
        n = mat.shape[0]
        p_h = float(np.sum(np.tril(mat, k=-1)))
        p_d = float(np.sum(np.diag(mat)))
        p_a = float(np.sum(np.triu(mat, k=1)))
        p_btts = float(np.sum(mat[1:, 1:]))

        total_probs: dict[int, float] = {k: 0.0 for k in range(6)}
        for i in range(n):
            for j in range(n):
                tot = i + j
                total_probs[tot if tot <= 4 else 5] += float(mat[i, j])

        p_o15 = 1.0 - (total_probs[0] + total_probs[1])
        p_o25 = 1.0 - (total_probs[0] + total_probs[1] + total_probs[2])
        p_o35 = 1.0 - (total_probs[0] + total_probs[1] + total_probs[2] + total_probs[3])
        p_o45 = total_probs[5]

        scores = [
            {"score": f"{i}-{j}", "prob": round(float(mat[i, j]) * 100, 1)}
            for i in range(6) for j in range(6)
        ]
        scores.sort(key=lambda x: x["prob"], reverse=True)

        return {
            "lambda_home": round(lam_h, 2),
            "lambda_away": round(lam_a, 2),
            "expected_total_goals": round(lam_h + lam_a, 2),
            "home_win_prob": float(np.clip(p_h, 0.02, 0.96)),
            "draw_prob": float(np.clip(p_d, 0.02, 0.60)),
            "away_win_prob": float(np.clip(p_a, 0.02, 0.96)),
            "btts_prob": float(np.clip(p_btts, 0.05, 0.95)),
            "over_15_prob": float(np.clip(p_o15, 0.05, 0.98)),
            "over_25_prob": float(np.clip(p_o25, 0.05, 0.95)),
            "over_35_prob": float(np.clip(p_o35, 0.02, 0.90)),
            "over_45_prob": float(np.clip(p_o45, 0.01, 0.80)),
            "goal_distribution": [
                {"goals": "0", "prob": round(total_probs[0] * 100, 1)},
                {"goals": "1", "prob": round(total_probs[1] * 100, 1)},
                {"goals": "2", "prob": round(total_probs[2] * 100, 1)},
                {"goals": "3", "prob": round(total_probs[3] * 100, 1)},
                {"goals": "4", "prob": round(total_probs[4] * 100, 1)},
                {"goals": "5+", "prob": round(total_probs[5] * 100, 1)},
            ],
            "top_scorelines": scores[:5],
        }


def _make_classifiers() -> dict[str, Any]:
    """Lightweight scikit-learn model zoo (fast & safe within Render 512MB RAM)."""
    return {
        "Decision Tree": Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("clf", DecisionTreeClassifier(max_depth=4, min_samples_leaf=45, random_state=42)),
        ]),
        "Random Forest": Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("clf", RandomForestClassifier(n_estimators=160, max_depth=7, min_samples_leaf=22, random_state=42, n_jobs=2)),
        ]),
        "HistGB Boost": Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("clf", HistGradientBoostingClassifier(
                max_iter=150, max_depth=4, max_leaf_nodes=12, learning_rate=0.04,
                min_samples_leaf=35, l2_regularization=3.0, random_state=42,
            )),
        ]),
        "GradBoost": Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("clf", GradientBoostingClassifier(
                n_estimators=130, max_depth=3, learning_rate=0.04, subsample=0.8,
                min_samples_leaf=30, random_state=42,
            )),
        ]),
        "Logistic Reg": Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("sc", StandardScaler()),
            ("clf", _make_logistic()),
        ]),
    }


def _simulate_1x2_roi(probs: np.ndarray, y_true: np.ndarray, test_df: pd.DataFrame, edge_thresh: float = 0.05) -> dict[str, Any]:
    bets = wins = 0
    profit = 0.0
    oh = test_df["odds_home"].to_numpy(dtype=float)
    od = test_df["odds_draw"].to_numpy(dtype=float)
    oa = test_df["odds_away"].to_numpy(dtype=float)
    for i in range(len(y_true)):
        odds_arr = [oh[i], od[i], oa[i]]
        if any(np.isnan(odds_arr)) or any(o <= 1.02 for o in odds_arr):
            continue
        raw = [1.0 / o for o in odds_arr]
        s = sum(raw)
        imp = [r / s for r in raw]
        edges = [probs[i, k] - imp[k] for k in range(3)]
        best_k = int(np.argmax(edges))
        if edges[best_k] >= edge_thresh:
            bets += 1
            if int(y_true[i]) == best_k:
                wins += 1
                profit += odds_arr[best_k] - 1.0
            else:
                profit -= 1.0
    return {
        "bets": bets, "wins": wins,
        "win_rate": round(100.0 * wins / bets, 1) if bets else 0.0,
        "profit_units": round(profit, 2),
        "roi_edge5_pct": round(100.0 * profit / bets, 2) if bets else 0.0,
    }


def _simulate_binary_roi(probs: np.ndarray, y_true: np.ndarray, odds_yes: np.ndarray, odds_no: np.ndarray, edge_thresh: float = 0.05) -> dict[str, Any]:
    bets = wins = 0
    profit = 0.0
    for i in range(len(y_true)):
        oy, on = odds_yes[i], odds_no[i]
        if np.isnan(oy) or np.isnan(on) or oy <= 1.02 or on <= 1.02:
            continue
        ry, rn = 1.0 / oy, 1.0 / on
        imp_y = ry / (ry + rn)
        imp_n = 1.0 - imp_y
        py, pn = float(probs[i]), 1.0 - float(probs[i])
        if (py - imp_y) >= edge_thresh and (py - imp_y) >= (pn - imp_n):
            bets += 1
            if int(y_true[i]) == 1:
                wins += 1
                profit += oy - 1.0
            else:
                profit -= 1.0
        elif (pn - imp_n) >= edge_thresh:
            bets += 1
            if int(y_true[i]) == 0:
                wins += 1
                profit += on - 1.0
            else:
                profit -= 1.0
    return {
        "bets": bets, "wins": wins,
        "win_rate": round(100.0 * wins / bets, 1) if bets else 0.0,
        "profit_units": round(profit, 2),
        "roi_edge5_pct": round(100.0 * profit / bets, 2) if bets else 0.0,
    }


def _extract_feature_importance(model_pipeline: Pipeline, feature_names: list[str], top_k: int = 12) -> list[dict[str, Any]]:
    clf = model_pipeline.named_steps["clf"]
    if hasattr(clf, "feature_importances_"):
        raw = np.asarray(clf.feature_importances_, dtype=float)
    elif hasattr(clf, "coef_"):
        raw = np.mean(np.abs(np.asarray(clf.coef_, dtype=float)), axis=0)
    else:
        return []
    total = float(np.sum(raw)) or 1.0
    norm = raw / total * 100.0
    pairs = sorted(zip(feature_names, norm), key=lambda x: x[1], reverse=True)[:top_k]
    return [{"feature": f, "label": FEATURE_LABELS.get(f, f), "importance_pct": round(float(v), 2)} for f, v in pairs]


def _extract_decision_tree_rules(tree_pipeline: Pipeline, feature_names: list[str], class_names: list[str]) -> list[str]:
    clf = tree_pipeline.named_steps["clf"]
    pretty_names = [FEATURE_LABELS.get(f, f) for f in feature_names]
    txt = export_text(clf, feature_names=pretty_names, decimals=2, max_depth=3)
    for idx, cname in enumerate(class_names):
        txt = txt.replace(f"class: {idx}", f"→ {cname}")
    return [line for line in txt.splitlines() if line.strip()][:28]


class SoccerModelSuite:
    def __init__(self) -> None:
        self.dixon_coles = DixonColesModel()
        self.final_models_1x2: dict[str, Any] = {}
        self.final_models_ou25: dict[str, Any] = {}
        self.final_models_btts: dict[str, Any] = {}
        self.best_1x2_name: str = "Blended Ensemble"
        self.best_ou25_name: str = "Blended Ensemble"
        self.best_btts_name: str = "Blended Ensemble"
        self.backtest_report: dict[str, Any] = {}

    def run_tournament_and_fit(self, feat_df: pd.DataFrame) -> dict[str, Any]:
        valid = feat_df[(feat_df["min_team_matches"] >= 3) & (feat_df["source"] == "football-data")].copy()
        valid["y_1x2"] = valid["result"].map({"H": 0, "D": 1, "A": 2}).astype(int)
        valid["y_ou25"] = valid["over25"].astype(int)
        valid["y_btts"] = valid["btts"].astype(int)

        train_df = valid[valid["season"].isin(["2324", "2425"])].copy()
        test_df = valid[valid["season"].isin(["2526", "2627"])].copy()

        X_tr_s, X_te_s = train_df[STATS_FEATURES], test_df[STATS_FEATURES]
        X_tr_a, X_te_a = train_df[ALL_FEATURES], test_df[ALL_FEATURES]

        y1_tr, y1_te = train_df["y_1x2"].to_numpy(), test_df["y_1x2"].to_numpy()
        yo_tr, yo_te = train_df["y_ou25"].to_numpy(), test_df["y_ou25"].to_numpy()
        yb_tr, yb_te = train_df["y_btts"].to_numpy(), test_df["y_btts"].to_numpy()

        dc_bt = DixonColesModel().fit(train_df)
        dc_1x2 = np.zeros((len(test_df), 3))
        dc_ou = np.zeros(len(test_df))
        dc_btts = np.zeros(len(test_df))
        for i, row in enumerate(test_df.itertuples(index=False)):
            d = dc_bt.predict_distribution(row.home_team, row.away_team, row.league_avg_goals)
            dc_1x2[i] = [d["home_win_prob"], d["draw_prob"], d["away_win_prob"]]
            dc_ou[i] = d["over_25_prob"]
            dc_btts[i] = d["btts_prob"]

        # --- 1. WINNER (1X2) ---
        winner_probs: dict[str, np.ndarray] = {"Dixon-Coles": dc_1x2}
        stats_1x2 = _make_classifiers()
        for name, pipe in stats_1x2.items():
            pipe.fit(X_tr_s, y1_tr)
            p = np.clip(pipe.predict_proba(X_te_s), 1e-4, 1 - 1e-4)
            p /= p.sum(axis=1, keepdims=True)
            winner_probs[name] = p

        hgb_o_1x2 = _make_classifiers()["HistGB Boost"].fit(X_tr_a, y1_tr)
        p_hgb_o = np.clip(hgb_o_1x2.predict_proba(X_te_a), 1e-4, 1 - 1e-4)
        p_hgb_o /= p_hgb_o.sum(axis=1, keepdims=True)
        winner_probs["HistGB + Vegas"] = p_hgb_o

        lr_o_1x2 = _make_classifiers()["Logistic Reg"].fit(X_tr_a, y1_tr)
        p_lr_o = np.clip(lr_o_1x2.predict_proba(X_te_a), 1e-4, 1 - 1e-4)
        p_lr_o /= p_lr_o.sum(axis=1, keepdims=True)
        winner_probs["Logistic + Vegas"] = p_lr_o

        p_se_1x2 = (
            0.30 * winner_probs["Random Forest"]
            + 0.25 * winner_probs["Logistic Reg"]
            + 0.25 * winner_probs["HistGB Boost"]
            + 0.20 * dc_1x2
        )
        p_se_1x2 /= p_se_1x2.sum(axis=1, keepdims=True)
        winner_probs["Stats Ensemble"] = p_se_1x2

        p_bl_1x2 = 0.50 * p_lr_o + 0.25 * p_hgb_o + 0.25 * p_se_1x2
        p_bl_1x2 /= p_bl_1x2.sum(axis=1, keepdims=True)
        winner_probs["Blended Ensemble"] = p_bl_1x2

        p_mkt_1x2 = np.clip(test_df[["mkt_prob_h", "mkt_prob_d", "mkt_prob_a"]].to_numpy(dtype=float), 1e-4, 1 - 1e-4)
        p_mkt_1x2 /= p_mkt_1x2.sum(axis=1, keepdims=True)

        winner_results = []
        for name, p in list(winner_probs.items()) + [("Vegas Closing Line", p_mkt_1x2)]:
            ll = float(log_loss(y1_te, p, labels=[0, 1, 2]))
            bs = float(np.mean(np.sum((p - np.eye(3)[y1_te]) ** 2, axis=1)))
            acc = float(accuracy_score(y1_te, np.argmax(p, axis=1))) * 100.0
            roi = _simulate_1x2_roi(p, y1_te, test_df, edge_thresh=0.05)
            winner_results.append({
                "model_name": name,
                "uses_odds": name in ("HistGB + Vegas", "Logistic + Vegas", "Blended Ensemble", "Vegas Closing Line"),
                "is_baseline": name == "Vegas Closing Line",
                "log_loss": round(ll, 4), "brier": round(bs, 4), "accuracy_pct": round(acc, 1), **roi,
            })
        winner_results.sort(key=lambda x: x["log_loss"])

        # --- 2. TOTAL GOALS (O/U 2.5) ---
        totals_probs: dict[str, np.ndarray] = {"Dixon-Coles": dc_ou}
        stats_ou = _make_classifiers()
        for name, pipe in stats_ou.items():
            pipe.fit(X_tr_s, yo_tr)
            totals_probs[name] = np.clip(pipe.predict_proba(X_te_s)[:, 1], 1e-4, 1 - 1e-4)

        hgb_o_ou = _make_classifiers()["HistGB Boost"].fit(X_tr_a, yo_tr)
        p_hgb_ou = np.clip(hgb_o_ou.predict_proba(X_te_a)[:, 1], 1e-4, 1 - 1e-4)
        totals_probs["HistGB + Vegas"] = p_hgb_ou

        lr_o_ou = _make_classifiers()["Logistic Reg"].fit(X_tr_a, yo_tr)
        p_lr_ou = np.clip(lr_o_ou.predict_proba(X_te_a)[:, 1], 1e-4, 1 - 1e-4)
        totals_probs["Logistic + Vegas"] = p_lr_ou

        p_se_ou = 0.30 * totals_probs["Random Forest"] + 0.25 * dc_ou + 0.25 * totals_probs["HistGB Boost"] + 0.20 * totals_probs["Logistic Reg"]
        totals_probs["Stats Ensemble"] = p_se_ou
        totals_probs["Blended Ensemble"] = 0.55 * p_lr_ou + 0.25 * p_hgb_ou + 0.20 * p_se_ou

        p_mkt_ou = np.clip(test_df["mkt_prob_over25"].to_numpy(dtype=float), 1e-4, 1 - 1e-4)
        o_over = test_df["odds_over25"].to_numpy(dtype=float)
        o_under = test_df["odds_under25"].to_numpy(dtype=float)

        totals_results = []
        for name, p in list(totals_probs.items()) + [("Vegas Closing Line", p_mkt_ou)]:
            ll = float(log_loss(yo_te, p))
            bs = float(brier_score_loss(yo_te, p))
            acc = float(accuracy_score(yo_te, (p >= 0.5).astype(int))) * 100.0
            roi = _simulate_binary_roi(p, yo_te, o_over, o_under, edge_thresh=0.045)
            totals_results.append({
                "model_name": name,
                "uses_odds": name in ("HistGB + Vegas", "Logistic + Vegas", "Blended Ensemble", "Vegas Closing Line"),
                "is_baseline": name == "Vegas Closing Line",
                "log_loss": round(ll, 4), "brier": round(bs, 4), "accuracy_pct": round(acc, 1), **roi,
            })
        totals_results.sort(key=lambda x: x["log_loss"])

        # --- 3. BTTS ---
        btts_probs: dict[str, np.ndarray] = {"Dixon-Coles": dc_btts}
        stats_btts = _make_classifiers()
        for name, pipe in stats_btts.items():
            pipe.fit(X_tr_s, yb_tr)
            btts_probs[name] = np.clip(pipe.predict_proba(X_te_s)[:, 1], 1e-4, 1 - 1e-4)

        hgb_o_bt = _make_classifiers()["HistGB Boost"].fit(X_tr_a, yb_tr)
        p_hgb_bt = np.clip(hgb_o_bt.predict_proba(X_te_a)[:, 1], 1e-4, 1 - 1e-4)
        btts_probs["HistGB + Vegas"] = p_hgb_bt

        lr_o_bt = _make_classifiers()["Logistic Reg"].fit(X_tr_a, yb_tr)
        p_lr_bt = np.clip(lr_o_bt.predict_proba(X_te_a)[:, 1], 1e-4, 1 - 1e-4)
        btts_probs["Logistic + Vegas"] = p_lr_bt

        p_se_bt = 0.30 * btts_probs["Random Forest"] + 0.25 * dc_btts + 0.25 * btts_probs["Logistic Reg"] + 0.20 * btts_probs["HistGB Boost"]
        btts_probs["Stats Ensemble"] = p_se_bt
        btts_probs["Blended Ensemble"] = 0.45 * p_lr_bt + 0.25 * p_hgb_bt + 0.30 * p_se_bt

        syn_yes = np.full(len(yb_te), 1.80)
        syn_no = np.full(len(yb_te), 2.02)
        btts_results = []
        for name, p in btts_probs.items():
            ll = float(log_loss(yb_te, p))
            bs = float(brier_score_loss(yb_te, p))
            acc = float(accuracy_score(yb_te, (p >= 0.5).astype(int))) * 100.0
            roi = _simulate_binary_roi(p, yb_te, syn_yes, syn_no, edge_thresh=0.06)
            btts_results.append({
                "model_name": name,
                "uses_odds": name in ("HistGB + Vegas", "Logistic + Vegas", "Blended Ensemble"),
                "is_baseline": False,
                "log_loss": round(ll, 4), "brier": round(bs, 4), "accuracy_pct": round(acc, 1), **roi,
            })
        btts_results.sort(key=lambda x: x["log_loss"])

        def pick_best(rows: list[dict]) -> tuple[dict, dict]:
            non_base = [r for r in rows if not r["is_baseline"]]
            pure_stats = [r for r in non_base if not r["uses_odds"]]
            return non_base[0], pure_stats[0]

        best_w, best_w_stats = pick_best(winner_results)
        best_o, best_o_stats = pick_best(totals_results)
        best_b, best_b_stats = pick_best(btts_results)

        self.best_1x2_name = best_w["model_name"]
        self.best_ou25_name = best_o["model_name"]
        self.best_btts_name = best_b["model_name"]

        def avg_importance(m_dict: dict[str, Pipeline]) -> list[dict]:
            rf_i = {x["feature"]: x["importance_pct"] for x in _extract_feature_importance(m_dict["Random Forest"], STATS_FEATURES, len(STATS_FEATURES))}
            gb_i = {x["feature"]: x["importance_pct"] for x in _extract_feature_importance(m_dict["GradBoost"], STATS_FEATURES, len(STATS_FEATURES))}
            dt_i = {x["feature"]: x["importance_pct"] for x in _extract_feature_importance(m_dict["Decision Tree"], STATS_FEATURES, len(STATS_FEATURES))}
            combined = [
                {"feature": f, "label": FEATURE_LABELS.get(f, f), "importance_pct": round((rf_i.get(f, 0) * 0.45 + gb_i.get(f, 0) * 0.40 + dt_i.get(f, 0) * 0.15), 2)}
                for f in STATS_FEATURES
            ]
            combined.sort(key=lambda x: x["importance_pct"], reverse=True)
            return combined[:12]

        feat_imp = {
            "winner": avg_importance(stats_1x2),
            "totals": avg_importance(stats_ou),
            "btts": avg_importance(stats_btts),
        }

        tree_rules = {
            "winner": _extract_decision_tree_rules(stats_1x2["Decision Tree"], STATS_FEATURES, ["Home Win", "Draw", "Away Win"]),
            "totals": _extract_decision_tree_rules(stats_ou["Decision Tree"], STATS_FEATURES, ["Under 2.5", "Over 2.5"]),
            "btts": _extract_decision_tree_rules(stats_btts["Decision Tree"], STATS_FEATURES, ["BTTS No", "BTTS Yes"]),
        }

        league_breakdown = []
        p_best_w = winner_probs[self.best_1x2_name]
        p_best_o = totals_probs[self.best_ou25_name]
        p_best_b = btts_probs[self.best_btts_name]
        for lg in sorted(test_df["league"].unique()):
            mask = (test_df["league"] == lg).to_numpy()
            if mask.sum() < 20:
                continue
            league_breakdown.append({
                "league": lg,
                "matches": int(mask.sum()),
                "winner_acc": round(float(accuracy_score(y1_te[mask], np.argmax(p_best_w[mask], axis=1))) * 100, 1),
                "totals_acc": round(float(accuracy_score(yo_te[mask], (p_best_o[mask] >= 0.5).astype(int))) * 100, 1),
                "btts_acc": round(float(accuracy_score(yb_te[mask], (p_best_b[mask] >= 0.5).astype(int))) * 100, 1),
                "avg_goals": round(float(test_df.loc[mask, "total_goals"].mean()), 2),
                "btts_rate": round(float(test_df.loc[mask, "btts"].mean()) * 100, 1),
                "over25_rate": round(float(test_df.loc[mask, "over25"].mean()) * 100, 1),
            })

        # --- REFIT FINAL MODELS ON FULL 4 SEASONS ---
        self.dixon_coles = DixonColesModel().fit(feat_df)
        X_fs, X_fa = valid[STATS_FEATURES], valid[ALL_FEATURES]
        y1_f, yo_f, yb_f = valid["y_1x2"].to_numpy(), valid["y_ou25"].to_numpy(), valid["y_btts"].to_numpy()

        self.final_models_1x2 = _make_classifiers()
        for pipe in self.final_models_1x2.values():
            pipe.fit(X_fs, y1_f)
        self.final_models_1x2["HistGB + Vegas"] = _make_classifiers()["HistGB Boost"].fit(X_fa, y1_f)
        self.final_models_1x2["Logistic + Vegas"] = _make_classifiers()["Logistic Reg"].fit(X_fa, y1_f)

        self.final_models_ou25 = _make_classifiers()
        for pipe in self.final_models_ou25.values():
            pipe.fit(X_fs, yo_f)
        self.final_models_ou25["HistGB + Vegas"] = _make_classifiers()["HistGB Boost"].fit(X_fa, yo_f)
        self.final_models_ou25["Logistic + Vegas"] = _make_classifiers()["Logistic Reg"].fit(X_fa, yo_f)

        self.final_models_btts = _make_classifiers()
        for pipe in self.final_models_btts.values():
            pipe.fit(X_fs, yb_f)
        self.final_models_btts["HistGB + Vegas"] = _make_classifiers()["HistGB Boost"].fit(X_fa, yb_f)
        self.final_models_btts["Logistic + Vegas"] = _make_classifiers()["Logistic Reg"].fit(X_fa, yb_f)

        self.backtest_report = {
            "train_seasons": ["2023-24", "2024-25"],
            "test_seasons": ["2025-26", "2026-27 (YTD)"],
            "total_dataset_matches": int(len(feat_df)),
            "train_matches": int(len(train_df)),
            "test_matches": int(len(test_df)),
            "best_models": {
                "winner": best_w,
                "winner_pure_stats": best_w_stats,
                "totals": best_o,
                "totals_pure_stats": best_o_stats,
                "btts": best_b,
                "btts_pure_stats": best_b_stats,
            },
            "leaderboards": {
                "winner": winner_results,
                "totals": totals_results,
                "btts": btts_results,
            },
            "feature_importance": feat_imp,
            "decision_tree_rules": tree_rules,
            "league_breakdown": league_breakdown,
        }
        return self.backtest_report

    def predict_fixture(self, home: str, away: str, feat_dict: dict[str, float]) -> dict[str, Any]:
        xs = pd.DataFrame([{k: feat_dict[k] for k in STATS_FEATURES}])
        xa = pd.DataFrame([{k: feat_dict[k] for k in ALL_FEATURES}])

        dc = self.dixon_coles.predict_distribution(home, away, feat_dict.get("league_avg_goals"))
        dc_1x2 = np.array([dc["home_win_prob"], dc["draw_prob"], dc["away_win_prob"]])

        votes_1x2: dict[str, list[float]] = {"Dixon-Coles": [round(float(x) * 100, 1) for x in dc_1x2]}
        raw_1x2: dict[str, np.ndarray] = {"Dixon-Coles": dc_1x2}
        for name, pipe in self.final_models_1x2.items():
            inp = xa if name in ("HistGB + Vegas", "Logistic + Vegas") else xs
            p = np.clip(pipe.predict_proba(inp)[0], 1e-4, 1 - 1e-4)
            p /= p.sum()
            raw_1x2[name] = p
            votes_1x2[name] = [round(float(x) * 100, 1) for x in p]

        se_1x2 = 0.30 * raw_1x2["Random Forest"] + 0.25 * raw_1x2["Logistic Reg"] + 0.25 * raw_1x2["HistGB Boost"] + 0.20 * dc_1x2
        se_1x2 /= se_1x2.sum()
        raw_1x2["Stats Ensemble"] = se_1x2
        votes_1x2["Stats Ensemble"] = [round(float(x) * 100, 1) for x in se_1x2]

        bl_1x2 = 0.50 * raw_1x2["Logistic + Vegas"] + 0.25 * raw_1x2["HistGB + Vegas"] + 0.25 * se_1x2
        bl_1x2 /= bl_1x2.sum()
        raw_1x2["Blended Ensemble"] = bl_1x2
        votes_1x2["Blended Ensemble"] = [round(float(x) * 100, 1) for x in bl_1x2]

        raw_ou: dict[str, float] = {"Dixon-Coles": dc["over_25_prob"]}
        for name, pipe in self.final_models_ou25.items():
            inp = xa if name in ("HistGB + Vegas", "Logistic + Vegas") else xs
            raw_ou[name] = float(np.clip(pipe.predict_proba(inp)[0, 1], 0.03, 0.97))
        se_ou = 0.30 * raw_ou["Random Forest"] + 0.25 * raw_ou["Dixon-Coles"] + 0.25 * raw_ou["HistGB Boost"] + 0.20 * raw_ou["Logistic Reg"]
        raw_ou["Stats Ensemble"] = se_ou
        raw_ou["Blended Ensemble"] = 0.55 * raw_ou["Logistic + Vegas"] + 0.25 * raw_ou["HistGB + Vegas"] + 0.20 * se_ou

        raw_btts: dict[str, float] = {"Dixon-Coles": dc["btts_prob"]}
        for name, pipe in self.final_models_btts.items():
            inp = xa if name in ("HistGB + Vegas", "Logistic + Vegas") else xs
            raw_btts[name] = float(np.clip(pipe.predict_proba(inp)[0, 1], 0.03, 0.97))
        se_bt = 0.30 * raw_btts["Random Forest"] + 0.25 * raw_btts["Dixon-Coles"] + 0.25 * raw_btts["Logistic Reg"] + 0.20 * raw_btts["HistGB Boost"]
        raw_btts["Stats Ensemble"] = se_bt
        raw_btts["Blended Ensemble"] = 0.45 * raw_btts["Logistic + Vegas"] + 0.25 * raw_btts["HistGB + Vegas"] + 0.30 * se_bt

        final_1x2 = raw_1x2.get(self.best_1x2_name, bl_1x2)
        final_ou25 = raw_ou.get(self.best_ou25_name, raw_ou["Blended Ensemble"])
        final_btts = raw_btts.get(self.best_btts_name, raw_btts["Blended Ensemble"])

        scale = float(np.clip(1.0 + (final_ou25 - dc["over_25_prob"]) * 0.75, 0.78, 1.25))
        cal_dist = self.dixon_coles.distribution_from_lambdas(dc["lambda_home"] * scale, dc["lambda_away"] * scale)

        return {
            "home_win_prob": round(float(final_1x2[0]), 4),
            "draw_prob": round(float(final_1x2[1]), 4),
            "away_win_prob": round(float(final_1x2[2]), 4),
            "btts_prob": round(float(final_btts), 4),
            "over_15_prob": round(float(cal_dist["over_15_prob"]), 4),
            "over_25_prob": round(float(final_ou25), 4),
            "over_35_prob": round(float(cal_dist["over_35_prob"]), 4),
            "over_45_prob": round(float(cal_dist["over_45_prob"]), 4),
            "expected_home_goals": cal_dist["lambda_home"],
            "expected_away_goals": cal_dist["lambda_away"],
            "expected_total_goals": cal_dist["expected_total_goals"],
            "goal_distribution": cal_dist["goal_distribution"],
            "top_scorelines": cal_dist["top_scorelines"],
            "models_used": {
                "winner": self.best_1x2_name,
                "totals": self.best_ou25_name,
                "btts": self.best_btts_name,
            },
            "model_votes": {
                "winner": votes_1x2,
                "over25": {k: round(v * 100, 1) for k, v in raw_ou.items()},
                "btts": {k: round(v * 100, 1) for k, v in raw_btts.items()},
            },
        }
