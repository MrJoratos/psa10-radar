"""Valuation model: flag PSA10 cards priced clearly below their scarcity tier.

Naive "price vs PSA10 pop" fails for modern chase cards: population is
endogenous (popular cards get graded MORE and cost more), so supply and demand
are entangled and the fitted slope collapses to ~0.

We disentangle them with three factors, all from data we already crawl:

    log(price) = a + b*log(pop10) + c*log(pop_total) + d*log(1 + age_years)

`pop_total` (all submissions) proxies collector attention/demand; `pop10`
given that attention proxies true gem supply; `age` absorbs era effects
(newer sets carry a hype premium per unit of population). Empirically on the
2022-2025 JP sample this yields theory-consistent signs (b<0, c>0) with R²
0.23-0.55 on the tiers that matter.

Models are fitted per rarity tier (parallel); only tiers where the model
explains prices (n >= MIN_TIER_N, R² >= MIN_R2, b < 0) produce
recommendations — commodity tiers priced at the grading-cost floor would only
emit noise. Screening tool, not a return predictor.
"""
import math
import statistics
from collections import defaultdict
from dataclasses import dataclass

MIN_TIER_N = 30
MIN_R2 = 0.15
TRIM_SIGMA = 2.5
THIS_YEAR = 2026


@dataclass
class Scored:
    row: dict
    tier: str
    expected: float
    ratio: float


@dataclass
class TierModel:
    tier: str
    n: int
    beta: tuple          # (a, b_pop10, c_total, d_age)
    r2: float
    used: bool
    reason: str = ""


def _ols(X, y):
    """OLS with intercept via normal equations + gaussian elimination."""
    n = len(X)
    Xa = [[1.0, *x] for x in X]
    k = len(Xa[0])
    A = [[sum(Xa[r][i] * Xa[r][j] for r in range(n)) for j in range(k)]
         + [sum(Xa[r][i] * y[r] for r in range(n))] for i in range(k)]
    for i in range(k):
        p = max(range(i, k), key=lambda r: abs(A[r][i]))
        A[i], A[p] = A[p], A[i]
        if abs(A[i][i]) < 1e-9:
            return None
        for r in range(k):
            if r != i:
                f = A[r][i] / A[i][i]
                A[r] = [a - f * b for a, b in zip(A[r], A[i])]
    beta = [A[i][k] / A[i][i] for i in range(k)]
    yhat = [sum(b * x for b, x in zip(beta, Xa[r])) for r in range(n)]
    ybar = sum(y) / n
    ssr = sum((yi - yh) ** 2 for yi, yh in zip(y, yhat))
    sst = sum((yi - ybar) ** 2 for yi in y) or 1e-9
    return beta, 1 - ssr / sst


def _features(r):
    return (math.log(r["pop10"]), math.log(r["pop_total"]),
            math.log(1 + THIS_YEAR - r["year"]))


def _fit_trimmed(X, y):
    fit = _ols(X, y)
    if fit is None:
        return None
    beta, _ = fit
    resid = [yi - (beta[0] + sum(b * x for b, x in zip(beta[1:], xi)))
             for xi, yi in zip(X, y)]
    sd = statistics.pstdev(resid) or 1.0
    keep = [i for i, e in enumerate(resid) if abs(e) <= TRIM_SIGMA * sd]
    if len(keep) >= 10:
        fit = _ols([X[i] for i in keep], [y[i] for i in keep]) or fit
    return fit


def score(rows, min_pop10=100, min_price=1000, min_listings=2):
    usable = [dict(r) for r in rows
              if r["pop10"] >= min_pop10 and r["pop_total"]
              and (r["min_ask"] or 0) >= min_price and r["n_listings"] >= min_listings]
    tiers = defaultdict(list)
    for r in usable:
        tiers[r["parallel"] or "Base"].append(r)

    models, scored = [], []
    for tier, trows in sorted(tiers.items(), key=lambda kv: -len(kv[1])):
        X = [_features(r) for r in trows]
        y = [math.log(r["min_ask"]) for r in trows]
        if len(X) < MIN_TIER_N:
            models.append(TierModel(tier, len(X), (), 0, False, f"n<{MIN_TIER_N}"))
            continue
        fit = _fit_trimmed(X, y)
        if fit is None:
            models.append(TierModel(tier, len(X), (), 0, False, "singular"))
            continue
        beta, r2 = fit
        if r2 < MIN_R2 or beta[1] >= 0:
            models.append(TierModel(tier, len(X), tuple(beta), r2, False,
                                    f"R²={r2:.2f}" if r2 < MIN_R2 else "b>=0"))
            continue
        models.append(TierModel(tier, len(X), tuple(beta), r2, True))
        for r, xi in zip(trows, X):
            expected = math.exp(beta[0] + sum(b * x for b, x in zip(beta[1:], xi)))
            scored.append(Scored(row=r, tier=tier, expected=expected,
                                 ratio=expected / r["min_ask"]))

    scored.sort(key=lambda s: s.ratio, reverse=True)
    return scored, models
