"""Prints everything needed to see why a search found few or no products.

    python debug_search.py              # the most recent search
    python debug_search.py <search-id>  # a specific one

Reads only the local database (backend/data/app.db); prints no API keys.
It replays the budget and requirement checks on the products extracted in the last 24 hours,
so you can see, product by product, why each one was kept or dropped.
"""
import json
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.devices import get_device
from app.graph import nodes
from app.services import cache, extractor, triage

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # product titles on Windows consoles


def short(text, n=60):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def main():
    db = sqlite3.connect(settings.db_path)
    if len(sys.argv) > 1:
        row = db.execute("SELECT id, device_type, criteria, status, error, created_at FROM searches WHERE id = ?", (sys.argv[1],)).fetchone()
    else:
        row = db.execute("SELECT id, device_type, criteria, status, error, created_at FROM searches ORDER BY created_at DESC LIMIT 1").fetchone()
    if row is None:
        sys.exit("No search found.")
    sid, device, raw_criteria, status, error, created = row

    print(f"== Search {sid}  ({device}, {status}{', error: ' + error if error else ''}, started {created})")
    print("\n== What you asked for")
    print(json.dumps(json.loads(raw_criteria), indent=2))

    print("\n== Progress events")
    for (event,) in db.execute("SELECT event FROM search_events WHERE search_id = ? ORDER BY seq", (sid,)):
        e = json.loads(event)
        print(f"  [{e.get('step')}/{e.get('status')}] {e.get('message')}")

    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    print("\n== Pages downloaded in the last 24 hours")
    pages = db.execute("SELECT ok, error FROM page_cache WHERE fetched_at >= ?", (cutoff,)).fetchall()
    print(f"  {sum(ok for ok, _ in pages)} read OK, {sum(1 for ok, _ in pages if not ok)} failed")
    for reason, n in Counter(err for ok, err in pages if not ok).most_common(8):
        print(f"    {n} x {reason}")

    print_pages(db, device, cutoff)

    reading_cutoff = (datetime.now(timezone.utc) - timedelta(hours=settings.extraction_cache_hours)).isoformat()
    rows = db.execute(
        "SELECT url, product, kind FROM extraction_cache WHERE device_type = ? AND fetched_at >= ?",
        (extractor.cache_key(device), reading_cutoff),
    ).fetchall()
    products = [json.loads(p) for _, p, _ in rows if p]
    kinds = Counter(kind or "other" for _, _, kind in rows)
    print(f"\n== Pages the model read in the last {settings.extraction_cache_hours / 24:g} days: {len(rows)}")
    for kind, label in [("product", "product pages"), ("listing", "listing pages (product links followed)"),
                        ("wrong_type", "wrong kind of product (e.g. CCTV)"), ("other", "not product pages")]:
        print(f"  {kinds[kind]} {label}")

    if not products:
        print("  (none: nothing reached the filter. Look at the Search and Extract events above.)")
        return

    state = nodes.parse_requirements({"device_type": device, "raw_criteria": json.loads(raw_criteria)})
    if state.get("error"):
        sys.exit(f"Criteria did not parse: {state['error']}")
    state["products"] = products
    try:
        state.update(nodes.convert_prices(state))
    except Exception as e:  # e.g. no internet for exchange rates
        print(f"  (could not convert currencies: {e})")
    from app.devices import get_device
    device_checks = get_device(device).checks
    out = nodes.filter_products(state)
    reasons = {d["title"]: "; ".join(d["reasons"]) for d in out["dropped"]}

    print("\n== Replaying the filter on those products (with the current code and settings)")
    print(f"  strict_requirements={settings.strict_requirements}, max_pages_per_attempt={settings.max_pages_per_attempt}")
    for p in state["products"]:
        verdict = "DROPPED: " + reasons[p.get("title")] if p.get("title") in reasons else "kept"
        price = f"{p.get('price')} {p.get('currency') or '?'}"
        if p.get("price_buyer") is not None and p.get("currency") != state["criteria"].get("currency"):
            price += f" (= {p['price_buyer']:,.0f} {state['criteria'].get('currency')})"
        specs = " | ".join(f"{label}: {p.get(f) if not isinstance(f, tuple) else '-'.join(str(p.get(x)) for x in f)}"
                           for f, _cmp, label in device_checks.values())
        print(f"  - {short(p.get('title'))}\n      price {price} | {specs}"
              f"\n      {verdict}\n      {p.get('source_url')}")
    print(f"\n  {len(out['candidates'])} of {len(products)} would be kept now.")


VERDICTS = {
    "product": "PRODUCT",
    "listing": "listing page (product links followed)",
    "wrong_type": "WRONG KIND of product (the model's verdict)",
    "other": "not a product page (the model's verdict)",
}


def print_pages(db, device, cutoff):
    """Every page downloaded in the last 24 hours and what happened to it: couldn't download, skipped before
    the model, or the model's verdict. Pages from other searches in that time are listed too."""
    dev = get_device(device)
    readings = dict(db.execute("SELECT url, kind FROM extraction_cache WHERE device_type = ?",
                               (extractor.cache_key(device),)).fetchall())
    rows = db.execute("SELECT url, ok, text, error, links FROM page_cache WHERE fetched_at >= ? ORDER BY fetched_at",
                      (cutoff,)).fetchall()
    print(f"\n== Every page downloaded in the last 24 hours ({len(rows)}), and what happened to it")
    for url, ok, text, error, links in rows:
        if not ok:
            verdict = f"COULD NOT DOWNLOAD: {short(error, 70)}"
        elif url in readings:
            verdict = VERDICTS.get(readings[url] or "other", readings[url])
        else:
            page = {"url": url, "title": "", "text": text or "", "links": json.loads(links) if links else {}}
            skip = triage.triage(dev, page)
            verdict = {"not_product": "SKIPPED before the model: no price and no power-supply words"
                       .replace("power-supply", dev.label.lower()),
                       "listing": "listing page (spotted without the model)"}.get(skip, "not read yet")
        print(f"  - {verdict}\n      {url}\n      text: {short(text, 110) if ok else '-'}")

    slow = db.execute("SELECT host, failures, last_failed_at FROM slow_sites ORDER BY last_failed_at DESC").fetchall() \
        if db.execute("SELECT name FROM sqlite_master WHERE name = 'slow_sites'").fetchone() else []
    listed = cache.slow_sites()
    print(f"\n== Sites that timed out recently ({len(slow)}); skipped ones are not downloaded until the list forgets them")
    for host, failures, at in slow:
        print(f"  - {host}: {failures} timeout(s), last {at[:16].replace('T', ' ')} UTC"
              f"{'  -> SKIPPED in searches now' if host in listed else ''}")


if __name__ == "__main__":
    main()
