"""Quick and Detailed search: each mode's limits on attempts, queries, pages, page text and saved products."""
import dataclasses

from app import config
from app.devices.camera import CameraCriteria
from app.graph import nodes
from app.services import catalog, extractor, query_planner, web_search

real_plan = query_planner.plan  # captured before the autouse fakes replace it
QUICK = {"search_mode": "quick"}
DETAILED = {"search_mode": "detailed"}


def run(state: dict) -> dict:
    """The device subgraph as a plain loop (as in test_nodes)."""
    while True:
        for step in (nodes.plan_queries, nodes.search, nodes.fetch_clean, nodes.extract,
                     nodes.convert_prices, nodes.filter_products):
            state = {**state, **step(state)}
        if nodes.route_after_filter(state) == "score":
            return {**state, **nodes.score(state)}


def start(raw: dict) -> dict:
    state = {"device_type": "camera", "raw_criteria": raw}
    return {**state, **nodes.parse_requirements(state)}


def test_defaults():
    q, d = config.QUICK, config.DETAILED
    assert (q.min_results, q.max_attempts, q.max_queries, q.max_pages, q.max_followed, q.page_chars) == (5, 1, 3, 8, 0, 6000)
    assert q.max_attempts_for_min == 2
    assert q.use_saved and q.search_depth == "basic"
    assert (d.min_results, d.max_attempts, d.max_attempts_for_min) == (7, 3, 5)
    assert (d.min_queries, d.max_queries, d.max_pages, d.max_followed, d.page_chars) == (3, 5, 12, 12, 10000)
    assert not d.use_saved and d.search_depth == "basic"
    assert config.PAGE_TEXT_LIMIT >= d.page_chars  # downloads keep enough text for Detailed


def test_the_buyer_picks_the_mode(monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_MODE", "quick")
    name = lambda c: config.search_mode(c).name
    assert name(None) == name({}) == "quick"
    assert name(DETAILED) == "detailed" and name(QUICK) == "quick"
    assert name({"search_mode": "nonsense"}) == "quick"


def test_real_minimums_quick_five_detailed_seven(monkeypatch):
    """With the real defaults (the other tests use 3 and 5), Quick shows 5 products and Detailed 7."""
    monkeypatch.setitem(config.MODES, "quick", config.QUICK)
    monkeypatch.setitem(config.MODES, "detailed", config.DETAILED)
    quick = run(start({**QUICK, "budget_max": 9000}))  # only one stub product fits the budget
    assert len(quick["candidates"]) == 5 and quick["attempts"] <= 2
    detailed = run(start({**DETAILED, "budget_max": 9000}))
    assert len(detailed["candidates"]) == 7 and detailed["attempts"] <= 5
    assert sum(not p.get("near_miss") for p in detailed["candidates"]) == 1  # the rest are closest matches


def test_detailed_always_searches_fresh():
    assert CameraCriteria(search_mode="detailed").fresh_search is True
    assert CameraCriteria(search_mode="quick").fresh_search is False
    assert CameraCriteria().search_mode is None  # older searches: DEFAULT_SEARCH_MODE


def test_quick_is_one_attempt_and_shows_at_least_three():
    s = run(start({**QUICK, "budget_max": 9000}))  # only one stub product fits the budget
    assert s["attempts"] == 1
    assert len(s["candidates"]) == 3 and sum(not p.get("near_miss") for p in s["candidates"]) == 1


def test_detailed_keeps_going_for_five():
    s = run(start({**DETAILED, "budget_max": 9000}))
    assert s["attempts"] == 3 and len(s["candidates"]) == 5


def test_quick_stops_when_three_match():
    state = {"criteria": QUICK, "candidates": [{}] * 3, "dropped": [], "attempts": 1}
    assert nodes.route_after_filter(state) == "score"
    assert nodes.route_after_filter({**state, "criteria": DETAILED}) == "plan_queries"


def test_quick_reads_fewer_pages_and_follows_no_links():
    urls = [f"https://x.test/{i}" for i in range(20)]
    assert len(nodes.fetch_clean({"criteria": QUICK, "urls": urls, "pages": []})["pages"]) == 8
    assert len(nodes.fetch_clean({"criteria": DETAILED, "urls": urls, "pages": []})["pages"]) == 12
    listing = [({"links": {"products": [f"https://x.test/p{i}" for i in range(9)]}}, "listing", None)]
    assert nodes._listing_links(listing, set(), config.QUICK.max_followed) == []
    assert len(nodes._listing_links(listing, set(), config.DETAILED.max_followed)) == 4  # 4 per listing page


def test_each_mode_sends_its_own_page_length(monkeypatch):
    seen = []
    monkeypatch.setattr(extractor, "extract_page", lambda key, url, title, text: (seen.append(len(text)), ("other", None))[1])
    page = {"url": "https://x.test/long", "ok": True, "title": "", "links": {},
            "text": "Industrial camera 5MP price Rs 9,000. " + "spec line " * 3000}
    for criteria in (QUICK, DETAILED):
        nodes.extract({"device_type": "camera", "criteria": criteria, "pages": [{**page, "url": page["url"] + criteria["search_mode"]}]})
    assert seen[0] <= 6000 < seen[1] <= 10000


def test_quick_plans_three_queries_detailed_up_to_five(monkeypatch):
    monkeypatch.setattr(query_planner, "_llm_queries", lambda *a: [f"camera query {i}" for i in range(8)])
    monkeypatch.setattr(query_planner.settings.__class__, "groq_api_key", property(lambda s: "test"))
    assert len(real_plan("camera", QUICK, 1)[0]) == 3
    assert len(real_plan("camera", DETAILED, 1)[0]) == 5


def test_search_depth_follows_the_mode(monkeypatch):
    depths = []
    monkeypatch.setattr(web_search, "search_web", lambda q, max_results=None, country=None, depth="basic": depths.append(depth) or [])
    monkeypatch.setitem(config.MODES, "detailed", dataclasses.replace(config.DETAILED, search_depth="advanced"))
    nodes.search({"criteria": QUICK, "queries": ["a"]})
    nodes.search({"criteria": DETAILED, "queries": ["b"]})
    assert depths == ["basic", "advanced"]


def test_detailed_never_answers_from_saved_products(monkeypatch):
    monkeypatch.setattr(catalog, "ENABLED", True)
    monkeypatch.setattr(catalog, "recall", lambda device: [{"title": "saved", "source_url": "https://saved.test/1"}])
    assert nodes.recall_saved({"device_type": "camera", "criteria": QUICK})["recalled"]
    assert nodes.recall_saved({"device_type": "camera", "criteria": DETAILED})["recalled"] == []
