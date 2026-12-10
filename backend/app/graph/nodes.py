"""Graph nodes. No LangGraph imports here, so every node is a plain function you can unit test.

STUB nodes (plan_queries, search, fetch_clean, extract, score) return fake data so the whole
graph can run end to end. We replace them one at a time in later steps.
"""
import logging
from collections import Counter

from pydantic import ValidationError

from ..devices import UnsupportedDevice, get_device
from .progress import emit
from .state import SearchState
from ..services import query_planner, web_search
from .checks import check_product
from concurrent.futures import ThreadPoolExecutor, as_completed
from ..config import settings, search_mode, SearchMode
from ..services import (
    brands, cache, catalog, contacts, extractor, fx, llm, page_fetcher, pakistan, prices, query_planner, seller_country, triage, vendor, web_search,
)
from . import scoring

log = logging.getLogger(__name__)

def mode(state: SearchState) -> SearchMode:
    """Quick or Detailed: how many attempts, queries and pages this search may use (config.py)."""
    return search_mode(state.get("criteria"))


# ---------- parent graph ----------

def parse_requirements(state: SearchState) -> dict:
    """Validate the form input against the chosen device's criteria model. No LLM needed."""
    emit("parse", "running", "Checking your requirements")
    try:
        device = get_device(state["device_type"])
        criteria = device.criteria_model.model_validate(state.get("raw_criteria", {}))
    except UnsupportedDevice as e:
        emit("parse", "failed", str(e))
        return {"error": str(e)}
    except ValidationError as e:
        msg = "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())
        emit("parse", "failed", msg)
        return {"error": msg}
    emit("parse", "done", "Requirements accepted")
    return {"criteria": criteria.model_dump(mode="json"), "attempts": 0, "error": None}


def route_device(state: SearchState) -> str:
    """Conditional edge: plain Python, no LLM."""
    return "error" if state.get("error") else state["device_type"]


def finalize(state: SearchState) -> dict:
    """Sort by score (cheaper first on ties). No model call: ranking is plain Python."""
    emit("rank", "running", "Ranking results")

    def sort_key(p):
        cost = p.get("price_buyer") if p.get("price_buyer") is not None else p.get("price")
        # exact matches first, then close (flexible) matches, then closest-but-failing (fewest misses
        # first); within each group the preferred brand comes first, then the score decides
        return (len(p.get("misses", [])), bool(p.get("requirements_close")), not p.get("brand_preferred"),
                -(p.get("match_score") or 0), cost if cost is not None else float("inf"))

    brand = (state.get("criteria") or {}).get("preferred_brand")
    candidates = [{**p, "brand_preferred": brands.matches(p, brand)} for p in state.get("candidates", [])]
    ranked = sorted(candidates, key=sort_key)
    if ranked and state.get("device_type"):
        try:  # price history and supplier counts: helpful, never worth failing a search over
            ranked = catalog.with_price_changes(ranked)
            catalog.mark_shown(state["device_type"], ranked)
        except Exception as e:
            log.warning("Product memory: could not update (%s)", e)
    emit("rank", "done", f"{len(ranked)} products ranked", done=len(ranked), total=len(ranked))
    return {"ranked": ranked}


# ---------- device subgraph (shared by every device) ----------

def recall_saved(state: SearchState) -> dict:
    """Products earlier searches already read (services/catalog.py). They are filtered and scored
    like fresh ones; when enough match, the search ends here, with no web search and no tokens."""
    c = state.get("criteria") or {}
    if not catalog.enabled() or c.get("fresh_search") or not mode(state).use_saved:
        return {"recalled": [], "products": []}
    try:
        saved = catalog.recall(state["device_type"])
    except Exception as e:
        log.warning("Product memory: could not read (%s)", e)
        saved = []
    if saved:
        emit("search", "running", f"Checking {len(saved)} products found in recent searches")
    return {"recalled": saved, "products": saved}


def route_after_recall(state: SearchState) -> str:
    return "convert_prices" if state.get("recalled") else "plan_queries"


def plan_queries(state: SearchState) -> dict:
    """Groq writes the queries (template fallback if it fails). Later attempts go broader."""
    attempt = state.get("attempts", 0) + 1
    emit("search", "running", f"Planning search queries (attempt {attempt})")
    past = state.get("past_queries", [])
    queries, source = query_planner.plan(state["device_type"], state["criteria"], attempt, past)
    note = "" if source == "llm" else f" ({source})"
    emit("search", "running", f"Planned {len(queries)} queries{note}")
    return {"queries": queries, "past_queries": [*past, *queries], "attempts": attempt}


def search(state: SearchState) -> dict:
    """Run each planned query on Tavily; keep only URLs we haven't seen in earlier attempts."""
    where = seller_country.wanted(state.get("criteria"))
    urls = list(state.get("urls", []))
    hits = list(state.get("hits", []))
    known = set(urls)
    errors = []
    queries = state.get("queries", [])
    depth = mode(state).search_depth

    def one(q):
        try:
            return web_search.search_web(q, country=seller_country.SEARCH_COUNTRY.get(where), depth=depth), None
        except web_search.SearchError as e:
            return [], str(e)

    # the queries run at the same time; their results are merged in query order, as before
    with ThreadPoolExecutor(max_workers=max(1, len(queries))) as pool:
        answers = list(pool.map(one, queries))
    for q, (results, error) in zip(queries, answers):
        if error:
            errors.append(error)
            continue
        for r in results:
            if r["url"] not in known:
                known.add(r["url"])
                urls.append(r["url"])
                hits.append({**r, "query": q})

    new = len(urls) - len(state.get("urls", []))
    if errors and len(errors) == len(state.get("queries", [])):
        emit("search", "failed", f"Search failed: {errors[0]}")
        return {"urls": urls, "hits": hits, "error": f"Search failed: {errors[0]}"}
    emit("search", "done", f"Found {new} new pages ({len(urls)} total)", done=len(urls), total=len(urls))
    return {"urls": urls, "hits": hits}


def _fetch(urls: list[str], titles: dict, label: str = "pages") -> list[dict]:
    """Download and clean these URLs (cached results skip the network). Returns one page dict per URL."""
    results, to_fetch = {}, []
    for url in urls:
        cached = cache.get_page(url)
        if cached:
            results[url] = cached
        else:
            to_fetch.append(url)

    done = len(results)
    if to_fetch:
        with ThreadPoolExecutor(max_workers=settings.fetch_workers) as pool:
            futures = [pool.submit(page_fetcher.fetch_page, u) for u in to_fetch]
            for fut in as_completed(futures):
                r = fut.result()  # fetch_page never raises
                if r.ok or r.error != "timeout":  # timeouts are often temporary: don't cache them
                    cache.put_page(r.url, r.ok, r.text, r.error, r.links)
                results[r.url] = {"url": r.url, "ok": r.ok, "text": r.text, "error": r.error, "links": r.links}
                done += 1
                emit("extract", "running", f"Reading {done} of {len(urls)} {label}", done=done, total=len(urls))
    return [{**results[url], "title": titles.get(url, "")} for url in urls]


def fetch_clean(state: SearchState) -> dict:
    """Download and clean up to N pages we haven't tried yet. Cached results skip the network."""
    pages = list(state.get("pages", []))
    tried = {p["url"] for p in pages}
    titles = {h["url"]: h.get("title", "") for h in state.get("hits", [])}
    todo = [u for u in state.get("urls", []) if u not in tried][: mode(state).max_pages]
    if not todo:
        emit("extract", "done", "No new pages to read")
        return {"pages": pages}

    new = _fetch(todo, titles)
    ok = sum(1 for p in new if p["ok"])
    emit("extract", "running", f"Fetched {ok} of {len(todo)} pages ({len(todo) - ok} unreachable)")
    return {"pages": pages + new}


def _extract_pages(device_key: str, pages: list[dict], label: str = "page", country: str | None = None,
                   page_chars: int | None = None) -> tuple[list, Counter, str, str | None]:
    """Run (or reuse cached) extraction on each page.
    Returns ([(page, kind, product)], kind counts, last error, daily-limit message or None).
    Obvious non-product pages and shop listings are recognised in Python first, without a model call.
    Once Groq's daily limit is reached, the remaining pages are read from the cache only."""
    key = extractor.cache_key(device_key)
    device = get_device(device_key)
    out, counts, last_error, limited = [], Counter(), "", None
    for i, page in enumerate(pages, 1):
        emit("extract", "running", f"Extracting specs from {label} {i} of {len(pages)}", done=i, total=len(pages))
        cached = cache.get_extraction(page["url"], key, settings.extraction_cache_hours)
        obvious = None if cached is not None else triage.triage(device, page, country)
        if cached is not None:
            kind, product = cached["kind"], cached["product"]
        elif obvious in ("not_product", "not_country"):
            counts["skipped" if obvious == "not_product" else "not_country"] += 1
            continue
        elif obvious == "listing":
            kind, product = "listing", None  # its product links are followed without reading it
        elif limited:
            counts["not_read"] += 1
            continue
        else:
            try:
                text = page_fetcher.trim_text(page["text"], page_chars or settings.max_page_chars)
                text += prices.price_block((page.get("links") or {}).get("prices"))
                kind, product = extractor.extract_page(device_key, page["url"], page.get("title", ""), text)
            except llm.DailyLimitReached as e:
                limited = str(e)
                counts["not_read"] += 1
                emit("extract", "running", f"{limited}. Reading only pages seen before.")
                continue
            except extractor.ExtractionError as e:
                counts["failed"] += 1
                last_error = str(e)
                continue  # not cached, so a later attempt can retry it
            cache.put_extraction(page["url"], key, product, kind)
        counts[kind] += 1
        if product is not None:
            # contacts and datasheet come from the page's links, so cached extractions get them too
            product = contacts.enrich(product, page.get("links"))
            # read from today's download in Python, so cached readings get it too, without a model call
            pk = pakistan.page_evidence(page, product.get("currency"))
            where, why = vendor.page_location(page, pk)
            product = {**product, "shipping_time": (page.get("links") or {}).get("shipping"),
                       "pakistan_evidence": pk, "vendor": where, "vendor_evidence": why}
        out.append((page, kind, product))
    return out, counts, last_error, limited


def _listing_links(results: list, known: set[str], cap: int | None = None) -> list[str]:
    """Product links found on listing pages, a few per page, not seen before, capped per attempt."""
    links = []
    for page, kind, _ in results:
        if kind != "listing":
            continue
        fresh = [u for u in (page.get("links") or {}).get("products", []) if u not in known and u not in links]
        links += fresh[: settings.listing_links_per_page]
    return links[: settings.max_followed_per_attempt if cap is None else cap]


def _kind_summary(counts: Counter, country: str | None = None) -> str:
    names = [("listing", "listing pages"), ("wrong_type", "wrong kind of product"),
             ("other", "not product pages"), ("skipped", "skipped without a model call"),
             ("not_country", f"skipped: seller not in {country or 'the chosen country'}"), ("failed", "failed"),
             ("not_read", "not read: daily limit")]
    return ", ".join(f"{counts[k]} {name}" for k, name in names if counts[k]) or "nothing else"


def extract(state: SearchState) -> dict:
    """Groq reads each fetched page (cached by URL). Product links on listing pages are then
    read one level deeper, so a shop's "5MP cameras - 24 items" page turns into products."""
    device_key = state["device_type"]
    pages = list(state["pages"])
    ok_pages = [p for p in pages if p["ok"]]  # skip pages that failed to download
    where = seller_country.wanted(state.get("criteria"))
    m = mode(state)
    results, counts, last_error, limited = _extract_pages(device_key, ok_pages, country=where, page_chars=m.page_chars)

    if ok_pages and not limited and counts["failed"] == len(ok_pages):  # the model never worked: stop instead of looping
        emit("extract", "failed", f"Extraction failed: {last_error}")
        return {"products": [], "error": f"Extraction failed: {last_error}"}

    urls = list(state.get("urls", []))
    follow = [] if limited else _listing_links(results, set(urls) | {p["url"] for p in pages}, m.max_followed)
    if follow:
        emit("extract", "running", f"Following {len(follow)} product links from {counts['listing']} listing pages")
        titles = {u: "" for u in follow}
        followed = _fetch(follow, titles, label="product links")
        pages += followed
        urls += follow
        more, more_counts, _, limited = _extract_pages(device_key, [p for p in followed if p["ok"]],
                                                       label="linked page", country=where, page_chars=m.page_chars)
        results += more
        counts.update(more_counts)

    products = [product for _, kind, product in results if product is not None]
    if products and state.get("search_id"):
        try:
            catalog.record(device_key, products, state["search_id"])
        except Exception as e:
            log.warning("Product memory: could not save (%s)", e)
    products = catalog.merge(products, state.get("recalled") or [])
    if limited and not products:
        emit("extract", "failed", f"{limited}. No products could be read.")
        return {"products": [], "pages": pages, "urls": urls, "error": limited}
    emit("extract", "done", f"{len(products)} products extracted ({_kind_summary(counts, where)})")
    out = {"products": products, "pages": pages, "urls": urls}
    if limited:
        out["llm_limited"] = limited  # stop widening: further attempts could not be read either
    return out


def convert_prices(state: SearchState) -> dict:
    """Put each price in the buyer's currency and work out the cost for the requested quantity."""
    c = state["criteria"]
    buyer_cur, qty = c.get("currency"), c.get("quantity", 1)
    out = []
    for p in state["products"]:
        price, cur = p.get("price"), p.get("currency")
        flags = list(p.get("flags", []))
        price_buyer, rate = None, None
        if price is not None:
            if not cur or not buyer_cur or cur == buyer_cur:
                price_buyer = price  # same currency, or unknown (the filter flags that case)
            else:
                rate = fx.get_rate(cur, buyer_cur)
                price_buyer = round(price * rate, 2) if rate else None
        moq = p.get("moq")
        if moq and qty < moq:
            flags.append(f"MOQ {moq} is above your quantity {qty}")
        out.append({
            **p,
            "price_buyer": price_buyer,
            "fx_rate": round(rate, 4) if rate else None,
            "total_cost": round(price_buyer * qty, 2) if price_buyer is not None else None,
            "flags": flags,
        })
    emit("filter", "running", f"Checked prices against your budget in {buyer_cur or 'its own currency'}")
    return {"products": out}

def filter_products(state: SearchState) -> dict:
    """Python filter: budget (in the buyer's currency), then every requirement the buyer set.

    Cheaper than budget_min is kept (flagged if suspiciously cheap); over budget_max is dropped,
    unless the budget is flexible and it is within BUDGET_TOLERANCE. Dropped products are kept
    aside with their reasons, so the closest ones can be shown when nothing matches fully.
    """
    c = state["criteria"]
    device = get_device(state.get("device_type") or "camera")
    lo, hi = c.get("budget_min"), c.get("budget_max")
    buyer_cur = c.get("currency")
    kept, dropped = [], []
    for p in state["products"]:
        flags = list(p.get("flags", []))
        price, cur = p.get("price"), p.get("currency")
        # Price in the buyer's currency. convert_prices sets it; this is the fallback if it didn't run.
        if "price_buyer" in p:
            price_buyer = p["price_buyer"]
        else:
            price_buyer = price if (not cur or not buyer_cur or cur == buyer_cur) else None

        reasons, over = [], 0.0
        if price is None:
            flags.append("price_missing")
        elif price_buyer is None:
            flags.append(f"price in {cur}: budget not checked (no exchange rate)")
        else:
            if cur is None:
                flags.append("currency_unknown")
            if hi is not None and price_buyer > hi:
                over = (price_buyer - hi) / hi if hi else float("inf")
                if c.get("flexible_budget") and over <= settings.budget_tolerance:
                    flags.append(f"{over:.0%} over budget")
                else:
                    reasons.append(f"Price above budget ({over:.0%} over)" if hi else "Price above budget")
            if lo and price_buyer < lo * settings.cheap_ratio:
                flags.append("unusually cheap for your budget: check it is genuine and the right type")

        verdict = check_product(c, p, checks=device.checks, units=device.units,
                                strict=settings.strict_requirements, tolerance=settings.flexible_tolerance)
        reasons += verdict["dropped_for"]
        where = seller_country.wanted(c)
        if where and not seller_country.product_matches(p, where):
            reasons.append(seller_country.not_in(where))
        flags += [f"{label}: not found on page" for label in verdict["unknown"]]
        product = {
            **p,
            "requirements_met": verdict["met"],
            "requirements_missed": verdict["missed"],
            "requirements_close": verdict["close"],
            "close_notes": verdict["close_notes"],
            "flags": flags,
        }
        if reasons:
            # how far off: each failed rule counts 1, plus how far over budget
            dropped.append({"title": p.get("title"), "reasons": reasons,
                            "distance": len(reasons) + min(over, 5), "product": product})
        else:
            kept.append(product)

    emit("filter", "done", f"{len(kept)} of {len(state['products'])} products kept{_drop_summary(dropped)}",
         done=len(kept), total=len(state["products"]))
    return {"candidates": kept, "dropped": dropped}


def _drop_summary(dropped: list[dict]) -> str:
    """' (dropped: 3 price outside budget, 1 frame rate: does not meet requirement)' for the progress panel."""
    counts: dict[str, int] = {}
    for d in dropped:
        reason = d["reasons"][0].split(" (")[0].split(":")[0] if d.get("reasons") else "other"
        counts[reason] = counts.get(reason, 0) + 1
    if not counts:
        return ""
    parts = [f"{n} {reason[0].lower() + reason[1:]}" for reason, n in sorted(counts.items(), key=lambda kv: -kv[1])]
    return f" (dropped: {', '.join(parts)})"


def _fill_pool(state: SearchState) -> list[dict]:
    """Dropped products that may be shown as closest matches: never a seller outside the chosen country."""
    return [d for d in state.get("dropped") or [] if d.get("product")
            and not any(map(seller_country.is_not_in_reason, d["reasons"]))]


def showable(state: SearchState) -> int:
    """How many products the results could show now: full matches plus closest matches."""
    return len(state.get("candidates") or []) + len(_fill_pool(state))


def route_after_filter(state: SearchState) -> str:
    """Too few products -> plan broader queries.

    Up to the mode's max_attempts, the agent looks for min_results full matches. After that it keeps
    widening, up to max_attempts_for_min, only while fewer than min_results products can be shown at all
    (full matches plus closest matches). It stops early when a step failed or Groq's daily limit stopped
    page reading."""
    if state.get("error") or state.get("llm_limited"):
        return "score"
    m = mode(state)
    full, attempts = len(state.get("candidates") or []), state.get("attempts", 0)
    if full >= m.min_results:
        if not attempts:  # attempt 0: saved products were enough
            emit("search", "done", f"{full} matches among products found in recent searches; no web search needed")
        return "score"
    if attempts < m.max_attempts:
        return "plan_queries"
    if showable(state) < m.min_results and attempts < max(m.max_attempts_for_min, m.max_attempts):
        emit("search", "running", f"Only {showable(state)} products so far: searching more widely to reach {m.min_results}")
        return "plan_queries"
    return "score"


NEAR_MISS_PENALTY = 15  # match points removed per miss, so a closest match never looks like a full one


NOT_IN_PAKISTAN = seller_country.not_in("Pakistan")  # kept for code that names it


def closest_matches(dropped: list[dict], n: int) -> list[dict]:
    """The n dropped products that came nearest, each marked near_miss with what it misses."""
    nearest = sorted(dropped, key=lambda d: d.get("distance", len(d["reasons"])))[:n]
    return [{**d["product"], "near_miss": True, "misses": d["reasons"]} for d in nearest if d.get("product")]


def score(state: SearchState) -> dict:
    """Real scoring: preferences, relative price and data confidence (see scoring.py).
    When fewer than the mode's min_results match fully, the closest ones are added (marked near_miss);
    when nothing matches, up to CLOSEST_MATCHES (at least min_results) are shown."""
    candidates = list(state["candidates"])
    need = max(0, mode(state).min_results - len(candidates))
    if not candidates and settings.closest_matches > 0:
        need = max(need, settings.closest_matches)
    if need:
        extra = closest_matches(_fill_pool(state), need)
        if extra:
            candidates += extra
            if len(candidates) == len(extra):
                emit("rank", "running", f"No exact matches: showing the {len(extra)} closest")
            else:
                emit("rank", "running", f"{len(candidates) - len(extra)} exact matches; added the {len(extra)} closest")
    checks = get_device(state.get("device_type") or "camera").checks
    scored = scoring.score_products(state["criteria"], candidates, checks)
    for p in scored:  # a closest match loses points for each thing it misses
        if p.get("near_miss"):
            p["match_score"] = max(0.0, round(p["match_score"] - NEAR_MISS_PENALTY * len(p["misses"]), 1))
    return {"candidates": scored}