"""Valuation model: flag PSA10 cards priced clearly below their scarcity tier.

Naive "price vs PSA10 pop" fails for modern chase cards: population is
endogenous (popular cards get graded MORE and cost more), so supply and demand
are entangled and the fitted slope collapses to ~0.

We disentangle them with two factors, both from the pop report itself:

    log(price) = a + b*log(pop10) + c*log(pop_total)

`pop_total` (all submissions) proxies collector attention/demand; `pop10`
given that attention proxies the true supply of gem copies. Empirically (JP
SV-era sample) this flips the coefficients to the theory-consistent signs
(b<0, c>0) with R² up to ~0.5 on chase tiers.

Models are fitted per rarity tier (parallel), and only tiers where the model
actually explains prices (n >= MIN_TIER_N, R² >= MIN_R2) produce
recommendations — commodity tiers priced at the grading-cost floor would only
emit noise.

Screening tool, not a return predictor: rankings are candidates for human
judgment.
"""
import math
import statistics
from collections import defaultdict
from dataclasses import dataclass

MIN_TIER_N = 30
MIN_R2 = 0.15
TRIM_SIGMA = 2.5


@dataclass
class Scored:
    row: dict
    tier: str
    expected: float     # model-expected price (JPY)
    ratio: float        # expected / actual  (>1 = undervalued vs tier peers)


@dataclass
class TierModel:
    tier: str
    n: int
    a: float
    b: float            # coefficient on log(pop10)  — supply, expect < 0
    c: float            # coefficient on log(pop_total) — demand, expect > 0
    r2: float
    used: bool
    reason: str = ""


def _ols2(data):
    """OLS y = a + b*x1 + c*x2 via normal equations. data: [(x1, x2, y)]."""
    n = len(data)
    sx1 = sum(d[0] for d in data); sx2 = sum(d[1] for d in data); sy = sum(d[2] for d in data)
    m = [[n, sx1, sx2, sy],
         [sx1, sum(d[0] ** 2 for d in data), sum(d[0] * d[1] for d in data), sum(d[0] * d[2] for d in data)],
         [sx2, sum(d[0] * d[1] for d in data), sum(d[1] ** 2 for d in data), sum(d[1] * d[2] for d in data)]]
    for i in range(3):
        p = max(range(i, 3), key=lambda r: abs(m[r][i]))
        m[i], m[p] = m[p], m[i]
        if abs(m[i][i]) < 1e-9:
            return None
        for r in range(3):
            if r != i:
                f = m[r][i] / m[i][i]
                m[r] = [x - f * y for x, y in zip(m[r], m[i])]
    a, b, c = (m[i][3] / m[i][i] for i in range(3))
    yhat = [a + b * d[0] + c * d[1] for d in data]
    ybar = sy / n
    ssr = sum((d[2] - yh) ** 2 for d, yh in zip(data, yhat))
    sst = sum((d[2] - ybar) ** 2 for d in data) or 1e-9
    return a, b, c, 1 - ssr / sst


def _fit_trimmed(data):
    fit = _ols2(data)
    if fit is None:
        return None
    a, b, c, _ = fit
    resid = [d[2] - (a + b * d[0] + c * d[1]) for d in data]
    sd = statistics.pstdev(resid) or 1.0
    kept = [d for d, e in zip(data, resid) if abs(e) <= TRIM_SIGMA * sd]
    if len(kept) >= 10:
        fit = _ols2(kept) or fit
    return fit


def score(rows: list[dict], min_pop10=100, min_price=1000, min_listings=2
          ) -> tuple[list[Scored], list[TierModel]]:
    """rows: dicts from db.latest_prices()."""
    usable = [dict(r) for r in rows
              if r["pop10"] >= min_pop10 and (r["pop_total"] or 0) > r["pop10"] * 0
              and (r["min_ask"] or 0) >= min_price and r["n_listings"] >= min_listings
              and r["pop_total"]]
    tiers = defaultdict(list)
    for r in usable:
        tiers[r["parallel"] or "Base"].append(r)

    models, scored = [], []
    for tier, trows in sorted(tiers.items(), key=lambda kv: -len(kv[1])):
        data = [(math.log(r["pop10"]), math.log(r["pop_total"]), math.log(r["min_ask"]))
                for r in trows]
        if len(data) < MIN_TIER_N:
            models.append(TierModel(tier, len(data), 0, 0, 0, 0, False, f"n<{MIN_TIER_N}"))
            continue
        fit = _fit_trimmed(data)
        if fit is None:
            models.append(TierModel(tier, len(data), 0, 0, 0, 0, False, "singular"))
            continue
        a, b, c, r2 = fit
        if r2 < MIN_R2 or b >= 0:
            models.append(TierModel(tier, len(data), a, b, c, r2, False,
                                    f"R²={r2:.2f}" if r2 < MIN_R2 else "b>=0"))
            continue
        models.append(TierModel(tier, len(data), a, b, c, r2, True))
        for r in trows:
            expected = math.exp(a + b * math.log(r["pop10"]) + c * math.log(r["pop_total"]))
            scored.append(Scored(row=r, tier=tier, expected=expected,
                                 ratio=expected / r["min_ask"]))

    scored.sort(key=lambda s: s.ratio, reverse=True)
    return scored, models
