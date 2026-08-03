#!/usr/bin/env python3
"""PSA10 Radar — 日文宝可梦 PSA10 卡牌低估扫描器

pipeline:  crawl-pops  →  crawl-prices  →  report
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from psa10radar import db, gemrate, snkrdunk, recommend, report  # noqa: E402

ROOT = Path(__file__).parent
DB = ROOT / "data" / "psa10.sqlite"


def years_arg(s):
    if "-" in s:
        a, b = s.split("-")
        return list(range(int(a), int(b) + 1))
    return [int(x) for x in s.split(",")]


def cmd_crawl_pops(args):
    async def run():
        async with gemrate.GemRate() as g:
            conn = db.connect(DB)
            for year in args.years:
                sets = await g.sets_for_year(year)
                print(f"[{year}] {len(sets)} Pokemon Japanese sets")
                for s in sets:
                    if args.require_code and not s["code"]:
                        continue
                    sid = db.upsert_set(conn, s["year"], s["name"], s["code"],
                                        s["total_graded"], s["total_gems"])
                    cards = await g.cards_for_set(s["year"], s["name"])
                    for c in cards:
                        db.upsert_card(conn, sid, c["number"], c["name"], c["parallel"],
                                       c["pop10"], c["pop9"], c["pop_total"])
                    conn.commit()
                    print(f"  {s['code'] or '??':>6}  {s['name'][:60]:60}  {len(cards)} cards")
    asyncio.run(run())


def cmd_crawl_prices(args):
    conn = db.connect(DB)
    tier_sql, params = "", [args.min_pop, f"-{args.refresh_days} days"]
    if args.tiers:
        tiers = [t.strip() for t in args.tiers.split(",")]
        tier_sql = f" AND c.parallel IN ({','.join('?' * len(tiers))})"
        params += tiers
    rows = conn.execute(f"""
        SELECT c.id, c.number, c.name, c.parallel, c.pop10, s.code
        FROM cards c JOIN sets s ON s.id = c.set_id
        WHERE s.code IS NOT NULL AND c.pop10 >= ?
          AND c.id NOT IN (SELECT card_id FROM prices WHERE fetched_at > datetime('now', ?)){tier_sql}
        ORDER BY c.pop10 DESC LIMIT ?""", params + [args.limit]).fetchall()
    print(f"fetching PSA10 quotes for {len(rows)} cards (min_pop={args.min_pop})")
    hit = 0
    for i, r in enumerate(rows, 1):
        q = snkrdunk.psa10_quote(r["code"], r["number"], r["parallel"])
        if q:
            db.insert_price(conn, r["id"], q["min_ask"], q["median_ask"],
                            q["n_listings"], q["sample_title"], q["sample_link"])
            hit += 1
            print(f"  [{i}/{len(rows)}] {r['code']} {r['number']:>7} pop10={r['pop10']:<6} "
                  f"¥{q['min_ask']:,} ({q['n_listings']} asks)  {r['name'][:24]}")
        else:
            db.insert_price(conn, r["id"], None, None, 0, None, None)
            print(f"  [{i}/{len(rows)}] {r['code']} {r['number']:>7} pop10={r['pop10']:<6} no listing")
    print(f"done: {hit}/{len(rows)} cards have live PSA10 asks")


def cmd_crawl_sales(args):
    conn = db.connect(DB)
    rows = conn.execute("""
        SELECT p.id AS price_id, p.card_id, p.sample_link, c.pop10, s.code, c.number, c.name
        FROM prices p JOIN cards c ON c.id = p.card_id JOIN sets s ON s.id = c.set_id
        WHERE p.id IN (SELECT max(id) FROM prices GROUP BY card_id)
          AND p.sample_link IS NOT NULL
          AND c.pop10 >= ? ORDER BY (p.sold_median_90d IS NOT NULL), c.pop10 DESC LIMIT ?""",
        (args.min_pop, args.limit)).fetchall()
    print(f"fetching sold histories for {len(rows)} cards")
    hit = 0
    for i, r in enumerate(rows, 1):
        try:
            h = snkrdunk.sold_history(r["sample_link"])
        except Exception as e:
            print(f"  [{i}] error: {e}")
            continue
        if h:
            db.update_sales(conn, r["price_id"], h)
            if h.get("trades"):
                db.insert_trades(conn, r["card_id"], h["trades"])
            if h.get("sold_median_90d"):
                hit += 1
        if i % 40 == 0:
            print(f"  {i}/{len(rows)} ({hit} with sales)", flush=True)
    print(f"done: {hit}/{len(rows)} cards have 90d PSA10 sales")


def cmd_export(args):
    import json
    conn = db.connect(DB)
    rows = [dict(r) for r in db.latest_prices(conn)]
    all_cards = [dict(r) for r in conn.execute(
        "SELECT c.parallel, c.pop10, c.name, c.pop_total, s.code AS set_code FROM cards c JOIN sets s ON s.id=c.set_id WHERE s.code IS NOT NULL")]
    char_pop = recommend.char_popularity(all_cards)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    cards = []
    for r in rows:
        if not (r["min_ask"] or r["sold_median_90d"]):
            continue
        tier = recommend.tier_of(r)
        s90, s30 = r["sold_median_90d"], r["sold_median_30d"]
        trend = round((s30 - s90) / s90 * 100, 1) if s30 and s90 else None
        cards.append({
            "id": r["card_id"], "set": r["set_name"].replace("Pokemon Japanese ", ""),
            "code": r["set_code"], "num": r["number"], "name": r["name"],
            "tier": tier, "year": r["year"],
            "pop10": r["pop10"], "popTotal": r["pop_total"],
            "gemRate": round(r["pop10"] / r["pop_total"], 3) if r["pop_total"] else None,
            "charPop": char_pop.get(recommend.char_key(r["name"]), 0),
            "ask": r["min_ask"], "askN": r["n_listings"],
            "sold90": s90, "sold90N": r["sold_n_90d"], "sold30": s30,
            "trendPct": trend, "lastSold": r["sold_last_at"],
            "catalogId": r["catalog_id"], "img": r["image_url"], "link": r["sample_link"],
            "series": [[t["sold_at"][:10], t["price"]] for t in conn.execute(
                "SELECT sold_at, price FROM trades WHERE card_id=? ORDER BY sold_at DESC LIMIT 60",
                (r["card_id"],))][::-1] or None,
        })
    (out_dir / "cards.json").write_text(json.dumps(cards, ensure_ascii=False), encoding="utf-8")

    with_sales = [c for c in cards if c["sold90"] and c["sold90N"] >= 3]
    boards = {
        "generated": __import__("datetime").datetime.utcnow().isoformat() + "Z",
        "gainers": sorted([c for c in with_sales if c["trendPct"] is not None],
                          key=lambda c: -c["trendPct"])[:50],
        "losers": sorted([c for c in with_sales if c["trendPct"] is not None],
                         key=lambda c: c["trendPct"])[:50],
        "mostTraded": sorted(with_sales, key=lambda c: -(c["sold90N"] or 0))[:50],
        "topValue": sorted(with_sales, key=lambda c: -(c["sold90"] or 0))[:50],
    }
    try:
        scored, models, cutoffs, unmodeled = recommend.score(
            rows, min_pop10=10, min_listings=2, scarce=True, all_cards=all_cards)
        idx = {c["id"]: c for c in cards}
        boards["scarceValue"] = [
            {**idx[s.row["card_id"]], "expected": round(s.expected), "ratio": round(s.ratio, 2)}
            for s in scored[:50] if s.row["card_id"] in idx]
        boards["scarceList"] = [idx[r["card_id"]] for _, r in unmodeled[:80] if r["card_id"] in idx]
    except Exception as e:
        print("screener skipped:", e)
    (out_dir / "boards.json").write_text(json.dumps(boards, ensure_ascii=False), encoding="utf-8")
    print(f"exported {len(cards)} cards ({len(with_sales)} with sales) -> {out_dir}")


def cmd_report(args):
    conn = db.connect(DB)
    rows = [dict(r) for r in db.latest_prices(conn) if r["min_ask"]]
    all_cards = [dict(r) for r in conn.execute(
        "SELECT c.parallel, c.pop10, c.name, c.pop_total, s.code AS set_code FROM cards c JOIN sets s ON s.id=c.set_id WHERE s.code IS NOT NULL")]
    tiers = [t.strip() for t in args.tiers.split(",")] if args.tiers else None
    min_pop = args.min_pop if args.min_pop is not None else (10 if args.scarce else 50)
    scored, models, cutoffs, unmodeled = recommend.score(
        rows, min_pop10=min_pop, min_price=args.min_price,
        min_listings=args.min_listings, max_pop10=args.max_pop,
        scarce=args.scarce, all_cards=all_cards, scarce_tiers=tiers,
        scarce_percentile=args.scarce_pct)
    if cutoffs:
        print("  数据驱动的稀缺阈值 (P%d):" % args.scarce_pct,
              {t: int(v) for t, v in cutoffs.items()})
    suffix = "-scarce" if (args.scarce or args.max_pop) else ""
    out = ROOT / "reports" / f"psa10-radar{suffix}-{__import__('datetime').date.today()}.html"
    out.write_text(report.render(scored, models, top_n=args.top, min_ratio=args.min_ratio,
                                 scarce=args.scarce or bool(args.max_pop), cutoffs=cutoffs,
                                 unmodeled=unmodeled),
                   encoding="utf-8")
    for m in models:
        state = (f"log(p)={m.beta[0]:.2f}{m.beta[1]:+.3f}·log(pop10){m.beta[2]:+.3f}·log(total){m.beta[3]:+.3f}·log(age){m.beta[4]:+.3f}·log(人气) R²={m.r2:.2f}"
                 if m.used else f"skipped ({m.reason})")
        print(f"  tier {m.tier:30} n={m.n:<4} {state}")
    for s in scored[:args.top_stdout]:
        r = s.row
        print(f"  ×{s.ratio:4.1f}  {r['set_code'] or '?':>6} {r['number']:>7} {s.tier[:12]:12} "
              f"pop10={r['pop10']:<7,} ¥{r['min_ask']:>9,} (期望 ¥{s.expected:>9,.0f})  {r['name'][:24]}")
    print(f"report: {out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("crawl-pops", help="爬取 GemRate 的 PSA 存世量（按年份）")
    p.add_argument("--years", type=years_arg, required=True, help="如 2022-2025 或 2023,2024")
    p.add_argument("--require-code", action="store_true", default=True)
    p.set_defaults(func=cmd_crawl_pops)

    p = sub.add_parser("crawl-prices", help="抓取 SNKRDUNK 当前 PSA10 在售价")
    p.add_argument("--min-pop", type=int, default=50, help="只查 PSA10 存世 ≥ N 的卡")
    p.add_argument("--limit", type=int, default=500)
    p.add_argument("--refresh-days", type=int, default=3, help="N 天内查过的卡跳过")
    p.add_argument("--tiers", type=str, default=None, help="逗号分隔，只抓这些档位")
    p.set_defaults(func=cmd_crawl_prices)

    p = sub.add_parser("crawl-sales", help="抓取 PSA10 真实成交历史（中位价/笔数/趋势）")
    p.add_argument("--min-pop", type=int, default=10)
    p.add_argument("--limit", type=int, default=800)
    p.set_defaults(func=cmd_crawl_sales)

    p = sub.add_parser("export", help="导出静态行情 JSON 包（App 数据源）")
    p.add_argument("--out", type=str, default="export")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("report", help="估值排名并生成 HTML 报告")
    p.add_argument("--scarce", action="store_true",
                   help="稀缺模式：只列高罕档位中 pop10 低于该档数据分位数的卡")
    p.add_argument("--scarce-pct", type=int, default=25, help="稀缺分位数（默认 P25）")
    p.add_argument("--tiers", type=str, default=None,
                   help='逗号分隔的高罕档位（默认 "Special Art Rare,Super Rare,Ultra Rare,Ssr,S,Promo"（可自行加 Art Rare））')
    p.add_argument("--max-pop", type=int, default=None,
                   help="手动上限（一般用 --scarce 的数据驱动阈值即可）")
    p.add_argument("--min-pop", type=int, default=None, help="默认 50；--scarce 时默认 10")
    p.add_argument("--min-price", type=int, default=1500)
    p.add_argument("--min-listings", type=int, default=2)
    p.add_argument("--min-ratio", type=float, default=1.0)
    p.add_argument("--top", type=int, default=150)
    p.add_argument("--top-stdout", type=int, default=15)
    p.set_defaults(func=cmd_report)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
