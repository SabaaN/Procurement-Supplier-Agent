"""Every search should show at least MIN_RESULTS products: full matches first, then the closest ones,
with extra, broader attempts only while fewer than MIN_RESULTS can be shown at all."""
from app.config import settings
from app.graph import nodes
from app.services import query_planner, seller_country

real_plan = query_planner.plan  # captured before the autouse fakes replace it


def _dropped(n, reason="Frame rate: does not meet requirement"):
    return [{"title": f"d{i}", "reasons": [reason], "distance": 1 + i,
             "product": {"title": f"d{i}", "url": f"https://shop/d{i}"}} for i in range(n)]


def _state(full=0, dropped=0, attempts=3, **extra):
    return {"candidates": [{"title": f"c{i}"} for i in range(full)], "dropped": _dropped(dropped),
            "attempts": attempts, **extra}


def test_defaults():
    assert (settings.min_results, settings.max_attempts, settings.max_attempts_for_min) == (5, 3, 5)
    assert (settings.min_queries, settings.max_queries) == (3, 5)


def test_enough_full_matches_stop():
    assert nodes.route_after_filter(_state(full=5, attempts=1)) == "score"


def test_first_attempts_still_look_for_full_matches():
    # 2 full + 10 closest could already fill 5, but the first 3 attempts still try for full matches
    assert nodes.route_after_filter(_state(full=2, dropped=10, attempts=2)) == "plan_queries"


def test_after_max_attempts_closest_matches_fill_the_gap():
    assert nodes.route_after_filter(_state(full=2, dropped=3, attempts=3)) == "score"


def test_extra_attempts_while_fewer_than_five_can_be_shown():
    assert nodes.route_after_filter(_state(full=1, dropped=2, attempts=3)) == "plan_queries"
    assert nodes.route_after_filter(_state(full=1, dropped=2, attempts=4)) == "plan_queries"


def test_extra_attempts_are_capped():
    assert nodes.route_after_filter(_state(full=1, dropped=0, attempts=nodes.mode({}).max_attempts_for_min)) == "score"


def test_daily_limit_or_error_stops_at_once():
    assert nodes.route_after_filter(_state(full=0, attempts=1, llm_limited="Groq daily limit")) == "score"
    assert nodes.route_after_filter(_state(full=0, attempts=1, error="Search failed")) == "score"


def test_foreign_sellers_never_count_or_fill():
    foreign = _dropped(6, reason=seller_country.not_in("Pakistan"))
    state = {"candidates": [], "dropped": foreign, "attempts": 3}
    assert nodes.showable(state) == 0
    assert nodes.route_after_filter(state) == "plan_queries"  # they don't count towards the five


def test_score_tops_up_to_five_with_the_nearest(monkeypatch):
    monkeypatch.setattr(nodes.scoring, "score_products", lambda c, products, checks: [{**p, "match_score": 80} for p in products])
    state = {"criteria": {}, "device_type": "camera", "candidates": [{"title": "c0"}, {"title": "c1"}],
             "dropped": _dropped(6)}
    out = nodes.score(state)["candidates"]
    assert len(out) == 5
    assert [p["title"] for p in out] == ["c0", "c1", "d0", "d1", "d2"]  # nearest first
    assert all(p.get("near_miss") for p in out[2:]) and not any(p.get("near_miss") for p in out[:2])
    assert out[2]["match_score"] < out[0]["match_score"]  # a closest match never looks like a full one


def test_score_adds_nothing_when_five_match(monkeypatch):
    monkeypatch.setattr(nodes.scoring, "score_products", lambda c, products, checks: products)
    state = {"criteria": {}, "device_type": "camera", "candidates": [{"title": f"c{i}"} for i in range(5)],
             "dropped": _dropped(3)}
    assert not any(p.get("near_miss") for p in nodes.score(state)["candidates"])


def test_planner_tops_up_to_three_queries(monkeypatch):
    monkeypatch.setattr(query_planner, "_llm_queries", lambda *a: ["machine vision camera 5MP price"])
    monkeypatch.setattr(query_planner.settings.__class__, "groq_api_key", property(lambda s: "test"))
    queries, source = real_plan("camera", {"min_megapixels": {"value": 5, "required": True}}, 1)
    assert source == "llm" and queries[0] == "machine vision camera 5MP price"
    assert len(queries) == 3 and len(set(q.lower() for q in queries)) == 3


def test_planner_caps_at_five(monkeypatch):
    monkeypatch.setattr(query_planner, "_llm_queries", lambda *a: [f"plc query {i}" for i in range(8)])
    monkeypatch.setattr(query_planner.settings.__class__, "groq_api_key", property(lambda s: "test"))
    queries, _ = real_plan("plc", {}, 1)
    assert queries == [f"plc query {i}" for i in range(5)]


def test_planner_top_up_follows_the_seller_country(monkeypatch):
    monkeypatch.setattr(query_planner, "_llm_queries", lambda *a: ["power supply 24V price in Pakistan"])
    monkeypatch.setattr(query_planner.settings.__class__, "groq_api_key", property(lambda s: "test"))
    queries, _ = real_plan("power_supply", {"seller_country": "Pakistan"}, 1)
    assert len(queries) >= 3 and all("pakistan" in q.lower() or "lahore" in q.lower() for q in queries)


def test_fallback_also_gives_at_least_three(monkeypatch):
    monkeypatch.setattr(query_planner, "_llm_queries", lambda *a: (_ for _ in ()).throw(RuntimeError("down")))
    for device in ("camera", "plc", "nvr", "network_switch"):
        queries, source = real_plan(device, {}, 1)
        assert source.startswith("fallback") and 3 <= len(queries) <= 5, device
