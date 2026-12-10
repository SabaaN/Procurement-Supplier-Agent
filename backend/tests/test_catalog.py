"""Product memory: saved products first, the supplier directory and price history (no model calls)."""
import csv
import io
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import config
from app.services import cache, catalog, web_search


@pytest.fixture
def on(monkeypatch):
    """Saved-products-first turned on (conftest turns it off so other tests' searches stand alone)."""
    monkeypatch.setattr(catalog, "ENABLED", True)
    monkeypatch.setattr(config, "DEFAULT_MODE", "quick")  # Quick checks saved products first; Detailed never does


def product(url, price=9000.0, currency="PKR", **kw):
    return {"title": f"Cam {url[-1]}", "source_url": url, "price": price, "currency": currency,
            "company_name": "Acme Automation", "email": "sales@acme.pk", "contact_no": "+92 300 1234567",
            "vendor": "Pakistan (Lahore)", "flags": [], **kw}


def age(days, key=None):
    """Make saved products (or one of them) look `days` old."""
    with sqlite3.connect(cache._db_path()) as conn:
        sql = "UPDATE catalog SET last_seen = datetime('now', ?) || '+00:00'"
        conn.execute(sql + (" WHERE key = ?" if key else ""), (f"-{days} days", *([key] if key else [])))


# ---- what makes two addresses the same product ----

@pytest.mark.parametrize("a, b", [
    ("https://www.shop.pk/item/5", "https://shop.pk/item/5/"),
    ("https://shop.pk/item/5?utm_source=google&id=7", "https://shop.pk/item/5?id=7&fbclid=abc"),
    ("https://Shop.PK/item/5?b=2&a=1", "https://shop.pk/item/5?a=1&b=2"),
])
def test_same_product_page(a, b):
    assert catalog.product_key(a) == catalog.product_key(b)


def test_different_products_stay_different():
    assert catalog.product_key("https://shop.pk/item?id=5") != catalog.product_key("https://shop.pk/item?id=6")


# ---- recording and recalling ----

def test_read_products_are_saved_and_recalled():
    catalog.record("camera", [product("https://shop.pk/c/1"), product("https://shop.pk/c/2")], "s1")
    saved = catalog.recall("camera")
    assert {p["source_url"] for p in saved} == {"https://shop.pk/c/1", "https://shop.pk/c/2"}
    assert all(p["from_catalog"] and p["checked_at"] for p in saved)
    assert catalog.recall("encoder") == []  # per device type


def test_old_products_are_not_recalled():
    catalog.record("camera", [product("https://shop.pk/c/1"), product("https://shop.pk/c/2")], "s1")
    age(8, "shop.pk/c/1")
    assert [p["source_url"] for p in catalog.recall("camera")] == ["https://shop.pk/c/2"]  # default: 7 days
    assert len(catalog.recall("camera", max_age_days=30)) == 2


def test_per_search_results_are_not_stored():
    catalog.record("camera", [product("https://shop.pk/c/1", match_score=88, price_buyer=9000,
                                      requirements_met=["Resolution"], total_cost=18000)], "s1")
    saved = catalog.recall("camera")[0]
    assert not {"match_score", "price_buyer", "requirements_met", "total_cost"} & set(saved)


def test_a_page_read_twice_in_one_search_counts_once():
    for _ in range(2):  # the next attempt re-reads cached pages
        catalog.record("camera", [product("https://shop.pk/c/1")], "s1")
    catalog.record("camera", [product("https://shop.pk/c/1")], "s2")
    with sqlite3.connect(cache._db_path()) as conn:
        assert conn.execute("SELECT times_seen FROM catalog").fetchone()[0] == 2
    assert len(catalog.price_history("https://shop.pk/c/1")) == 2


def test_recalled_products_are_not_saved_again():
    catalog.record("camera", [product("https://shop.pk/c/1")], "s1")
    age(3)
    assert catalog.record("camera", catalog.recall("camera"), "s2") == 0
    assert len(catalog.recall("camera", max_age_days=2)) == 0  # still 3 days old: not made to look fresh


def test_a_fresh_read_replaces_the_saved_copy():
    fresh = [product("https://shop.pk/c/1", price=8000)]
    saved = [product("https://www.shop.pk/c/1/", price=9000, from_catalog=True), product("https://shop.pk/c/2")]
    merged = catalog.merge(fresh, saved)
    assert [(p["source_url"], p["price"]) for p in merged] == [("https://shop.pk/c/1", 8000),
                                                               ("https://shop.pk/c/2", 9000.0)]


# ---- price history ----

def test_a_price_change_since_last_time():
    catalog.record("camera", [product("https://shop.pk/c/1", price=10000)], "s1")
    catalog.record("camera", [product("https://shop.pk/c/1", price=8800)], "s2")
    [p] = catalog.with_price_changes([product("https://shop.pk/c/1", price=8800)])
    assert p["price_change"]["pct"] == -12.0 and p["price_change"]["from"] == 10000
    assert [pt["price"] for pt in p["price_history"]] == [10000, 8800]


def test_no_change_no_badge():
    for s in ("s1", "s2"):
        catalog.record("camera", [product("https://shop.pk/c/1", price=9000)], s)
    [p] = catalog.with_price_changes([product("https://shop.pk/c/1", price=9000)])
    assert "price_change" not in p and len(p["price_history"]) == 2


def test_prices_in_different_currencies_are_not_compared():
    catalog.record("camera", [product("https://shop.pk/c/1", price=100, currency="USD")], "s1")
    catalog.record("camera", [product("https://shop.pk/c/1", price=28000, currency="PKR")], "s2")
    assert "price_change" not in catalog.with_price_changes([product("https://shop.pk/c/1", price=28000)])[0]


def test_a_first_sighting_has_no_history():
    catalog.record("camera", [product("https://shop.pk/c/1")], "s1")
    p = catalog.with_price_changes([product("https://shop.pk/c/1")])[0]
    assert "price_change" not in p and "price_history" not in p


# ---- supplier directory ----

def test_suppliers_are_grouped_by_website():
    catalog.record("camera", [product("https://shop.pk/c/1"), product("https://www.shop.pk/c/2")], "s1")
    catalog.record("encoder", [product("https://shop.pk/e/1", contact_no="042 111 222 333")], "s1")
    catalog.record("camera", [product("https://cn-sensors.com/x", company_name="Shenzhen Sensors Co",
                                      email="info@cn-sensors.com", contact_no="+86 755 1", vendor="China (Shenzhen)")], "s1")
    catalog.mark_shown("camera", [product("https://shop.pk/c/1")])
    found = catalog.suppliers()
    assert [s["domain"] for s in found] == ["shop.pk", "cn-sensors.com"]  # shown in results first
    shop = found[0]
    assert (shop["name"], shop["vendor"], shop["products"], shop["times_shown"]) == ("Acme Automation",
                                                                                    "Pakistan (Lahore)", 3, 1)
    assert shop["devices"] == ["camera", "encoder"] and shop["phones"] == ["+92 300 1234567", "042 111 222 333"]
    assert shop["website"] == "https://shop.pk" and shop["examples"][0]["url"] == "https://shop.pk/c/1"


def test_supplier_filters():
    catalog.record("camera", [product("https://shop.pk/c/1")], "s1")
    catalog.record("encoder", [product("https://cn-sensors.com/x", company_name="Shenzhen Sensors Co",
                                       vendor="China (Shenzhen)")], "s1")
    assert [s["domain"] for s in catalog.suppliers(device_type="encoder")] == ["cn-sensors.com"]
    assert [s["domain"] for s in catalog.suppliers(query="acme")] == ["shop.pk"]
    assert [s["domain"] for s in catalog.suppliers(query="cn-sensors")] == ["cn-sensors.com"]
    assert [s["domain"] for s in catalog.suppliers(country="china")] == ["cn-sensors.com"]


# ---- through the pipeline ----

def _search(client, criteria=None, device="camera"):
    sid = client.post("/api/searches", json={"device_type": device, "criteria": criteria or {}}).json()["id"]
    return sid, client.get(f"/api/searches/{sid}/results").json()["products"]


def _count_web_searches(monkeypatch):
    calls = []
    real = web_search.search_web
    monkeypatch.setattr(web_search, "search_web", lambda *a, **k: (calls.append(a[0]), real(*a, **k))[1])
    return calls


def test_a_repeat_search_is_answered_from_saved_products(on, monkeypatch):
    client = TestClient(app)
    calls = _count_web_searches(monkeypatch)
    _, first = _search(client)
    assert calls and not any(p["from_catalog"] for p in first)
    calls.clear()
    _, again = _search(client)
    assert calls == []  # no web search, no pages read, no tokens
    assert len(again) == len(first) and all(p["from_catalog"] and p["checked_at"] for p in again)


def test_search_the_web_again_skips_saved_products(on, monkeypatch):
    client = TestClient(app)
    calls = _count_web_searches(monkeypatch)
    _search(client)
    calls.clear()
    _, again = _search(client, {"fresh_search": True})
    assert calls and not any(p["from_catalog"] for p in again)


def test_too_few_saved_matches_still_searches_the_web(on, monkeypatch):
    client = TestClient(app)
    calls = _count_web_searches(monkeypatch)
    _search(client)
    age(30)  # everything saved is too old to use
    calls.clear()
    _search(client)
    assert calls


def test_saved_matches_are_merged_with_fresh_ones(on, monkeypatch):
    catalog.record("camera", [product("https://saved.pk/cam/1", price=100.0)], "earlier")
    client = TestClient(app)
    _, results = _search(client)
    saved = [p for p in results if p["source_url"] == "https://saved.pk/cam/1"]
    assert saved and saved[0]["from_catalog"] and any(not p["from_catalog"] for p in results)


def test_saved_products_go_through_the_same_filter(on):
    client = TestClient(app)
    _search(client)
    _, cheap = _search(client, {"budget_max": 12000, "currency": "PKR"})
    assert cheap and all(p["price_buyer"] <= 12000 for p in cheap if not p.get("near_miss"))


def test_results_show_price_changes_and_count_toward_suppliers(on, monkeypatch):
    catalog.record("camera", [product("https://example.com/query-1-0/0", price=10000.0)], "earlier")
    client = TestClient(app)
    sid, results = _search(client, {"fresh_search": True})
    changed = next(p for p in results if p["source_url"] == "https://example.com/query-1-0/0")
    assert changed["price_change"]["from"] == 10000.0 and changed["price_change"]["pct"] < 0  # stub price 8000

    rows = list(csv.reader(io.StringIO(client.get(f"/api/searches/{sid}/export.csv").text.lstrip("﻿"))))
    col = rows[0].index("Price change")
    assert any(r[col].startswith("20% lower than on ") and r[col].endswith("(was 10000 PKR)") for r in rows[1:])
    assert catalog.suppliers()[0]["times_shown"] >= 1


# ---- API ----

def test_supplier_and_price_history_endpoints():
    catalog.record("camera", [product("https://shop.pk/c/1", price=9500)], "s1")
    catalog.record("camera", [product("https://shop.pk/c/1", price=9000)], "s2")
    client = TestClient(app)
    found = client.get("/api/suppliers", params={"device_type": "camera"}).json()["suppliers"]
    assert found[0]["name"] == "Acme Automation"
    assert client.get("/api/suppliers", params={"q": "nobody"}).json()["suppliers"] == []

    rows = list(csv.reader(io.StringIO(client.get("/api/suppliers.csv").text.lstrip("﻿"))))
    assert rows[0][:3] == ["Company name", "Website", "Vendor"] and rows[1][0] == "Acme Automation"
    assert rows[1][rows[0].index("Sells")] == "Camera"

    points = client.get("/api/price-history", params={"url": "https://www.shop.pk/c/1"}).json()["points"]
    assert [p["price"] for p in points] == [9500, 9000]
