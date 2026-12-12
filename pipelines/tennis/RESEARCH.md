# Tennis model research (ATP tour + Challenger + WTA, 2010-2026)

Walk-forward, no leakage: warm-up 2010-12 | train 2013-21 | validation 2022 | **test 2023 → Nov 2026 (47,941 matches)**.
All features are computed from matches played *before* each match.

## Winner model
| | log-loss | accuracy |
|---|---|---|
| coin flip | 0.6931 | 50% |
| higher ranked wins | 0.6428 | 62.4% |
| Elo only | 0.6384 | 63.6% |
| **full model** | **0.6199** | **65.1%** (ATP 65.9 · WTA 66.5 · Challenger 64.1) |

Calibration is tight: when the model says 70-80% the player wins 74-75%; 80-90% → 85%; 90%+ → 93%.

## What stats matter (permutation importance, log-loss increase when scrambled)
1. **Return points won** (opponent-adjusted, surface-blended) +0.0084
2. Age +0.0073 · 3. Ranking points +0.0056 · 4. Elo (overall) +0.0052
5. **Serve points won** +0.0050 · 6. **Surface Elo** +0.0023 · 7. Serve sample size +0.0020 · 8. Surface experience +0.0013
9. Minutes played last 7 days (fatigue) +0.0007 · 10. Last-10 win rate +0.0006

Feature-group results (test): serve/return stats alone = 64.0% accuracy, Elo alone = 63.6%, ranking alone = 62.5%.
Removing a group costs: profile (age/height/hand) +0.0036, rank +0.0029, serve/return +0.0020, fatigue +0.0011,
form +0.0006, h2h +0.0003, serve detail (aces/DF/1st-in) +0.0003, tourney history +0.0001, break-point stats ~0.
**Takeaway:** return quality and overall serve+return strength drive results; Elo/rank mostly overlap with them.
H2H and tournament history add little *predictive* signal once ratings are known (they are mostly noise or already
captured by surface Elo), so they are shown as context, not as strong drivers.

## Sets / games (Markov point model with day-form random effects)
Pure iid-point Markov chains badly over-predict competitive sets (47% both-win-a-set vs 36% actual) because players have
good/bad days. Integrating relative form (σ=0.05) and conditions (σ=0.035) fixes it. Totals depend on
best-of (dominant), tour level, gender, combined serve strength and combined return strength.

| target (test) | baseline | direct GBM | Markov | blend |
|---|---|---|---|---|
| both players win a set, log-loss | 0.6552 | 0.6473 | 0.6480 | **0.6470** |
| total games MAE | 5.46 | **4.98** | 5.02 | 4.99 |
| P(A wins set 1), log-loss | 0.6488 (match prob) | - | **0.6445** | - |

Totals and both-win-set are close to their base rates: these are **small-edge markets** and should be judged
against sportsbook lines, not on raw accuracy.
