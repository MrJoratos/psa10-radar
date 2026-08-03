"""SNKRDUNK price fetcher: current PSA10 asking prices via the public search API.

Matching strategy: SNKRDUNK listing titles carry "[<SET-CODE> <NUM>/<TOTAL>]"
(e.g. "タケルライコex SAR [SV5K 095/071]"), so a keyword of
"<set_code> <number> psa10" plus strict title verification pins down one card
without any JP/EN name translation.
"""
import re
import statistics
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import requests

UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
      "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1")
API = ("https://snkrdunk.com/v3/search?func=all&refId=search&sortKey=default"
       "&cardVersion=2&categoryIds=6&perPage=100&page=1&keyword={kw}")

# JP title markers for mirror/master-ball parallels
_MB = re.compile(r"マスターボール")
_MIRROR = re.compile(r"ミラー|モンスターボール")
REQUEST_DELAY_S = 1.5  # politeness

session = requests.Session()
session.headers["User-Agent"] = UA
_last_req = [0.0]


def _throttled_get(url: str) -> dict:
    wait = REQUEST_DELAY_S - (time.time() - _last_req[0])
    if wait > 0:
        time.sleep(wait)
    for attempt in range(3):
        try:
            r = session.get(url, timeout=25)
            _last_req[0] = time.time()
            if r.status_code == 200:
                return r.json()
            if r.status_code in (429, 503):
                time.sleep(10 * (attempt + 1))
                continue
            r.raise_for_status()
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))
    return {}


def _num_only(number: str) -> str:
    """'095' -> '095'; '095/071' -> '095'."""
    return number.split("/")[0].strip()


def _parallel_ok(parallel: str, title: str) -> bool:
    """Same card number can exist as Base / mirror / Master Ball mirror with
    wildly different prices — discriminate via JP title markers."""
    p = (parallel or "Base").lower()
    if "master ball" in p:
        return bool(_MB.search(title))
    if "reverse" in p:  # non-MB mirror (incl. Poke Ball mirror)
        return bool(_MIRROR.search(title)) and not _MB.search(title)
    if p == "base":
        return not _MIRROR.search(title) and not _MB.search(title)
    return True  # rarity tiers (SAR/AR/SR/UR/promo variants): number is unique


def psa10_quote(set_code: str, number: str, parallel: str = "Base") -> dict | None:
    """Current PSA10 ask stats for one card, or None when no verified listing.

    Verification: condition == PSA10, the title contains both the set code and
    the card number, and the title's mirror markers match the parallel — so
    lookalike numbers and pricier parallels never contaminate the quote.
    """
    num = _num_only(number)
    kw = f"{set_code} {num} psa10"
    data = _throttled_get(API.format(kw=quote(kw)))
    products = (data.get("search") or {}).get("products") or []

    code_re = re.compile(re.escape(set_code), re.I)
    bare = re.escape(num.lstrip("0") or "0")
    if set_code.endswith("-P"):
        # promo titles read "[S-P 208]" (code then number, no slash); also
        # accept the printed "208/S-P" form
        num_re = re.compile(
            rf"{re.escape(set_code)}\s+0*{bare}\b|\b0*{bare}\s*/\s*{re.escape(set_code)}", re.I)
    else:
        num_re = re.compile(rf"\b0*{bare}\s*/")
    asks, sample = [], None
    for p in products:
        if p.get("condition") != "PSA10":
            continue
        title = p.get("title", "")
        if not code_re.search(title) or not num_re.search(title):
            continue
        if not _parallel_ok(parallel, title):
            continue
        price = p.get("salePrice")
        if not price or price <= 0:
            continue
        asks.append(int(price))
        if sample is None or price == min(asks):
            sample = p
    if not asks:
        return None
    return {
        "min_ask": min(asks),
        "median_ask": int(statistics.median(asks)),
        "n_listings": len(asks),
        "sample_title": sample.get("title"),
        "sample_link": sample.get("link"),
        "image_url": sample.get("imageUrl"),
    }


APPAREL_ID_RE = re.compile(r"/apparels/(\d+)/")


def sold_history(listing_link: str) -> dict | None:
    """Real PSA10 sold-price stats for the card behind a verified listing.

    Chain: listing URL -> apparel -> productCatalogId -> trading-history.
    Sold prices beat asks: asks include troll under/overcuts that never trade.
    """
    m = APPAREL_ID_RE.search(listing_link or "")
    if not m:
        return None
    ap = _throttled_get(f"https://snkrdunk.com/v1/apparels/{m.group(1)}")
    pcid = ap.get("productCatalogId")
    if not pcid:
        return None
    hist = _throttled_get(f"https://snkrdunk.com/v3/products/{pcid}/trading-history?range=all")
    catalog_id = pcid
    now = datetime.now(timezone.utc)
    sold_30, sold_90, trades = [], [], []
    last = None
    for t in hist.get("trades") or []:
        if t.get("title") != "PSA10" or not t.get("price"):
            continue
        try:
            at = datetime.fromisoformat(t["soldAt"].replace("Z", "+00:00"))
        except Exception:
            continue
        trades.append((t["price"], at.isoformat()))
        last = max(last, at) if last else at
        age = now - at
        if age <= timedelta(days=90):
            sold_90.append(t["price"])
            if age <= timedelta(days=30):
                sold_30.append(t["price"])
    if not sold_90 and not trades:
        return {"catalog_id": catalog_id, "trades": []}
    return {
        "catalog_id": catalog_id,
        "trades": trades,
        "sold_median_90d": int(statistics.median(sold_90)),
        "sold_n_90d": len(sold_90),
        "sold_median_30d": int(statistics.median(sold_30)) if sold_30 else None,
        "sold_n_30d": len(sold_30),
        "sold_last_at": last.isoformat() if last else None,
    }
