"""Settings from environment variables (and a .env file in backend/)."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # finds backend/.env by walking up from this file

BACKEND_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    groq_api_key: str | None = os.getenv("GROQ_API_KEY")
    tavily_api_key: str | None = os.getenv("TAVILY_API_KEY")
    groq_model_small: str = os.getenv("GROQ_MODEL_SMALL", "openai/gpt-oss-20b")
    max_queries: int = int(os.getenv("MAX_QUERIES", "5"))  # web searches per attempt (1 Tavily credit each)
    min_queries: int = int(os.getenv("MIN_QUERIES", "3"))  # fewer from the model are topped up from templates
    min_results: int = int(os.getenv("MIN_RESULTS", "7"))  # products every search should show
    max_attempts: int = int(os.getenv("MAX_ATTEMPTS", "3"))  # attempts that try for full matches
    # extra, broader attempts allowed only while fewer than MIN_RESULTS products can be shown at all
    max_attempts_for_min: int = int(os.getenv("MAX_ATTEMPTS_FOR_MIN", "5"))
    results_per_query: int = 5

    # page fetching
    # new pages fetched per search attempt. Each one costs a Groq extraction call: lower this
    # if the progress panel shows many "failed" extractions (Groq rate limits on the free tier).
    max_pages_per_attempt: int = int(os.getenv("MAX_PAGES_PER_ATTEMPT", "12"))
    fetch_workers: int = int(os.getenv("FETCH_WORKERS", "10"))  # parallel downloads
    # seconds to wait for a site. A slow site holds up its whole batch, and few product pages that
    # take longer than this to answer are worth the wait.
    fetch_timeout: float = float(os.getenv("FETCH_TIMEOUT", "8"))
    # sites that timed out this many times in SLOW_SITE_HOURS are skipped until then (0 turns this off)
    slow_site_failures: int = int(os.getenv("SLOW_SITE_FAILURES", "2"))
    slow_site_hours: float = float(os.getenv("SLOW_SITE_HOURS", "24"))
    robots_timeout: float = 4.0  # robots.txt is small: a site that can't send it quickly is treated as allowing
    max_page_bytes: int = 2_000_000  # stop downloading a page after this
    # cleaned text sent to the model per page: about 1 token per 4 characters. Spec tables and the price
    # box are kept first, so most product pages need far less than this.
    max_page_chars: int = int(os.getenv("MAX_PAGE_CHARS", "8000"))
    min_page_chars: int = 200  # less than this = probably a JavaScript-only page
    respect_robots: bool = True
    user_agent: str = "ProcurementAgent/0.1 (product research)"

    # filtering. Off: a required spec the page doesn't mention keeps the product, flagged and ranked
    # lower. On (STRICT_REQUIREMENTS=1): such products are dropped, as before.
    strict_requirements: bool = os.getenv("STRICT_REQUIREMENTS", "0").lower() in ("1", "true", "yes")

    # sites that never sell the product: their links are dropped before any page is read
    skip_domains: tuple[str, ...] = tuple(
        d.strip().lower()
        for d in os.getenv(
            "SKIP_DOMAINS",
            "youtube.com,youtu.be,facebook.com,instagram.com,tiktok.com,twitter.com,x.com,linkedin.com,"
            "pinterest.com,reddit.com,quora.com,wikipedia.org,medium.com",
        ).split(",")
        if d.strip()
    )

    # how far "Flexible" stretches
    flexible_tolerance: float = float(os.getenv("FLEXIBLE_TOLERANCE", "0.2"))  # 5 MP flexible accepts 4 MP
    budget_tolerance: float = float(os.getenv("BUDGET_TOLERANCE", "0.15"))  # flexible budget: up to 15% over
    cheap_ratio: float = float(os.getenv("CHEAP_RATIO", "0.5"))  # below half the minimum budget: flagged
    closest_matches: int = int(os.getenv("CLOSEST_MATCHES", "5"))  # shown when nothing matches fully

    # listing pages ("5MP cameras - 24 items"): product links read one level deeper
    listing_links_per_page: int = int(os.getenv("LISTING_LINKS_PER_PAGE", "4"))
    max_followed_per_attempt: int = int(os.getenv("MAX_FOLLOWED_PER_ATTEMPT", "12"))

    # cache
    cache_ttl_hours: float = 24  # downloaded pages: fetched again after a day (no model call)
    # what the model read off a page: specs rarely change, so readings are reused for days. Prices in
    # them can be up to this old; lower it if prices move fast.
    extraction_cache_hours: float = float(os.getenv("EXTRACTION_CACHE_DAYS", "7")) * 24
    # Reasoning models (gpt-oss) think before answering, and those hidden tokens count towards the
    # daily limit. "low" is plenty for reading specs off a page; "" sends nothing (Groq's default).
    groq_reasoning_effort: str = os.getenv("GROQ_REASONING_EFFORT", "low")
    # Used when a model hits its daily limit; it has its own allowance. "" turns the backup off.
    groq_fallback_model: str = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-120b")
    extract_retry_wait: float = 5.0  # seconds to wait before retrying a failed Groq call
    # Groq's per-minute token limit for each model (free tier: 8,000). Calls wait for room under it
    # instead of hitting it and failing. 0 turns the pacing off (e.g. on a paid plan).
    groq_tokens_per_minute: int = int(os.getenv("GROQ_TOKENS_PER_MINUTE", "8000"))
    # Use GROQ_FALLBACK_MODEL too whenever the main model is at its per-minute limit. Each model has its
    # own per-minute allowance, so pages are read about twice as fast. 0: the backup is used only once
    # the main model's daily allowance is gone.
    # Look in the products already read before searching the web. When enough saved products from the
    # last CATALOG_MAX_AGE_DAYS match, the search finishes at once (no web search, no Groq tokens).
    catalog_first: bool = os.getenv("CATALOG_FIRST", "1").lower() in ("1", "true", "yes")
    catalog_max_age_days: float = float(os.getenv("CATALOG_MAX_AGE_DAYS", "7"))
    groq_spread_models: bool = os.getenv("GROQ_SPREAD_MODELS", "1").lower() in ("1", "true", "yes")
    db_path: Path = BACKEND_DIR / "data" / "app.db"

settings = Settings()


def _env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


@dataclass(frozen=True)
class SearchMode:
    """The limits of one kind of search. The buyer picks Quick or Detailed on the form."""
    name: str
    min_results: int  # products every search should show (closest matches fill the gap)
    max_attempts: int  # attempts that look for min_results full matches
    max_attempts_for_min: int  # extra, broader attempts only while fewer than min_results can be shown
    min_queries: int  # web searches per attempt (1 Tavily credit each, 2 when search_depth is advanced)
    max_queries: int
    max_pages: int  # pages read per attempt (one Groq call each)
    max_followed: int  # product links followed from shop category pages, per attempt
    page_chars: int  # page text sent to the model
    use_saved: bool  # check products from recent searches first (often instant, no tokens)
    search_depth: str  # Tavily: "basic" (1 credit) or "advanced" (2 credits, more relevant results)
    brand_queries: int  # searches that name the preferred brand, when one is chosen (the others name none)
    page_seconds: float  # one page download, start to finish (redirects and slow sites included)
    step_seconds: float  # all of an attempt's downloads; pages not done by then are skipped


# Quick: one attempt, fewer pages, saved products first. For a fast price check or a common product.
QUICK = SearchMode(
    name="quick",
    min_results=_env_int("QUICK_MIN_RESULTS", 5),
    max_attempts=_env_int("QUICK_MAX_ATTEMPTS", 1),
    max_attempts_for_min=_env_int("QUICK_MAX_ATTEMPTS_FOR_MIN", 2),
    min_queries=_env_int("QUICK_QUERIES", 3),
    max_queries=_env_int("QUICK_QUERIES", 3),
    max_pages=_env_int("QUICK_MAX_PAGES", 8),
    max_followed=_env_int("QUICK_MAX_FOLLOWED", 0),
    page_chars=_env_int("QUICK_PAGE_CHARS", 6000),
    use_saved=True,
    search_depth=os.getenv("QUICK_SEARCH_DEPTH", "basic"),
    brand_queries=_env_int("QUICK_BRAND_QUERIES", 1),
    page_seconds=float(os.getenv("QUICK_PAGE_SECONDS", "5")),
    step_seconds=float(os.getenv("QUICK_STEP_SECONDS", "12")),
)

# Detailed: always a fresh web search, more queries and pages, longer page text, retries until min_results.
# It keeps the older setting names (MIN_RESULTS, MAX_ATTEMPTS, ...) so existing .env files still apply.
DETAILED = SearchMode(
    name="detailed",
    min_results=settings.min_results,
    max_attempts=settings.max_attempts,
    max_attempts_for_min=settings.max_attempts_for_min,
    min_queries=settings.min_queries,
    max_queries=settings.max_queries,
    max_pages=settings.max_pages_per_attempt,
    max_followed=settings.max_followed_per_attempt,
    page_chars=_env_int("DETAILED_PAGE_CHARS", 10000),
    use_saved=False,
    search_depth=os.getenv("DETAILED_SEARCH_DEPTH", "basic"),
    brand_queries=_env_int("DETAILED_BRAND_QUERIES", 2),
    page_seconds=float(os.getenv("DETAILED_PAGE_SECONDS", "8")),
    step_seconds=float(os.getenv("DETAILED_STEP_SECONDS", "20")),
)

MODES = {"quick": QUICK, "detailed": DETAILED}
# used when a search names no mode (older saved searches, API callers)
DEFAULT_MODE: str = os.getenv("DEFAULT_SEARCH_MODE", "quick")


def search_mode(criteria: dict | None) -> SearchMode:
    """The buyer's choice, or DEFAULT_MODE when none is given."""
    return MODES.get((criteria or {}).get("search_mode") or DEFAULT_MODE, QUICK)


# downloaded page text is kept long enough for the longest mode; each mode trims it before reading
PAGE_TEXT_LIMIT = max(settings.max_page_chars, QUICK.page_chars, DETAILED.page_chars)
