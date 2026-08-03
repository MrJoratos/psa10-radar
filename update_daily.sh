#!/usr/bin/env bash
# PokeQuote 每日行情更新：刷新价格/成交 → 导出静态包 → 推送数据仓库
set -e
cd "$(dirname "$0")"
LOG=data/update-$(date +%F).log
{
  echo "=== $(date -Iseconds) refresh prices"
  python3 cli.py crawl-prices --min-pop 10 --limit 1500 --refresh-days 3
  echo "=== refresh sales"
  python3 cli.py crawl-sales --limit 1200
  echo "=== export"
  python3 cli.py export --out ../pokequote-data
  cd ../pokequote-data
  git add -A && git commit -m "market update $(date -Iseconds)" && git push
  echo "=== done $(date -Iseconds)"
} >> "$LOG" 2>&1
