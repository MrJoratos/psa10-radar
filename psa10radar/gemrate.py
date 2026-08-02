"""GemRate crawler (Playwright): PSA population data for Pokemon Japanese sets.

GemRate mirrors the PSA pop report. Pages are Cloudflare-protected against
plain HTTP clients but server-render their data as embedded JSON, so a real
browser engine + regex extraction is enough — no login required.
"""
import asyncio
import json
import re
from urllib.parse import quote

from playwright.async_api import async_playwright

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
BASE = "https://www.gemrate.com"
PAGE_DELAY_MS = 2500  # politeness delay between page loads

# "Pokemon Japanese Sv5k-Wild Force" -> SV5K ; "Pokemon Japanese SV-P Promo" -> SV-P
CODE_RE = re.compile(r"Pokemon Japanese ([A-Za-z0-9]{1,6}(?:-[A-Za-z0-9]{1,3})?)-")
PROMO_RE = re.compile(r"Pokemon Japanese ([A-Za-z0-9-]{1,8}) Promo")


def set_code(name: str) -> str | None:
    m = PROMO_RE.search(name)
    if m:
        code = m.group(1).upper()
        return code if code.endswith("-P") else code + "-P"
    m = CODE_RE.search(name)
    if m:
        return m.group(1).upper()
    return None


class GemRate:
    def __init__(self, headless=True):
        self._headless = headless

    async def __aenter__(self):
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(
            headless=self._headless, args=["--disable-blink-features=AutomationControlled"])
        ctx = await self._browser.new_context(user_agent=UA, viewport={"width": 1366, "height": 900})
        self._page = await ctx.new_page()
        return self

    async def __aexit__(self, *exc):
        await self._browser.close()
        await self._pw.stop()

    async def _get(self, url: str) -> str:
        resp = await self._page.goto(url, wait_until="domcontentloaded", timeout=60000)
        if resp is None or resp.status != 200:
            raise RuntimeError(f"GET {url} -> {resp.status if resp else 'no response'}")
        await self._page.wait_for_timeout(PAGE_DELAY_MS)
        return await self._page.content()

    async def sets_for_year(self, year: int) -> list[dict]:
        """All 'Pokemon Japanese' sets graded by PSA in a given release year."""
        html = await self._get(f"{BASE}/set-details?grader=psa&category=tcg-cards&year={year}")
        rows = _embedded_rows(html, key='"gem_rate"')
        out = []
        for r in rows:
            name = r.get("name", "")
            if "Pokemon Japanese" not in name:
                continue
            out.append({"year": year, "name": name, "code": set_code(name),
                        "total_gems": r.get("gems"), "total_graded": r.get("total")})
        return out

    async def cards_for_set(self, year: int, name: str) -> list[dict]:
        """Per-card PSA populations for one set. grades = [g1..g10, total?]."""
        url = f"{BASE}/item-details?grader=psa&year={year}&category=tcg-cards&set_name={quote(name)}"
        html = await self._get(url)
        rows = _embedded_rows(html, key='"card_number"')
        out = []
        for r in rows:
            # grades layout = [Auth, g1, g2, ..., g10]  (11 columns, PSA pop style)
            grades = r.get("grades") or []
            pop9 = grades[9] if len(grades) == 11 else None
            pop_total = sum(grades) if grades else None
            out.append({
                "number": str(r.get("card_number", "")).strip(),
                "name": (r.get("name") or "").strip(),
                "parallel": (r.get("parallel") or "Base").strip(),
                "pop10": int(r.get("gems") or 0),
                "pop9": pop9,
                "pop_total": pop_total,
            })
        return out


def _embedded_rows(html: str, key: str) -> list[dict]:
    """Extract the server-embedded JSON array whose objects contain `key`."""
    best = []
    for m in re.finditer(r"\[\{.*?\}\]", html, re.S):
        chunk = m.group(0)
        if key not in chunk[:2000]:
            continue
        try:
            data = json.loads(chunk.replace("\\u0026", "&"))
        except json.JSONDecodeError:
            continue
        if isinstance(data, list) and len(data) > len(best):
            best = data
    return best


async def crawl_sets(years: list[int]) -> list[dict]:
    async with GemRate() as g:
        out = []
        for y in years:
            out.extend(await g.sets_for_year(y))
        return out


async def crawl_cards(sets: list[dict]) -> dict[str, list[dict]]:
    async with GemRate() as g:
        out = {}
        for s in sets:
            out[s["name"]] = await g.cards_for_set(s["year"], s["name"])
        return out
