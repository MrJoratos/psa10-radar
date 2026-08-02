# PSA10 Radar 🎯

**English** | [中文](README.zh-CN.md)

**Find undervalued Japanese Pokémon PSA10 cards: crawl real PSA populations and live market prices, then rank cards whose price is clearly low for their scarcity tier.**

```
┌─────────────┐     ┌──────────────┐     ┌───────────────┐     ┌─────────────┐
│  GemRate     │     │  SNKRDUNK    │     │  Valuation     │     │  HTML       │
│  PSA10 pop   │ ──▶ │  live PSA10  │ ──▶ │  log-log model │ ──▶ │  report     │
│  (Playwright)│     │  asks (API)  │     │  + residuals   │     │  + CLI      │
└─────────────┘     └──────────────┘     └───────────────┘     └─────────────┘
```

## How it works

1. **Population** — [GemRate](https://www.gemrate.com) mirrors the PSA Population Report (the PSA site itself is login-walled). A Playwright crawler enumerates every *Pokemon Japanese* set by year and extracts per-card data embedded in the pages: card number, name, parallel, PSA10 count (`gems`), and the full grade histogram.
2. **Prices** — [SNKRDUNK](https://snkrdunk.com) (Japan's largest graded-card marketplace) exposes a public search API. Listing titles carry `[<SET-CODE> <NUM>/<TOTAL>]` (e.g. `[SV5K 095/071]`), so `"<set_code> <number> psa10"` plus strict title verification pins down one exact card — no JP/EN name translation needed. Parallels (Base vs mirror vs Master Ball mirror) are discriminated via Japanese title markers, since the same card number can differ 10× in price across parallels.
3. **Model** — across the collected universe, price vs. PSA10 population follows a rough power law. We fit `log(price) = a + b·log(pop10) + c·log(pop_total) + d·log(1+age) + e·log(1+char_pop)` per rarity tier with outlier-trimmed least squares (pop_total proxies card attention, char_pop — the character's aggregate submissions across all their cards — proxies Pokemon/trainer popularity as revealed by the market itself, age absorbs era premium); a card's **undervaluation ratio** = model-expected price ÷ actual lowest ask. Ratios far above 1 mean "priced well below what this scarcity tier normally commands".
4. **Report** — a self-contained sortable HTML table: population, current ask, expected price, ratio, listing count, direct marketplace links.

## Usage

```bash
pip install -r requirements.txt
python3 -m playwright install chromium

# 1. crawl PSA populations for release years 2022-2025
python3 cli.py crawl-pops --years 2022-2025

# 2. fetch current PSA10 asks (cards with pop10 >= 100)
python3 cli.py crawl-prices --min-pop 100 --limit 1000

# 3. rank & render the report
python3 cli.py report --min-pop 100 --min-listings 2
# -> reports/psa10-radar-YYYY-MM-DD.html
```

Prices are cached in SQLite (`data/psa10.sqlite`); re-runs skip cards fetched within `--refresh-days` (default 3), so the pipeline is resumable and incremental.

## Reading the report

| Column | Meaning |
|--------|---------|
| PSA10 pop | Total PSA10 slabs in existence (supply) |
| Current ask | Lowest live PSA10 asking price on SNKRDUNK (JPY) |
| Expected | Price the fitted power law predicts for this population |
| Ratio | Expected ÷ actual — **the undervaluation score** |
| Asks | Number of verified live listings (liquidity check) |

**This is a screening tool, not a return predictor.** Population measures *supply* only; a low price can be justified by weak demand (minor character, unpopular set). Treat the ranking as a candidate list for human judgment.

- **Promo cards** (`*-P` sets) form their own scarcity cohort: they are distribution-limited by nature (event/campaign/tournament prizes). Promo listing titles use the slash-less `[S-P 208]` format, matched separately; promo pricing is idiosyncratic, so they appear in the transparent no-model list rather than getting fake model expectations.

## Politeness & scope

- Both crawlers rate-limit themselves (2.5 s/page on GemRate, 1.5 s/request on SNKRDUNK) and cache aggressively.
- Data is fetched for personal research use; respect the source sites' terms of service.
- Currently covers sets whose PSA set name contains a set code (SV/S/SM eras — the bulk of the graded Japanese market). Vintage sets without codes are stored but skipped by the price fetcher.

## License

MIT
