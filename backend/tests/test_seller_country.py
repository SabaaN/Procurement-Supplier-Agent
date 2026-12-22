"""Seller country: only sellers in Pakistan or China, chosen before the currency."""
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.devices import get_device
from app.devices.camera import CameraCriteria
from app.main import app
from app.services import page_fetcher, query_planner, seller_country, web_search
from app.services.triage import triage

from .conftest import PRODUCT_TEXT

ENCODER = get_device("encoder")


def page(url, vendor=None, phones=(), text="Rotary encoder 1024 PPR price 20 USD"):
    return {"url": url, "title": "Encoder", "text": text,
            "links": {"vendor": vendor or [], "phones": list(phones)}}


CN_ADDRESS = [{"country": "China", "city": "Shenzhen", "source": "address"}]


# ---- the choice ----

def test_the_choice_and_the_older_flag():
    assert seller_country.wanted({"seller_country": "China"}) == "China"
    assert seller_country.wanted({"pakistan_only": True}) == "Pakistan"
    assert seller_country.wanted({"seller_country": "Mars"}) is None
    assert seller_country.wanted({}) is None


def test_criteria_accept_both_forms():
    assert CameraCriteria(pakistan_only=True).seller_country == "Pakistan"
    c = CameraCriteria(seller_country="China", currency="PKR")
    assert (c.seller_country, c.pakistan_only, c.currency) == ("China", False, "PKR")
    assert CameraCriteria(seller_country="Pakistan").pakistan_only is True
    with pytest.raises(ValidationError):
        CameraCriteria(seller_country="Germany")


# ---- pages and products ----

@pytest.mark.parametrize("pg, want", [
    (page("https://encoders.com/p", CN_ADDRESS), True),  # Chinese address in the footer
    (page("https://encoders.com/p", phones=["+86 755 1234 5678"]), True),
    (page("https://encoders.cn/p"), True),  # .cn website
    (page("https://x.en.made-in-china.com/p"), True),  # China-only marketplace
    (page("https://www.alibaba.com/product-detail/x.html"), True),  # mostly Chinese, says nothing else
    (page("https://www.alibaba.com/product-detail/x.html", phones=["+90 212 555 0000"]), False),  # Turkish seller
    (page("https://encoders.pk/p"), False),
    (page("https://encoders.com/p"), False),  # no sign of China at all
])
def test_china_pages(pg, want):
    assert seller_country.page_matches(pg, "China") is want
    assert (triage(ENCODER, pg, "China") == "not_country") is (not want)


def test_pakistan_pages_use_the_pakistan_checks():
    assert seller_country.page_matches(page("https://shop.pk/p"), "Pakistan")
    assert seller_country.page_matches(page("https://shop.com/p", text="Encoder Rs 4,500 Karachi"), "Pakistan")
    assert not seller_country.page_matches(page("https://shop.com/p", CN_ADDRESS), "Pakistan")


def test_products():
    assert seller_country.product_matches({"vendor": "China (Shenzhen)", "source_url": "https://a.com"}, "China")
    assert not seller_country.product_matches({"vendor": "Pakistan (Lahore)", "source_url": "https://a.com"}, "China")
    assert seller_country.product_matches({"vendor": None, "source_url": "https://www.aliexpress.com/item/1"}, "China")
    assert not seller_country.product_matches({"vendor": None, "source_url": "https://a.com"}, "China")
    assert seller_country.product_matches({"pakistan_evidence": [".pk website"]}, "Pakistan")


# ---- the country comes before the currency ----

def test_china_queries_with_a_pkr_budget():
    crit = {"currency": "PKR", "seller_country": "China", "min_resolution": {"value": 1024, "required": True}}
    items = query_planner.spec_items(ENCODER, crit)
    qs = query_planner.fallback_queries(ENCODER, items, 1, crit)
    assert all("Pakistan" not in q for q in qs) and any("China" in q for q in qs) and any("Alibaba" in q for q in qs)
    prompt = query_planner._prompt(ENCODER, items, crit, 1, [])
    assert "Only sellers in China" in prompt and "only so prices can be compared" in prompt
    assert "The buyer is in Pakistan" not in prompt


def test_camera_queries_name_china():
    camera = get_device("camera")
    crit = {"currency": "PKR", "seller_country": "China"}
    qs = query_planner.fallback_queries(camera, query_planner.spec_items(camera, crit), 1, crit)
    assert qs and all(q.endswith("China supplier") for q in qs)


def test_any_country_never_aims_at_a_country_whatever_the_currency():
    for device in ("camera", "encoder", "photoelectric", "plc", "qr_scanner", "nvr", "power_supply", "network_switch"):
        dev = get_device(device)
        for currency in ("PKR", "AED", "INR", "GBP", "EUR", "USD", "CNY"):
            crit = {"currency": currency}
            for attempt in (1, 2, 3):
                qs = query_planner.fallback_queries(dev, query_planner.spec_items(dev, crit), attempt, crit)
                qs += query_planner._extra_queries(dev, [], attempt, crit)
                assert not any(w in q for q in qs for w in ("Pakistan", "Karachi", "Lahore", "UAE", "India", " UK",
                                                             "Europe", "China")), (device, currency, qs)
            prompt = query_planner._prompt(dev, [], crit, 1, [])
            assert "any country" in prompt and "The buyer is in" not in prompt


def test_pakistan_queries_are_unchanged():
    crit = {"currency": "USD", "seller_country": "Pakistan"}
    qs = query_planner.fallback_queries(ENCODER, query_planner.spec_items(ENCODER, crit), 1, crit)
    assert all("Pakistan" in q or "Karachi" in q for q in qs)


# ---- a whole search ----

def test_a_china_only_search(monkeypatch):
    countries = []
    real_search = web_search.search_web
    monkeypatch.setattr(web_search, "search_web",
                        lambda q, max_results=None, country=None, depth="basic": (countries.append(country), real_search(q))[1])

    def fetch(url, client=None, max_seconds=None):
        chinese = url.endswith("/0") or url.endswith("/2")
        links = {"vendor": CN_ADDRESS} if chinese else {"phones": ["+92 300 1234567"]}
        return page_fetcher.FetchResult(url, True, text=PRODUCT_TEXT, links=links)

    monkeypatch.setattr(page_fetcher, "fetch_page", fetch)
    client = TestClient(app)
    sid = client.post("/api/searches", json={"device_type": "camera",
                                             "criteria": {"currency": "PKR", "seller_country": "China"}}).json()["id"]
    products = client.get(f"/api/searches/{sid}/results").json()["products"]
    assert countries and set(countries) == {"china"}  # Tavily is told to look in China
    assert products and all(p["vendor"].startswith("China") for p in products)
    assert all(p["currency"] in ("PKR", "USD") for p in products)  # prices still converted for comparison


def test_no_seller_in_the_country_means_no_foreign_closest_matches(monkeypatch):
    monkeypatch.setattr(page_fetcher, "fetch_page", lambda url, client=None, max_seconds=None: page_fetcher.FetchResult(
        url, True, text=PRODUCT_TEXT, links={"phones": ["+92 300 1234567"]}))
    client = TestClient(app)
    sid = client.post("/api/searches", json={"device_type": "camera",
                                             "criteria": {"seller_country": "China"}}).json()["id"]
    assert client.get(f"/api/searches/{sid}/results").json()["products"] == []
