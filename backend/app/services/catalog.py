"""Product memory: every product the agent has read, kept between searches. No model calls.

Three things are built on it:

- Saved products first: a new search looks here before the web. Products read in the last
  CATALOG_MAX_AGE_DAYS (default 7) go through the same filter and scoring as fresh ones. When
  enough of them match, the search finishes at once: no web search, no Groq tokens.
- Supplier directory: the sellers behind those products, grouped by website, with their contacts,
  country, what they sell and how often they made it into results.
- Price history: each product's price every time it is read, so results can say
  "12% cheaper than on 3 Nov".

A product is known by its page address, without tracking parameters (utm_..., fbclid...), so the
same page found through two searches is one product. Only freshly read pages are recorded; a
product recalled from here is never re-recorded as if it had been read again.
"""
import json
import re
import sqlite3
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit

from ..config import settings
from . import cache  # same database file as the cache and the store (and the tests' temp path)

ENABLED: bool | None = None  # None: settings.catalog_first. Tests set False so searches don't share results.
RECALL_LIMIT = 400  # newest saved products considered per search
HISTORY_POINTS = 6  # prices kept on a result for its history tooltip

_SCHEMAS = [
    """
    CREATE TABLE IF NOT EXISTS catalog (
        device_type TEXT NOT NULL,
        key TEXT NOT NULL,             -- page address without tracking parameters
        url TEXT NOT NULL,
        domain TEXT NOT NULL,
        title TEXT,
        company TEXT,
        data TEXT NOT NULL,            -- the product as read, JSON
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL,
        times_seen INTEGER NOT NULL DEFAULT 1,   -- searches that read it
        times_shown INTEGER NOT NULL DEFAULT 0,  -- searches that showed it in results
        last_search TEXT,
        PRIMARY KEY (device_type, key)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_catalog_seen ON catalog (device_type, last_seen)",
    "CREATE INDEX IF NOT EXISTS idx_catalog_domain ON catalog (domain)",
    """
    CREATE TABLE IF NOT EXISTS price_history (
        key TEXT NOT NULL,
        search_id TEXT NOT NULL,
        seen_at TEXT NOT NULL,
        price REAL NOT NULL,
        currency TEXT,
        PRIMARY KEY (key, search_id)
    )
    """,
]

# worked out per search (budget, requirements, score...): never stored with the product
COMPUTED = {
    "requirements_met", "requirements_missed", "requirements_close", "close_notes", "match_score",
    "score_breakdown", "score_detail", "price_buyer", "fx_rate", "total_cost", "near_miss", "misses", "id", "rank",
    "shortlisted", "from_catalog", "checked_at", "price_change", "price_history", "brand_preferred",
}
_TRACKING = re.compile(r"^(utm_|fbclid$|gclid$|msclkid$|yclid$|spm$|scm$|_ga$|mc_|ref$|ref_|srsltid$)", re.I)


def enabled() -> bool:
    return settings.catalog_first if ENABLED is None else ENABLED


@contextmanager
def _connect():
    path = cache._db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        for schema in _SCHEMAS:
            conn.execute(schema)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def domain_of(url: str) -> str:
    return urlsplit(url or "").netloc.lower().split(":")[0].removeprefix("www.")


def product_key(url: str) -> str:
    """'https://www.Shop.pk/item/5?utm_source=x&id=7' -> 'shop.pk/item/5?id=7'."""
    parts = urlsplit((url or "").strip())
    query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING.match(k))
    path = parts.path.rstrip("/") or "/"
    return f"{domain_of(url)}{path}" + (f"?{urlencode(query)}" if query else "")


def _stored(product: dict) -> dict:
    return {k: v for k, v in product.items() if k not in COMPUTED}


# ---- recording what was read ----

def record(device_type: str, products: list[dict], search_id: str) -> int:
    """Save freshly read products and their prices. Reading the same page again in the same search
    (the next attempt re-reads cached pages) counts once. Returns how many were saved."""
    now, saved = _now(), 0
    with _connect() as conn:
        for p in products:
            url = p.get("source_url") or p.get("product_link")
            if not url or p.get("from_catalog"):
                continue
            key = product_key(url)
            data = json.dumps(_stored(p), default=str)
            company = p.get("company_name") or p.get("supplier")
            row = conn.execute("SELECT last_search FROM catalog WHERE device_type = ? AND key = ?",
                               (device_type, key)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO catalog (device_type, key, url, domain, title, company, data, first_seen, last_seen,"
                    " last_search) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (device_type, key, url, domain_of(url), p.get("title"), company, data, now, now, search_id))
            else:
                conn.execute(
                    "UPDATE catalog SET url = ?, title = ?, company = COALESCE(?, company), data = ?, last_seen = ?,"
                    " times_seen = times_seen + ?, last_search = ? WHERE device_type = ? AND key = ?",
                    (url, p.get("title"), company, data, now, int(row[0] != search_id), search_id, device_type, key))
            if p.get("price") is not None:
                conn.execute("INSERT OR REPLACE INTO price_history (key, search_id, seen_at, price, currency)"
                             " VALUES (?, ?, ?, ?, ?)", (key, search_id, now, float(p["price"]), p.get("currency")))
            saved += 1
    return saved


def mark_shown(device_type: str, products: list[dict]) -> None:
    """Count one more search that showed these products in its results."""
    keys = {product_key(p.get("source_url") or p.get("product_link") or "") for p in products}
    with _connect() as conn:
        conn.executemany("UPDATE catalog SET times_shown = times_shown + 1 WHERE device_type = ? AND key = ?",
                         [(device_type, k) for k in keys if k])


# ---- saved products first ----

def recall(device_type: str, max_age_days: float | None = None) -> list[dict]:
    """Products of this device type read in the last max_age_days, newest first, each marked
    from_catalog with the time it was last read (checked_at)."""
    days = settings.catalog_max_age_days if max_age_days is None else max_age_days
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT data, last_seen FROM catalog WHERE device_type = ? AND last_seen >= ? ORDER BY last_seen DESC LIMIT ?",
            (device_type, since, RECALL_LIMIT)).fetchall()
    out = []
    for data, last_seen in rows:
        try:
            out.append({**json.loads(data), "from_catalog": True, "checked_at": last_seen})
        except ValueError:
            continue
    return out


def merge(fresh: list[dict], saved: list[dict]) -> list[dict]:
    """Freshly read products, then saved ones for pages not read this time (a fresh read wins)."""
    seen = {product_key(p.get("source_url") or "") for p in fresh}
    return [*fresh, *(p for p in saved if product_key(p.get("source_url") or "") not in seen)]


# ---- price history ----

def price_history(url: str) -> list[dict]:
    """Every price this page was seen at, oldest first: [{'price', 'currency', 'seen_at'}]."""
    with _connect() as conn:
        rows = conn.execute("SELECT price, currency, seen_at FROM price_history WHERE key = ? ORDER BY seen_at",
                            (product_key(url),)).fetchall()
    return [{"price": p, "currency": c, "seen_at": s} for p, c, s in rows]


def with_price_changes(products: list[dict]) -> list[dict]:
    """Each product with price_change ({'from', 'currency', 'since', 'pct'}) when its price differs
    from the time before, and price_history (the last few prices) when it has been seen more than once.
    Prices in different currencies are not compared."""
    out = []
    for p in products:
        points = price_history(p.get("source_url") or "")
        p = dict(p)
        if len(points) >= 2:
            p["price_history"] = points[-HISTORY_POINTS:]
            current, previous = points[-1], points[-2]
            if p.get("price") is not None and not p.get("from_catalog"):
                current = {"price": p["price"], "currency": p.get("currency")}
            same_currency = (current.get("currency") or "") == (previous.get("currency") or "")
            if same_currency and previous["price"] and current["price"] != previous["price"]:
                p["price_change"] = {
                    "from": previous["price"], "currency": previous["currency"], "since": previous["seen_at"],
                    "pct": round(100 * (current["price"] - previous["price"]) / previous["price"], 1),
                }
        out.append(p)
    return out


# ---- supplier directory ----

def suppliers(device_type: str | None = None, query: str | None = None, country: str | None = None) -> list[dict]:
    """Every seller in the product memory, one per website, most useful first (shown in results most
    often, then most products). query matches the name or website; country matches the vendor."""
    sql, args = "SELECT device_type, domain, url, company, data, first_seen, last_seen, times_shown FROM catalog", []
    if device_type:
        sql, args = sql + " WHERE device_type = ?", [device_type]
    with _connect() as conn:
        rows = conn.execute(sql, args).fetchall()

    groups: dict[str, dict] = {}
    for dev, domain, url, company, data, first, last, shown in rows:
        try:
            p = json.loads(data)
        except ValueError:
            p = {}
        g = groups.setdefault(domain, {"domain": domain, "names": Counter(), "vendors": Counter(), "emails": [],
                                       "phones": [], "devices": set(), "products": 0, "times_shown": 0,
                                       "first_seen": first, "last_seen": last, "links": []})
        if company:
            g["names"][company] += 1
        if p.get("vendor"):
            g["vendors"][p["vendor"]] += 1
        for field, bucket in (("email", "emails"), ("contact_no", "phones")):
            for value in re.split(r"\s*[;,]\s*", p.get(field) or ""):
                if value and value not in g[bucket]:
                    g[bucket].append(value)
        g["devices"].add(dev)
        g["products"] += 1
        g["times_shown"] += shown
        g["first_seen"], g["last_seen"] = min(g["first_seen"], first), max(g["last_seen"], last)
        g["links"].append((shown, last, url, p.get("title")))

    out = []
    for g in groups.values():
        name = g["names"].most_common(1)[0][0] if g["names"] else g["domain"]
        vendor = g["vendors"].most_common(1)[0][0] if g["vendors"] else None
        if query and query.lower() not in f"{name} {g['domain']}".lower():
            continue
        if country and (not vendor or country.lower() not in vendor.lower()):
            continue
        links = sorted(g["links"], key=lambda t: (t[0], t[1]), reverse=True)[:3]  # most shown, then newest
        out.append({
            "name": name, "domain": g["domain"], "website": f"https://{g['domain']}", "vendor": vendor,
            "emails": g["emails"][:3], "phones": g["phones"][:3], "devices": sorted(g["devices"]),
            "products": g["products"], "times_shown": g["times_shown"],
            "first_seen": g["first_seen"], "last_seen": g["last_seen"],
            "examples": [{"url": u, "title": t} for _, _, u, t in links],
        })
    out.sort(key=lambda s: (-s["times_shown"], -s["products"], s["name"].lower()))
    return out
