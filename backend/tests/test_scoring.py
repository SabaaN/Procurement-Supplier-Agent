"""The match score: gentle price scoring, a missing price is neutral, the preferred brand counts, and the
details shown when hovering the score."""
from app.graph import nodes, scoring


def product(title, price_buyer, met=(), flags=(), **extra):
    return {"title": title, "price_buyer": price_buyer, "requirements_met": list(met), "flags": list(flags), **extra}


def scores(criteria, products):
    return {p["title"]: p for p in scoring.score_products(criteria, products)}


def test_a_slightly_dearer_product_loses_a_little():
    assert scoring.price_share(100, 100) == 1.0
    assert scoring.price_share(110, 100) == 0.9
    assert scoring.price_share(150, 100) == 0.5
    assert scoring.price_share(200, 100) == 0.0 and scoring.price_share(400, 100) == 0.0


def test_within_the_budget_keeps_at_least_half():
    assert scoring.price_share(250, 100, budget_max=300) == 0.5
    assert scoring.price_share(110, 100, budget_max=300) == 0.9  # the floor doesn't cap a better score
    assert scoring.price_share(350, 100, budget_max=300) == 0.0  # over budget: no floor


def test_few_results_no_longer_punish_the_dearest():
    # before: the dearer of two always scored 0 on price, however close the prices
    s = scores({}, [product("a", 100), product("b", 110)])
    assert s["a"]["match_score"] == 100.0 and s["b"]["match_score"] == 94.0


def test_a_missing_price_is_neutral_and_not_counted_twice():
    s = scores({}, [product("priced", 100), product("on request", None, flags=["price_missing"])])
    assert s["on request"]["match_score"] == 70.0  # it was 30
    assert s["on request"]["score_detail"]["warnings"] == [] and not s["on request"]["score_detail"]["price_known"]


def test_the_preferred_brand_counts_as_a_preference():
    s = scores({"preferred_brand": "Basler"}, [product("ace", None, brand="Basler"), product("other", None, brand="Hikvision")])
    assert s["ace"]["score_breakdown"]["preferences"] == 1.0 and s["other"]["score_breakdown"]["preferences"] == 0.0
    assert s["ace"]["match_score"] > s["other"]["match_score"]
    assert s["ace"]["score_detail"]["brand_matched"] is True and s["other"]["score_detail"]["brand_matched"] is False


def test_brand_plus_specs_share_the_preferences_part():
    crit = {"min_fps": {"value": 30.0, "required": False}, "preferred_brand": "Basler"}
    s = scores(crit, [product("x", 100, met=["Frame rate"], brand="Hikvision")])
    assert s["x"]["score_breakdown"]["preferences"] == 0.5
    assert (s["x"]["score_detail"]["preferences_met"], s["x"]["score_detail"]["preferences_of"]) == (1, 2)


def test_detail_says_what_the_score_was_based_on():
    d = scores({}, [product("a", 100)])["a"]["score_detail"]
    assert d["basis"] == "price_and_detail" and d["preferences_of"] == 0
    d = scores({"min_fps": {"value": 30.0, "required": False}}, [product("a", 100)])["a"]["score_detail"]
    assert d["basis"] == "preferences"


def test_detail_has_price_position_budget_and_warnings():
    s = scores({"budget_max": 115}, [product("a", 100), product("b", 120, flags=["currency_unknown", "price_missing"])])
    assert s["b"]["score_detail"]["price_above_cheapest"] == 0.2
    assert s["b"]["score_detail"]["within_budget"] is False and s["a"]["score_detail"]["within_budget"] is True
    assert s["b"]["score_detail"]["warnings"] == ["currency_unknown"]


def test_a_closest_match_records_its_penalty(monkeypatch):
    state = {"criteria": {}, "device_type": "camera", "candidates": [],
             "dropped": [{"title": "d", "reasons": ["Frame rate: does not meet requirement"], "distance": 1,
                          "product": {"title": "d", "url": "https://shop/d", "price_buyer": 100}}]}
    out = nodes.score(state)["candidates"][0]
    assert out["near_miss"] and out["score_detail"]["near_miss_penalty"] == nodes.NEAR_MISS_PENALTY
