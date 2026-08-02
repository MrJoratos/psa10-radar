"""Valuation model: flag PSA10 cards priced clearly below their scarcity tier.

Naive "price vs PSA10 pop" fails for modern chase cards: population is
endogenous (popular cards get graded MORE and cost more), so supply and demand
are entangled and the fitted slope collapses to ~0.

We disentangle them with four factors, all from data we already crawl:

    log(price) = a + b*log(pop10) + c*log(pop_total) + d*log(1 + age_years)
                   + e*log(1 + char_pop)

`pop_total` (all submissions) proxies attention on the card; `char_pop` — the
character's aggregate submissions across ALL its cards in the database (own
card excluded) — proxies Pokemon/trainer popularity as revealed by the same
market (Pikachu 843k vs a filler mon's hundreds); `pop10` given attention
proxies true gem supply; `age` absorbs era effects. Empirically on the
2022-2025 JP sample this yields theory-consistent signs (b<0, c>0) with R²
0.23-0.55 on the tiers that matter.

Models are fitted per rarity tier (parallel); only tiers where the model
explains prices (n >= MIN_TIER_N, R² >= MIN_R2, b < 0) produce
recommendations — commodity tiers priced at the grading-cost floor would only
emit noise. Screening tool, not a return predictor.
"""
import math
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass

_SUFFIX = re.compile(r"\s+(EX|ex|V|VMAX|VSTAR|GX)$")


def char_key(name: str) -> str:
    """Normalize a card name to its character (strip mechanic suffixes)."""
    n = name
    while True:
        m = _SUFFIX.search(n)
        if not m:
            break
        n = n[:m.start()]
    return n.strip().lower()


def char_popularity(all_cards) -> dict[str, int]:
    """Character -> aggregate submissions across all their cards (market
    revealed preference; no external poll data needed)."""
    agg = defaultdict(int)
    for r in all_cards:
        if r.get("name") and r.get("pop_total"):
            agg[char_key(r["name"])] += r["pop_total"]
    return agg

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
    beta: tuple          # (a, b_pop10, c_total, d_age, e_charpop)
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


def _features(r, char_pop):
    own = char_pop.get(char_key(r["name"]), 0) - (r["pop_total"] or 0)
    return (math.log(r["pop10"]), math.log(r["pop_total"]),
            math.log(1 + THIS_YEAR - r["year"]), math.log(1 + max(own, 0)))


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


HIGH_RARITY_TIERS = ["Special Art Rare", "Super Rare", "Ultra Rare", "Ssr", "S", "Promo"]


def tier_of(r):
    """Promo sets (code *-P) form their own scarcity cohort regardless of the
    campaign-name 'parallel' values GemRate assigns them — promos are
    distribution-limited by nature and belong in the scarce universe."""
    if (r.get("set_code") or "").endswith("-P"):
        return "Promo"
    return r.get("parallel") or "Base"


def scarce_cutoffs(all_cards, tiers, percentile=25, floor=10):
    """Data-driven per-tier scarcity thresholds: a card is scarce iff its
    pop10 is below the tier's Pn computed over the FULL card database
    (not just priced cards, avoiding selection bias). Tier distributions
    differ by an order of magnitude (e.g. SAR P25≈770 vs UR P25≈54), so a
    single hand-picked number would be meaningless."""
    from collections import defaultdict
    # quantiles are computed over the sub-distribution above the liquidity
    # floor: promo pops are tiny (pool P25=3), and a cutoff below tradeable
    # population would select only untouchable cards
    pops = defaultdict(list)
    for r in all_cards:
        t = tier_of(r)
        if t in tiers and r["pop10"] >= floor:
            pops[t].append(r["pop10"])
    out = {}
    for t, xs in pops.items():
        if len(xs) >= 20:
            out[t] = statistics.quantiles(xs, n=100)[percentile - 1]
    return out


def score(rows, min_pop10=100, min_price=1000, min_listings=2, max_pop10=None,
          scarce=False, all_cards=None, scarce_tiers=None, scarce_percentile=25):
    """scarce mode: models are fitted on the full sample, but only HIGH-RARITY
    cards below their tier's data-driven pop10 percentile are ranked. High-
    rarity restriction matters: a common with low PSA10 pop is merely
    ungraded (endless raw supply), not scarce."""
    char_pop = char_popularity(all_cards or rows)
    cutoffs = {}
    if scarce:
        scarce_tiers = scarce_tiers or HIGH_RARITY_TIERS
        cutoffs = scarce_cutoffs(all_cards or rows, scarce_tiers, scarce_percentile,
                                 floor=min_pop10)
    usable = [dict(r) for r in rows
              if r["pop10"] >= min_pop10 and r["pop_total"]
              and (r["min_ask"] or 0) >= min_price and r["n_listings"] >= min_listings]
    tiers = defaultdict(list)
    for r in usable:
        tiers[tier_of(r)].append(r)

    models, scored, unmodeled = [], [], []
    for tier, trows in sorted(tiers.items(), key=lambda kv: -len(kv[1])):
        X = [_features(r, char_pop) for r in trows]
        y = [math.log(r["min_ask"]) for r in trows]
        def collect_unmodeled():
            if not scarce or tier not in cutoffs:
                return
            for r in trows:
                if r["pop10"] <= cutoffs[tier]:
                    r["char_pop"] = char_pop.get(char_key(r["name"]), 0)
                    unmodeled.append((tier, r))
        if len(X) < MIN_TIER_N:
            models.append(TierModel(tier, len(X), (), 0, False, f"n<{MIN_TIER_N}"))
            collect_unmodeled()
            continue
        fit = _fit_trimmed(X, y)
        if fit is None:
            models.append(TierModel(tier, len(X), (), 0, False, "singular"))
            collect_unmodeled()
            continue
        beta, r2 = fit
        if r2 < MIN_R2 or beta[1] >= 0:
            models.append(TierModel(tier, len(X), tuple(beta), r2, False,
                                    f"R²={r2:.2f}" if r2 < MIN_R2 else "b>=0"))
            collect_unmodeled()
            continue
        models.append(TierModel(tier, len(X), tuple(beta), r2, True))
        for r, xi in zip(trows, X):
            if max_pop10 is not None and r["pop10"] > max_pop10:
                continue
            if scarce and (tier not in cutoffs or r["pop10"] > cutoffs[tier]):
                continue
            expected = math.exp(beta[0] + sum(b * x for b, x in zip(beta[1:], xi)))
            r["char_pop"] = char_pop.get(char_key(r["name"]), 0)
            scored.append(Scored(row=r, tier=tier, expected=expected,
                                 ratio=expected / r["min_ask"]))

    scored.sort(key=lambda s: s.ratio, reverse=True)
    unmodeled.sort(key=lambda tr: tr[1]["min_ask"])
    return scored, models, cutoffs, unmodeled
