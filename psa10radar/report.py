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


def _unmodeled_table(unmodeled):
    if not unmodeled:
        return ""
    rows = []
    for i, (tier, r) in enumerate(unmodeled[:80], 1):
        gem = r["pop10"] / r["pop_total"] if r["pop_total"] else 1.0
        link = f"<a href='{html.escape(r['sample_link'] or '#')}' target='_blank' rel='noopener'>listing</a>"
        rows.append(
            f"<tr><td class='num'>{i}</td>"
            f"<td>{html.escape(r['name'])} <span class='pill'>{html.escape(r['set_code'] or '?')} {html.escape(r['number'])}</span></td>"
            f"<td>{html.escape(tier)}</td>"
            f"<td>{html.escape(r['set_name'].replace('Pokemon Japanese ', ''))}</td>"
            f"<td class='num' data-v='{r['pop10']}'>{r['pop10']:,}</td>"
            f"<td class='num' data-v='{gem:.3f}'>{gem:.0%}{' 💎' if gem <= 0.25 else ''}</td>"
            f"<td class='num' data-v='{r.get('char_pop', 0)}'>{(r.get('char_pop', 0)/1000):.0f}k</td>"
            f"<td class='num' data-v='{r['min_ask']}'>¥{r['min_ask']:,}</td>"
            f"<td class='num'>{r['n_listings']}</td><td>{link}</td></tr>")
    return ("<h2 style='font-size:1.15rem;margin-top:2rem'>📋 SR / UR / 色违等档：稀缺低价清单（无模型，按价格升序）</h2>"
            "<div class='sub'>这些高罕档位的价格与存世量拟合度不足（多贴近评级成本地板价），不给模型期望价，"
            "只列出稀缺池内的低价卡与金标率，供人工判断。</div>"
            "<table><thead><tr><th class='num'>#</th><th>卡牌</th><th>档位</th><th>系列</th>"
            "<th class='num'>PSA10 存世</th><th class='num'>金标率</th><th class='num'>角色人气</th><th class='num'>当前最低价</th>"
            "<th class='num'>在售数</th><th>链接</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>")


def render(scored, models, top_n=100, min_ratio=1.0, scarce=False, cutoffs=None, unmodeled=None) -> str:
    rows_html = []
    for i, s in enumerate([s for s in scored if s.ratio >= min_ratio][:top_n], 1):
        r = s.row
        card = f"{html.escape(r['name'])} <span class='pill'>{html.escape(r['set_code'] or '?')} {html.escape(r['number'])}</span>"
        ratio_cls = "ratio-hi" if s.ratio >= 2 else ""
        link = f"<a href='{html.escape(r['sample_link'] or '#')}' target='_blank' rel='noopener'>listing</a>"
        gem_rate = r["pop10"] / r["pop_total"] if r["pop_total"] else 1.0
        gem_cell = f"{gem_rate:.0%}" + (" 💎" if gem_rate <= 0.25 else "")
        cp = r.get("char_pop", 0)
        cp_cell = f"{cp/1000:.0f}k" if cp >= 1000 else str(cp)
        rows_html.append(
            f"<tr><td class='num'>{i}</td><td>{card}</td>"
            f"<td>{html.escape(s.tier)}</td>"
            f"<td>{html.escape(r['set_name'].replace('Pokemon Japanese ', ''))}</td>"
            f"<td class='num' data-v='{r['pop10']}'>{r['pop10']:,}</td>"
            f"<td class='num' data-v='{r['pop_total']}'>{r['pop_total']:,}</td>"
            f"<td class='num' data-v='{gem_rate:.3f}'>{gem_cell}</td>"
            f"<td class='num' data-v='{cp}'>{cp_cell}</td>"
            f"<td class='num' data-v='{r['min_ask']}'>¥{r['min_ask']:,}</td>"
            f"<td class='num' data-v='{s.expected:.0f}'>¥{s.expected:,.0f}</td>"
            f"<td class='num {ratio_cls}' data-v='{s.ratio:.3f}'>×{s.ratio:.2f}</td>"
            f"<td class='num' data-v='{r['n_listings']}'>{r['n_listings']}</td>"
            f"<td>{link}</td></tr>")

    model_lines = []
    for m in models:
        state = (f"log(price) = {m.beta[0]:.2f} {m.beta[1]:+.3f}·log(pop10) {m.beta[2]:+.3f}·log(popTotal) {m.beta[3]:+.3f}·log(age) {m.beta[4]:+.3f}·log(charPop), R²={m.r2:.2f}"
                 if m.used else f"未启用（{m.reason}）")
        model_lines.append(f"<li><b>{html.escape(m.tier)}</b> (n={m.n}): {state}</li>")

    return f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PSA10 Radar — {'稀缺低价' if scarce else '低估卡牌'}推荐 {date.today()}</title><style>{CSS}</style></head><body>
<h1>🎯 PSA10 Radar — 日文宝可梦 PSA10 {'稀缺低价（存世稀少 × 价格偏低）' if scarce else '低估卡牌'}推荐</h1>
<div class="sub">生成于 {date.today()} · 数据源: GemRate 存世量 + SNKRDUNK 在售最低价 ·
三因子模型：log(price) = a + b·log(PSA10存世) + c·log(总送评量) + d·log(发行年龄)，按稀有度档分别拟合
{('· <b>稀缺模式</b>：仅列高罕档位中 PSA10 存世低于该档数据分位数的卡（阈值：' +
   '，'.join(f'{t} ≤ {int(v)}' for t, v in (cutoffs or {}).items()) +
   '）；💎 = 金标率 ≤ 25%') if scarce else ''}</div>
<table><thead><tr>
<th class="num" data-k>#</th><th data-k>卡牌</th><th data-k>稀有度档</th><th data-k>系列</th>
<th class="num" data-k>PSA10 存世</th><th class="num" data-k>总送评</th><th class="num" data-k>金标率</th><th class="num" data-k>角色人气</th><th class="num" data-k>当前最低价</th>
<th class="num" data-k>模型期望价</th><th class="num" data-k>低估倍数</th>
<th class="num" data-k>在售数</th><th>链接</th>
</tr></thead><tbody>{''.join(rows_html)}</tbody></table>
{_unmodeled_table(unmodeled)}
<div class="note">
<p>低估倍数 = 模型期望价 ÷ 当前最低在售价。模型用总送评量代理卡牌热度、角色全卡聚合送评量代理宝可梦/训练家人气、PSA10 枚数代理金标供给，
按稀有度档分别拟合（含发行年龄因子），仅在模型有解释力（R² 达标、供给系数为负）的档位输出推荐：</p>
<ul>{''.join(model_lines)}</ul>
<p>价格低也可能有模型看不到的原因，榜单是<b>人工判断的候选清单</b>，不构成收益预测。
点击表头可排序。价格为 SNKRDUNK 在售最低 ask（日元），非成交价。</p>
<p><b>稀缺性投资的两个提示</b>：① 存世少≠稀有——可能只是没人送评；优先看 💎（金标率低）的卡：送评量不小但 PSA10 难出，
稀缺性有评级难度背书。② 现代卡供给有弹性：价格上涨会吸引更多生卡送评、推高存世量；金标率低的卡这一风险更小。</p>
</div><script>{JS}</script></body></html>"""
