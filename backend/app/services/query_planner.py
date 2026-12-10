"""Turns the buyer's criteria into web search queries.

Primary path: a small Groq model writes the queries.
Fallback: plain template queries, so a Groq error or rate limit never stops a search.
"""
import logging

from pydantic import BaseModel, Field

from ..config import search_mode, settings
from ..devices import get_device
from . import brands, llm, seller_country

log = logging.getLogger(__name__)


class QueryPlan(BaseModel):
    queries: list[str] = Field(description="3 to 5 distinct web search queries")


SYSTEM = (
    "You write web search queries that find shop pages where a buyer can see the price of, and buy, "
    "the equipment they want: product pages and shop category pages from distributors and "
    "online stores. Do not write queries for datasheets, PDFs, manuals, reviews or news. "
    "Return 3 to 5 distinct, short queries, each written the way a person would type it into a search "
    "engine. Use only the specs you are given. Never invent specs, models or prices."
)

# Where buyers paying in these currencies usually shop, so at least one query finds local sellers.
LOCAL_MARKET = {"PKR": "Pakistan", "AED": "UAE", "INR": "India", "GBP": "UK", "EUR": "Europe"}


# Template queries when the buyer wants sellers in one country only. Every query names the country, so
# the search finds sellers there whatever currency the buyer uses.
COUNTRY_QUERIES = {
    "Pakistan": ["{name} {terms} price in Pakistan", "{name} {terms} Karachi Lahore",
                 "{name} {terms} buy online Pakistan"],
    "China": ["{name} {terms} manufacturer China", "{name} {terms} supplier Alibaba",
              "{name} {terms} factory price Made-in-China"],
}
CAMERA_SUFFIX = {"Pakistan": "price in Pakistan", "China": "China supplier"}
COUNTRY_PROMPT = {
    "Pakistan": "Only sellers in Pakistan: EVERY query must find shops, distributors or vendors in Pakistan "
                "(e.g. end with 'price in Pakistan', or name Karachi, Lahore or Islamabad, or Pakistani "
                "marketplaces). Do not write queries that would find sellers in other countries.",
    "China": "Only sellers in China: EVERY query must find Chinese manufacturers, factories or suppliers (e.g. "
             "add 'manufacturer China', 'China supplier' or 'factory price', or name Alibaba, Made-in-China, "
             "Global Sources or Shenzhen). Do not write queries that would find sellers in other countries.",
}


def _market(criteria: dict | None) -> str | None:
    """Where to look: the seller country the buyer chose, which comes before their currency; otherwise the
    country of the currency (PKR -> Pakistan)."""
    criteria = criteria or {}
    return seller_country.wanted(criteria) or LOCAL_MARKET.get(criteria.get("currency", ""))


def spec_items(device, criteria: dict) -> list[dict]:
    """The specs the buyer asked for, as readable items:
    {label, text (for the prompt), term (for template queries), required}."""
    items = []
    for f in device.fields:
        req = criteria.get(f.name)
        if not (isinstance(req, dict) and "value" in req):
            continue  # not asked for (also skips budget/quantity, which are plain numbers)
        value = req["value"]
        if isinstance(value, bool):
            vtxt, term = ("yes" if value else "no"), (f.label.lower() if value else "")
        else:
            vtxt = " / ".join(map(str, value)) if isinstance(value, list) else f"{value:g}" if isinstance(value, (int, float)) else str(value)
            unit = f" {f.unit}" if f.unit else ""
            term = f"{vtxt}{unit}".replace(" / ", " ")
            if f.kind in ("select", "multiselect"):
                word = f.label.lower() if f.search_word is None else f.search_word
                term = f"{term} {word}".strip()
            elif f.search_word:  # a count that needs its noun: "16" -> "16 PoE"
                term = f"{term} {f.search_word}"
        op = "at least " if f.name.startswith("min_") else "at most " if f.name.startswith("max_") else ""
        flexible = bool(req.get("flexible"))
        items.append(
            {
                "label": f.label,
                "text": f"{f.label}: {'about ' if flexible and op else op}{vtxt}{f' {f.unit}' if f.unit else ''}",
                "term": term,
                "required": bool(req["required"]) and not flexible,
                "level": "flexible" if flexible else "must" if req["required"] else "nice",
            }
        )
    return items


def fallback_queries(device, items: list[dict], attempt: int, criteria: dict | None = None) -> list[str]:
    """Template queries. Flexible specs are never in them (so nearby values are found too);
    later attempts drop must-have specs one by one to widen the search."""
    name = device.search_term or f"industrial {device.label.lower()}"
    market = _market(criteria)
    only = seller_country.wanted(criteria)
    required = [i["term"] for i in items if i["level"] == "must" and i["term"]]
    nice = [i["term"] for i in items if i["level"] == "nice" and i["term"]]
    if attempt == 1:
        terms = " ".join(required or nice[:2])
    else:
        terms = " ".join(required[: max(1, len(required) - (attempt - 1))] if required else [])
    if device.key == "camera":
        # Keep industrial machine vision prominent while opening the fallback to everyday cameras too.
        bases = ["machine vision camera", "industrial camera", "digital camera", "video camera"]
        queries = [f"{base} {terms} price" for base in bases]
        if only:  # every query names the country
            queries = [f"{base} {terms} {CAMERA_SUFFIX.get(only, 'price in ' + only)}" for base in bases]
        elif market:
            queries[0] = f"machine vision camera {terms} price in {market}"
        return [" ".join(q.split()) for q in queries[: settings.max_queries]]
    if only:
        templates = COUNTRY_QUERIES.get(only, ["{name} {terms} price in " + only, "{name} {terms} supplier " + only])
        return [" ".join(t.format(name=name, terms=terms).split()) for t in templates]
    queries = [f"{name} {terms} price", f"{name} {terms} buy online"]
    if market:
        queries.insert(0, f"{name} {terms} price in {market}")
    return [" ".join(q.split()) for q in queries]


def _prompt(device, items: list[dict], criteria: dict, attempt: int, previous) -> str:
    def group(level):
        return "\n".join(f"- {i['text']}" for i in items if i["level"] == level) or "- (none)"

    lo, hi = criteria.get("budget_min"), criteria.get("budget_max")
    market = _market(criteria)
    parts = [
        f"Device: {device.label}",
        device.search_hint,
        "Required specs:\n" + group("must"),
        "Flexible specs (the buyer accepts nearby values: do NOT put these numbers in the queries):\n"
        + group("flexible"),
        "Preferred specs:\n" + group("nice"),
        f"Budget per unit: {lo if lo is not None else 'any'} to {hi if hi is not None else 'any'} {criteria.get('currency', '')}; "
        f"quantity {criteria.get('quantity', 1)}",
    ]
    if criteria.get("notes"):
        parts.append(f"Buyer notes: {criteria['notes']}")
    if criteria.get("preferred_brand"):
        brand = criteria["preferred_brand"]
        parts.append(f"The buyer prefers {brand}, but other brands are welcome: name {brand} in exactly one query "
                     f"and keep every other query free of brand names.")
    only = seller_country.wanted(criteria)
    if only:
        parts.append(COUNTRY_PROMPT.get(only, f"Only sellers in {only}: every query must find sellers there."))
        if criteria.get("currency") and market != LOCAL_MARKET.get(criteria["currency"]):
            parts.append(f"The budget is in {criteria['currency']} only so prices can be compared: do not aim "
                         f"the queries at the country of that currency.")
    elif market:
        parts.append(f"The buyer is in {market}: make at least one query find shops selling there "
                     f"(e.g. ending in 'price in {market}').")
    if attempt == 1:
        parts.append("Be specific: include the most important required specs in the queries.")
    else:
        parts.append(
            "Earlier queries found too few matching products. Be broader: drop the preferred specs and "
            "the strictest required spec, and try different product-type words.\n"
            "Do not repeat these queries:\n" + "\n".join(f"- {q}" for q in previous)
        )
    return "\n\n".join(parts)


def _llm(model: str | None = None):
    # Reads GROQ_API_KEY from the environment (loaded from .env by app.config).
    return llm.chat(model or settings.groq_model_small, 0.2)


def _llm_queries(device, items, criteria, attempt, previous) -> list[str]:
    if not settings.groq_api_key:
        raise RuntimeError("GROQ_API_KEY is not set (add it to backend/.env)")
    messages = [("system", SYSTEM), ("human", _prompt(device, items, criteria, attempt, previous))]
    plan = llm.call(settings.groq_model_small, QueryPlan, messages, client_for=_llm)
    return plan.queries


def _clean(queries: list[str], previous, cap: int | None = None) -> list[str]:
    """Trim, drop blanks and repeats (including earlier attempts), cap the count."""
    seen = {q.lower() for q in previous}
    out = []
    for q in queries:
        q = " ".join(str(q).split())
        if q and q.lower() not in seen:
            seen.add(q.lower())
            out.append(q)
    return out[: settings.max_queries if cap is None else cap]


def _extra_queries(device, items: list[dict], attempt: int, criteria: dict | None) -> list[str]:
    """More template queries, used only to reach MIN_QUERIES. They follow the seller country, if one is set."""
    name = device.search_term or f"industrial {device.label.lower()}"
    required = [i["term"] for i in items if i["level"] == "must" and i["term"]]
    terms = " ".join(required[: max(1, len(required) - (attempt - 1))] if required else [])
    only = seller_country.wanted(criteria)
    tail = f" {only}" if only else ""
    return [" ".join(q.split()) for q in (f"{name} {terms} supplier{tail}", f"{name} {terms} wholesale{tail}",
                                          f"{name} price list{tail}", f"buy {name}{tail}")]


def _top_up(queries: list[str], device, items, attempt: int, criteria, previous) -> list[str]:
    """Add template queries (not used before) until the mode's min_queries, never more than its max_queries."""
    m = search_mode(criteria)
    want = min(m.min_queries, m.max_queries)
    if len(queries) >= want:
        return queries[: m.max_queries]
    spare = fallback_queries(device, items, attempt, criteria) + _extra_queries(device, items, attempt, criteria)
    return _clean(queries + spare, previous, m.max_queries)[: max(want, len(queries))]


def plan(device_key: str, criteria: dict, attempt: int, previous=()) -> tuple[list[str], str]:
    """Returns (queries, source) where source is 'llm' or 'fallback: <why>'.
    Between the search mode's min_queries and max_queries, unless every template was already used."""
    device = get_device(device_key)
    items = spec_items(device, criteria)
    brand = (criteria or {}).get("preferred_brand")
    try:
        queries = _clean(_llm_queries(device, items, criteria, attempt, previous), previous)
        if not queries:
            raise ValueError("model returned no new queries")
        source = "llm"
    except Exception as e:  # any Groq failure: missing key, rate limit, bad model name, bad output
        log.warning("Query planner fell back to templates: %s: %s", type(e).__name__, e)
        queries = _clean(fallback_queries(device, items, attempt, criteria), previous)
        source = f"fallback: {type(e).__name__}"
    queries = _top_up(queries, device, items, attempt, criteria, previous)
    # one query names the preferred brand, whatever the model wrote; the others don't
    return _clean(brands.brand_mix(queries, brand), previous, search_mode(criteria).max_queries), source
