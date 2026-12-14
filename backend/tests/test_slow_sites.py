"""Slow websites: a time limit per page, a time limit for the whole download step, and a list of sites that
keep timing out (skipped for a while, except big marketplaces). The 5 / 7 minimums still hold."""
import time

import httpx

from app import config
from app.graph import nodes
from app.services import cache, page_fetcher, web_search
from app.services.page_fetcher import TIMEOUT, FetchResult

real_fetch_page = page_fetcher.fetch_page  # captured before the autouse fakes replace it
PAGE = "<html><body><h1>Industrial camera</h1>" + "<p>5MP GigE camera, price Rs 9,000.</p>" * 40 + "</body></html>"


# ---- a time limit for each page ----

def test_a_page_that_trickles_in_times_out():
    def slow_body():
        for _ in range(20):
            time.sleep(0.1)
            yield PAGE[:200].encode()

    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, headers={"content-type": "text/html"}, content=slow_body())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    started = time.monotonic()
    r = real_fetch_page("https://slow.test/cam", client, max_seconds=0.5)
    assert r.error == TIMEOUT and not r.ok
    assert time.monotonic() - started < 1.5  # stopped at the limit, not after the whole page (2 s)


def test_a_fast_page_is_unaffected():
    client = httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)))
    assert real_fetch_page("https://fast.test/cam", client, max_seconds=0.5).ok


# ---- a time limit for the whole step ----

def test_pages_still_downloading_at_the_step_limit_are_skipped(monkeypatch):
    def fetch(url, client=None, max_seconds=None):
        if "slow" in url:
            time.sleep(3)
        return FetchResult(url, True, text="Industrial camera 5MP " * 40)

    monkeypatch.setattr(page_fetcher, "fetch_page", fetch)
    m = config.DETAILED.__class__(**{**config.DETAILED.__dict__, "step_seconds": 0.4})
    started = time.monotonic()
    pages = nodes._fetch(["https://fast.test/1", "https://slow.test/2", "https://fast.test/3"], {}, m=m)
    assert time.monotonic() - started < 2  # didn't wait the 3 s for the slow site
    assert [p["ok"] for p in pages] == [True, False, True]
    assert pages[1]["error"] == nodes.STEP_LIMIT


# ---- the slow-site list ----

def _timeouts(monkeypatch, slow_hosts, calls):
    def fetch(url, client=None, max_seconds=None):
        calls.append(url)
        if page_fetcher.host(url) in slow_hosts:
            return FetchResult(url, False, error=TIMEOUT)
        return FetchResult(url, True, text="Industrial camera 5MP " * 40)
    monkeypatch.setattr(page_fetcher, "fetch_page", fetch)


def test_a_site_that_times_out_twice_is_skipped(monkeypatch):
    calls = []
    _timeouts(monkeypatch, {"slowshop.pk"}, calls)
    nodes._fetch(["https://slowshop.pk/a"], {})
    assert "slowshop.pk" not in cache.slow_sites()  # once is not enough: could be a bad moment
    nodes._fetch(["https://www.slowshop.pk/b"], {})
    assert "slowshop.pk" in cache.slow_sites()
    calls.clear()
    page = nodes._fetch(["https://slowshop.pk/c"], {})[0]
    assert calls == [] and page["error"] == nodes.SLOW_SITE  # skipped without a download


def test_a_site_that_answers_is_taken_off_the_list(monkeypatch):
    calls = []
    _timeouts(monkeypatch, {"shop.pk"}, calls)
    nodes._fetch(["https://shop.pk/a"], {})
    _timeouts(monkeypatch, set(), calls)
    nodes._fetch(["https://shop.pk/b"], {})  # answered: the count starts again
    _timeouts(monkeypatch, {"shop.pk"}, calls)
    nodes._fetch(["https://shop.pk/c"], {})
    assert "shop.pk" not in cache.slow_sites()


def test_marketplaces_are_never_listed(monkeypatch):
    calls = []
    _timeouts(monkeypatch, {"alibaba.com", "daraz.pk"}, calls)
    for i in range(3):
        nodes._fetch([f"https://www.alibaba.com/p{i}", f"https://www.daraz.pk/p{i}"], {})
    assert cache.slow_sites() == set()


def test_the_list_forgets_after_the_time_window(monkeypatch):
    for _ in range(2):
        cache.site_timed_out("old.pk")
    monkeypatch.setattr(cache.settings.__class__, "slow_site_hours", property(lambda s: 0))
    assert "old.pk" not in cache.slow_sites()


def test_the_list_can_be_turned_off(monkeypatch):
    for _ in range(3):
        cache.site_timed_out("off.pk")
    monkeypatch.setattr(cache.settings.__class__, "slow_site_failures", property(lambda s: 0))
    assert cache.slow_sites() == set()


def test_each_mode_has_its_own_limits():
    assert (config.QUICK.page_seconds, config.QUICK.step_seconds) == (5, 12)
    assert (config.DETAILED.page_seconds, config.DETAILED.step_seconds) == (8, 20)
    assert (config.settings.slow_site_failures, config.settings.slow_site_hours) == (2, 24)


# ---- the minimums still hold when sites are slow ----

def test_minimums_hold_when_a_quarter_of_sites_time_out(monkeypatch):
    from tests.test_search_modes import DETAILED, QUICK, run, start
    monkeypatch.setitem(config.MODES, "quick", config.QUICK)  # the real minimums: 5 and 7
    monkeypatch.setitem(config.MODES, "detailed", config.DETAILED)
    # every page on its own site; every 4th site times out
    monkeypatch.setattr(web_search, "search_web", lambda q, max_results=None, country=None, depth="basic": [
        {"url": f"https://{q}-{i}.test/p", "title": "", "snippet": "", "score": 1.0} for i in range(3)])
    n = {}

    def fetch(url, client=None, max_seconds=None):
        i = n.setdefault(url, len(n))
        if i % 4 == 3:
            return FetchResult(url, False, error=TIMEOUT)
        return page_fetcher.FetchResult(url, True, text="Stub camera page. Price Rs 9,000. " * 10)

    monkeypatch.setattr(page_fetcher, "fetch_page", fetch)
    assert len(run(start({**QUICK, "budget_max": 9000}))["candidates"]) == 5
    assert len(run(start({**DETAILED, "budget_max": 9000}))["candidates"]) == 7


def test_zero_turns_the_time_limits_off(monkeypatch):
    seen = []

    def fetch(url, client=None, max_seconds=None):
        seen.append(max_seconds)
        time.sleep(0.3)
        return FetchResult(url, True, text="Industrial camera 5MP " * 40)

    monkeypatch.setattr(page_fetcher, "fetch_page", fetch)
    m = config.DETAILED.__class__(**{**config.DETAILED.__dict__, "page_seconds": 0, "step_seconds": 0})
    assert all(p["ok"] for p in nodes._fetch(["https://a.test/1", "https://b.test/2"], {}, m=m))
    assert seen == [None, None]
