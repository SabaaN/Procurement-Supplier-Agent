"""Pages are read as soon as each one downloads, and a listing page's product links start downloading while
the other pages are still being read. Same products as downloading everything first."""
import time

from app import config
from app.devices import get_device
from app.graph import nodes
from app.services import extractor, page_fetcher
from app.services.page_fetcher import FetchResult

TEXT = "Industrial camera 5MP GigE. Price Rs 9,000. " * 20


def _state(urls, **extra):
    return {"device_type": "camera", "criteria": {"search_mode": "detailed"}, "urls": urls, "hits": [],
            "pages": [], **extra}


def test_a_page_is_read_before_the_slowest_download_finishes(monkeypatch):
    started = time.monotonic()
    read_at = {}

    def fetch(url, client=None, max_seconds=None):
        if "slow" in url:
            time.sleep(1.5)
        return FetchResult(url, True, text=TEXT)

    def read(device_key, url, title, text):
        read_at[url] = time.monotonic() - started
        return "product", get_device(device_key).stub_spec(len(read_at), url).model_dump(mode="json")

    monkeypatch.setattr(page_fetcher, "fetch_page", fetch)
    monkeypatch.setattr(extractor, "extract_page", read)
    out = nodes.read_pages(_state(["https://slow.test/a", "https://fast.test/b"]))
    assert read_at["https://fast.test/b"] < 1.0  # read while the slow page was still downloading
    assert read_at["https://slow.test/a"] >= 1.5
    assert len(out["products"]) == 2 and len(out["pages"]) == 2


def test_listing_links_download_while_other_pages_are_read(monkeypatch):
    started = time.monotonic()
    events = []
    products = [f"https://shop.test/p{i}" for i in range(3)]

    def fetch(url, client=None, max_seconds=None):
        if "/p" in url:
            events.append(("download", url, time.monotonic() - started))
        if "slowread" in url:
            time.sleep(0.3)  # arrives after the listing page
        return FetchResult(url, True, text=TEXT, links={"products": products} if "listing" in url else {})

    def read(device_key, url, title, text):
        if "listing" in url:
            return "listing", None
        if "slowread" in url:
            time.sleep(0.6)  # a slow model call
        events.append(("read", url, time.monotonic() - started))
        return "product", get_device(device_key).stub_spec(len(events), url).model_dump(mode="json")

    monkeypatch.setattr(page_fetcher, "fetch_page", fetch)
    monkeypatch.setattr(extractor, "extract_page", read)
    out = nodes.read_pages(_state(["https://shop.test/listing", "https://other.test/slowread"]))
    slow_read_done = next(t for kind, url, t in events if kind == "read" and "slowread" in url)
    first_link_download = min(t for kind, url, t in events if kind == "download")
    assert first_link_download < slow_read_done  # links were already downloading during the slow read
    assert sorted(out["urls"][2:]) == sorted(products) and len(out["products"]) == 4


def test_followed_links_are_one_level_and_capped(monkeypatch):
    def fetch(url, client=None, max_seconds=None):
        links = {"products": [f"{url.rstrip('/')}/item{i}" for i in range(10)]}  # every page lists 10 more
        return FetchResult(url, True, text=TEXT, links=links)

    monkeypatch.setattr(page_fetcher, "fetch_page", fetch)
    monkeypatch.setattr(extractor, "extract_page", lambda *a: ("listing", None))  # every page is a listing
    out = nodes.read_pages(_state([f"https://s{i}.test/" for i in range(5)]))
    followed = out["urls"][5:]
    per_page = config.settings.listing_links_per_page
    assert len(followed) == min(config.DETAILED.max_followed, 5 * per_page)  # 12: the per-attempt cap
    assert not any("/item0/item" in u for u in followed)  # links found on followed pages aren't followed


def test_quick_follows_no_links(monkeypatch):
    monkeypatch.setattr(page_fetcher, "fetch_page", lambda url, client=None, max_seconds=None: FetchResult(
        url, True, text=TEXT, links={"products": ["https://shop.test/p1"]}))
    monkeypatch.setattr(extractor, "extract_page", lambda *a: ("listing", None))
    monkeypatch.setitem(config.MODES, "quick", config.QUICK)
    out = nodes.read_pages({**_state(["https://shop.test/list"]), "criteria": {"search_mode": "quick"}})
    assert out["urls"] == ["https://shop.test/list"]


def test_same_products_as_downloading_everything_first(monkeypatch):
    def fetch(url, client=None, max_seconds=None):
        time.sleep(0.02 * (hash(url) % 5))  # finish in a mixed-up order
        links = {"products": [f"https://shop.test/x{i}" for i in range(6)]} if "list" in url else {}
        return FetchResult(url, True, text=TEXT, links=links)

    ids = {}

    def read(device_key, url, title, text):
        if "list" in url:
            return "listing", None
        return "product", get_device(device_key).stub_spec(ids.setdefault(url, len(ids)), url).model_dump(mode="json")

    monkeypatch.setattr(page_fetcher, "fetch_page", fetch)
    monkeypatch.setattr(extractor, "extract_page", read)
    urls = ["https://shop.test/list"] + [f"https://p{i}.test/" for i in range(6)]
    together = nodes.read_pages(_state(urls))
    state = _state(urls)
    state = {**state, **nodes.fetch_clean(state)}
    one_by_one = nodes.extract(state)
    assert {p["source_url"] for p in together["products"]} == {p["source_url"] for p in one_by_one["products"]}
    assert len(together["products"]) == 6 + 4  # 6 pages + 4 links followed from the listing


def test_failed_downloads_are_kept_but_not_read(monkeypatch):
    read = []
    monkeypatch.setattr(page_fetcher, "fetch_page", lambda url, client=None, max_seconds=None: FetchResult(
        url, "bad" not in url, text=TEXT, error=None if "bad" not in url else "HTTP 404"))
    monkeypatch.setattr(extractor, "extract_page", lambda k, url, t, x: (read.append(url), ("other", None))[1])
    out = nodes.read_pages(_state(["https://bad.test/1", "https://good.test/2"]))
    assert read == ["https://good.test/2"] and len(out["pages"]) == 2
