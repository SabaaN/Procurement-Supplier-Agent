"""Preferred brand: favoured in the search and the ranking, never a filter."""
import csv
import io

import pytest
from fastapi.testclient import TestClient

from app.devices import DEVICES, get_device
from app.devices.camera import CameraCriteria
from app.graph import nodes
from app.main import app
from app.services import brands, query_planner, web_search

real_plan = query_planner.plan  # captured before the autouse fakes replace it
real_search_web = web_search.search_web  # the real one, for the site: test


# ---- the dropdown ----

def test_every_device_offers_its_own_brands():
    for d in DEVICES.values():
        field = next(f for f in d.fields if f.name == "preferred_brand")
        assert field.kind == "select" and field.options == list(d.brands) and not field.has_required_toggle
    assert "Hikvision" in get_device("nvr").brands and "Mean Well" in get_device("power_supply").brands


def test_the_choice_is_optional_and_short():
    assert CameraCriteria().preferred_brand is None
    assert CameraCriteria(preferred_brand="Basler").preferred_brand == "Basler"
    with pytest.raises(ValueError):
        CameraCriteria(preferred_brand="x" * 61)


# ---- is this product the brand? ----

@pytest.mark.parametrize("product, brand, want", [
    ({"brand": "Hikvision"}, "Hikvision", True),
    ({"title": "Hikvision DS-7616NI-Q2/16P 16CH NVR"}, "Hikvision", True),
    ({"title": "MEANWELL HDR-60-24 DIN rail"}, "Mean Well", True),  # written without the space
    ({"title": "Mean-Well LRS-350-24"}, "Mean Well", True),
    ({"title": "PLC", "company_name": "Phoenix Contact GmbH"}, "Phoenix Contact", True),
    ({"title": "16 port switch", "source_url": "https://www.tp-link.com/pk/p"}, "TP-Link", True),  # maker's site
    ({"title": "NVR", "source_url": "https://www.hikvision.com/en/p"}, "Hikvision", True),
    ({"title": "Dahua NVR4216"}, "Hikvision", False),
    ({"title": "Hand tools set"}, "LS", False),  # a short name doesn't match inside words
    ({"title": "Sickle"}, "Sick", False),
    ({"title": "anything"}, None, False),
])
def test_matching(product, brand, want):
    assert brands.matches(product, brand) is want


# ---- one query names the brand, the others don't ----

def test_a_brand_query_is_swapped_in():
    qs = ["16 channel NVR price in Pakistan", "NVR 16CH PoE Karachi", "16 channel NVR buy online"]
    assert brands.brand_mix(qs, "Hikvision") == [
        "16 channel NVR price in Pakistan", "NVR 16CH PoE Karachi", "Hikvision 16 channel NVR price in Pakistan"]


def test_only_one_query_keeps_the_brand():
    qs = ["Hikvision NVR 16 channel", "Hikvision PoE NVR", "hikvision nvr price"]
    out = brands.brand_mix(qs, "Hikvision")
    assert out == ["Hikvision NVR 16 channel", "PoE NVR", "nvr price"]


def test_a_single_query_gets_a_brand_twin():
    assert brands.brand_mix(["24V DIN rail power supply"], "Mean Well") == [
        "24V DIN rail power supply", "Mean Well 24V DIN rail power supply"]


def test_no_brand_changes_nothing():
    assert brands.brand_mix(["a", "b"], None) == ["a", "b"]


def test_the_planner_applies_it(monkeypatch):
    monkeypatch.setattr(query_planner, "_llm_queries", lambda *a: ["16 port PoE switch", "PoE switch 16 port price"])
    monkeypatch.setattr(query_planner.settings.__class__, "groq_api_key", property(lambda s: "test"))
    queries, source = real_plan("network_switch", {"preferred_brand": "TP-Link", "search_mode": "quick"}, 1)
    # Quick: one brand search first, then the model's brand-free ones
    assert source == "llm" and queries == ["TP-Link network switch", "16 port PoE switch", "PoE switch 16 port price"]
    queries, _ = real_plan("network_switch", {"preferred_brand": "TP-Link", "search_mode": "detailed"}, 1)
    # Detailed: two, one of them on the maker's website
    assert queries[:2] == ["TP-Link network switch", "site:tp-link.com TP-Link network switch"]
    assert not any("TP-Link" in q for q in queries[2:])


def test_the_fallback_applies_it_too(monkeypatch):
    monkeypatch.setattr(query_planner, "_llm_queries", lambda *a: (_ for _ in ()).throw(RuntimeError("no Groq")))
    queries, source = real_plan("nvr", {"preferred_brand": "Dahua", "currency": "PKR", "search_mode": "quick"}, 1)
    assert source.startswith("fallback") and sum(brands.names_brand(q, "Dahua") for q in queries) == 1


def test_the_prompt_leaves_brands_out_of_the_models_queries():
    prompt = query_planner._prompt(get_device("nvr"), [], {"preferred_brand": "Dahua"}, 1, [])
    assert "prefers Dahua" in prompt and "added separately" in prompt


def test_brand_searches_are_plain_and_never_aimed_at_a_country():
    camera = get_device("camera")
    crit = {"preferred_brand": "Cognex", "currency": "PKR", "search_mode": "detailed",
            "min_megapixels": {"value": 5, "required": True}}
    qs = query_planner.brand_queries(camera, query_planner.spec_items(camera, crit), 1, crit)
    assert qs == ["Cognex 5 MP camera", "site:cognex.com Cognex 5 MP camera"]


def test_with_a_seller_country_brand_searches_name_it_and_skip_the_makers_site():
    camera = get_device("camera")
    crit = {"preferred_brand": "Cognex", "seller_country": "Pakistan", "search_mode": "detailed"}
    qs = query_planner.brand_queries(camera, [], 1, crit)
    assert len(qs) == 2 and all("Pakistan" in q for q in qs) and not any(q.startswith("site:") for q in qs)


def test_a_brand_without_a_known_website_gets_two_plain_searches():
    qr = get_device("qr_scanner")
    qs = query_planner.brand_queries(qr, [], 1, {"preferred_brand": "Netum", "search_mode": "detailed"})
    assert qs == ["Netum QR code scanner", "Netum QR code scanner price"]


def test_every_listed_maker_site_is_a_plain_domain():
    for brand, site in brands.MAKER_SITES.items():
        assert "/" not in site and " " not in site and "." in site, brand


def test_a_site_search_is_limited_to_that_website(monkeypatch):
    seen = {}

    class Client:
        def search(self, **kw):
            seen.update(kw)
            return {"results": []}

    monkeypatch.setattr(web_search, "_client", lambda: Client())
    real_search_web("site:cognex.com Cognex 5 MP camera", country="pakistan")
    assert seen["query"] == "Cognex 5 MP camera" and seen["include_domains"] == ["cognex.com"]
    assert "country" not in seen  # the maker's site, wherever it is
    seen.clear()
    real_search_web("Cognex 5 MP camera")
    assert "include_domains" not in seen


# ---- ranking: first within each group, never above a better match ----

def product(title, score, misses=(), close=()):
    return {"title": title, "match_score": score, "misses": list(misses), "requirements_close": list(close),
            "price_buyer": 1000}


def test_the_brand_comes_first_within_its_group():
    candidates = [product("Dahua NVR4216", 90), product("Hikvision DS-7616", 70), product("Uniview NVR302", 80),
                  product("Hikvision DS-7608 (misses a spec)", 95, misses=["Channels"]),
                  product("Dahua close", 99, close=["Channels"])]
    out = nodes.finalize({"criteria": {"preferred_brand": "Hikvision"}, "candidates": candidates})["ranked"]
    assert [p["title"] for p in out] == ["Hikvision DS-7616", "Dahua NVR4216", "Uniview NVR302", "Dahua close",
                                         "Hikvision DS-7608 (misses a spec)"]
    assert [p["brand_preferred"] for p in out] == [True, False, False, False, True]


def test_without_a_brand_the_score_decides():
    candidates = [product("Dahua", 90), product("Hikvision", 70)]
    out = nodes.finalize({"criteria": {}, "candidates": candidates})["ranked"]
    assert [p["title"] for p in out] == ["Dahua", "Hikvision"] and not any(p["brand_preferred"] for p in out)


# ---- a whole search ----

def test_a_search_with_a_preferred_brand():
    """The test NVRs are Hikvision, Dahua and Uniview in turn; Hikvision is the second and dearer one."""
    client = TestClient(app)
    sid = client.post("/api/searches", json={"device_type": "nvr",
                                             "criteria": {"preferred_brand": "Hikvision"}}).json()["id"]
    products = client.get(f"/api/searches/{sid}/results").json()["products"]
    assert len(products) > 1  # other brands still appear
    first = products[0]
    assert first["brand_preferred"] and first["brand"] == "Hikvision"
    assert {p["brand"] for p in products} > {"Hikvision"}
    rows = list(csv.reader(io.StringIO(client.get(f"/api/searches/{sid}/export.csv").text.lstrip("﻿"))))
    col = rows[0].index("Preferred brand")
    assert rows[1][col] == "Yes" and "" in [r[col] for r in rows[1:]]
