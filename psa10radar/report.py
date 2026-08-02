"""Self-contained HTML report for the recommendation ranking."""
import html
from datetime import date

CSS = """
:root { color-scheme: light dark; --hot:#d33; --accent:#2b7de9; }
body { font-family: -apple-system, "Segoe UI", "Hiragino Sans", "Noto Sans JP", sans-serif;
       margin: 2rem auto; max-width: 1200px; padding: 0 1rem; }
h1 { font-size: 1.5rem; } .sub { opacity:.75; margin-bottom:1.2rem; }
table { border-collapse: collapse; width: 100%; font-size: .92rem; }
th, td { padding: .45rem .6rem; border-bottom: 1px solid rgba(128,128,128,.25); text-align: left; }
th { cursor: pointer; user-select: none; white-space: nowrap; position: sticky; top: 0;
     background: Canvas; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
tr:hover { background: rgba(43,125,233,.08); }
.ratio-hi { color: var(--hot); font-weight: 700; }
.pill { font-size:.78rem; padding:.1rem .45rem; border-radius:.6rem;
        background: rgba(43,125,233,.15); white-space: nowrap; }
.note { margin-top: 1.4rem; font-size:.85rem; opacity:.7; line-height:1.5; }
a { color: var(--accent); text-decoration: none; }
"""

JS = """
document.querySelectorAll('th[data-k]').forEach(th => th.addEventListener('click', () => {
  const tb = th.closest('table').querySelector('tbody');
  const i = th.cellIndex, num = th.classList.contains('num');
  const dir = th.dataset.dir = th.dataset.dir === 'asc' ? 'desc' : 'asc';
  [...tb.rows].sort((a, b) => {
    let x = a.cells[i].dataset.v ?? a.cells[i].textContent, y = b.cells[i].dataset.v ?? b.cells[i].textContent;
    if (num) { x = +x; y = +y; }
    return (x > y ? 1 : x < y ? -1 : 0) * (dir === 'asc' ? 1 : -1);
  }).forEach(r => tb.appendChild(r));
}));
"""


def render(scored, models, top_n=100, min_ratio=1.0) -> str:
    rows_html = []
    for i, s in enumerate([s for s in scored if s.ratio >= min_ratio][:top_n], 1):
        r = s.row
        card = f"{html.escape(r['name'])} <span class='pill'>{html.escape(r['set_code'] or '?')} {html.escape(r['number'])}</span>"
        ratio_cls = "ratio-hi" if s.ratio >= 2 else ""
        link = f"<a href='{html.escape(r['sample_link'] or '#')}' target='_blank' rel='noopener'>listing</a>"
        rows_html.append(
            f"<tr><td class='num'>{i}</td><td>{card}</td>"
            f"<td>{html.escape(s.tier)}</td>"
            f"<td>{html.escape(r['set_name'].replace('Pokemon Japanese ', ''))}</td>"
            f"<td class='num' data-v='{r['pop10']}'>{r['pop10']:,}</td>"
            f"<td class='num' data-v='{r['pop_total']}'>{r['pop_total']:,}</td>"
            f"<td class='num' data-v='{r['min_ask']}'>¥{r['min_ask']:,}</td>"
            f"<td class='num' data-v='{s.expected:.0f}'>¥{s.expected:,.0f}</td>"
            f"<td class='num {ratio_cls}' data-v='{s.ratio:.3f}'>×{s.ratio:.2f}</td>"
            f"<td class='num' data-v='{r['n_listings']}'>{r['n_listings']}</td>"
            f"<td>{link}</td></tr>")

    model_lines = []
    for m in models:
        state = (f"log(price) = {m.beta[0]:.2f} {m.beta[1]:+.3f}·log(pop10) {m.beta[2]:+.3f}·log(popTotal) {m.beta[3]:+.3f}·log(age), R²={m.r2:.2f}"
                 if m.used else f"未启用（{m.reason}）")
        model_lines.append(f"<li><b>{html.escape(m.tier)}</b> (n={m.n}): {state}</li>")

    return f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PSA10 Radar — 低估卡牌推荐 {date.today()}</title><style>{CSS}</style></head><body>
<h1>🎯 PSA10 Radar — 日文宝可梦 PSA10 低估卡牌推荐</h1>
<div class="sub">生成于 {date.today()} · 数据源: GemRate 存世量 + SNKRDUNK 在售最低价 ·
供需双因子模型：log(price) = a + b·log(PSA10存世) + c·log(总送评量)，按稀有度档分别拟合（含发行年龄因子）</div>
<table><thead><tr>
<th class="num" data-k>#</th><th data-k>卡牌</th><th data-k>稀有度档</th><th data-k>系列</th>
<th class="num" data-k>PSA10 存世</th><th class="num" data-k>总送评</th><th class="num" data-k>当前最低价</th>
<th class="num" data-k>模型期望价</th><th class="num" data-k>低估倍数</th>
<th class="num" data-k>在售数</th><th>链接</th>
</tr></thead><tbody>{''.join(rows_html)}</tbody></table>
<div class="note">
<p>低估倍数 = 模型期望价 ÷ 当前最低在售价。模型用总送评量代理需求热度、PSA10 枚数代理金标供给，
按稀有度档分别拟合（含发行年龄因子），仅在模型有解释力（R² 达标、供给系数为负）的档位输出推荐：</p>
<ul>{''.join(model_lines)}</ul>
<p>价格低也可能有模型看不到的原因，榜单是<b>人工判断的候选清单</b>，不构成收益预测。
点击表头可排序。价格为 SNKRDUNK 在售最低 ask（日元），非成交价。</p>
</div><script>{JS}</script></body></html>"""
