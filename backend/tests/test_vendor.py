"""Vendor: where the seller is selling from, read from the page in Python (no model call)."""
import csv
import io

import pytest
from fastapi.testclient import TestClient

from app.devices import DEVICES
from app.main import app
from app.services import extractor, page_fetcher, vendor

from .conftest import PRODUCT_TEXT

real_fetch_page = page_fetcher.fetch_page  # captured before the autouse fakes replace it


def where(url, html="", phones=(), pk=()):
    return vendor.locate(url, {"vendor": vendor.find(html), "phones": list(phones)}, list(pk))


# ---- clues on the page ----

def test_an_address_in_the_footer():
    html = "<footer><p>Address</p><p>Plot 12, Korangi Industrial Area, Karachi, Pakistan</p></footer>"
    assert where("https://shop.com/p", html) == ("Pakistan (Karachi)", ["address on page"])


def test_a_city_in_an_address_places_it_without_the_country():
    assert where("https://acme.com", "<p>Factory: Bao'an District, Shenzhen</p>") == ("China (Shenzhen)",
                                                                                        ["address on page"])


def test_the_sellers_structured_address():
    html = ('<script type="application/ld+json">{"@type": "Product", "offers": {"seller": {"@type": "Organization",'
            '"address": {"addressCountry": "DE", "addressLocality": "Munich"}}}}</script>')
    assert where("https://store.com/p", html) == ("Germany (Munich)", ["seller's address"])


def test_a_shop_address_in_structured_data():
    html = ('<script type="application/ld+json">[{"@type": "Store", "address": {"@type": "PostalAddress", '
            '"addressCountry": {"name": "United Arab Emirates"}}}]</script>')
    assert where("https://store.com/p", html)[0] == "United Arab Emirates"


def test_ships_from():
    assert where("https://x.com/p", "<p>Ships from: China</p>") == ("China", ["ships from China"])


@pytest.mark.parametrize("html", [
    "<p>Made in Japan</p>", "<p>Place of origin: Germany</p>", "<p>Brand origin: Italy</p>",
    "<p>We ship to Pakistan, UAE and Qatar</p>", "<p>Delivery to United States in 5 days</p>",
    "<p>Office: we deliver all over the uk</p>",  # 'uk' in lower case is a word, not the country
    "<p>Lahore edition camera</p>",  # a city outside an address says nothing
])
def test_what_does_not_count(html):
    assert where("https://x.com/p", html) == (None, [])


# ---- website, phone, marketplace ----

@pytest.mark.parametrize("url, country", [
    ("https://shop.pk/p", "Pakistan"), ("https://company.com.pk/p", "Pakistan"), ("https://x.co.uk/p", "United Kingdom"),
    ("https://x.cn/p", "China"), ("https://x.de/p", "Germany"), ("https://x.ae/p", "United Arab Emirates"),
])
def test_country_websites(url, country):
    assert where(url)[0] == country


@pytest.mark.parametrize("url", ["https://x.com/p", "https://x.io/p", "https://x.co/p", "https://x.ai/p"])
def test_generic_websites_say_nothing(url):
    assert where(url) == (None, [])


@pytest.mark.parametrize("phone, country", [
    ("+86 755 1234 5678", "China"), ("0092 42 111 222 333", "Pakistan"), ("+971 4 123 4567", "United Arab Emirates"),
    ("+852 2345 6789", "Hong Kong"), ("+1 (555) 123-4567", "United States / Canada"), ("+44 20 7946 0000", "United Kingdom"),
])
def test_international_phone_numbers(phone, country):
    assert where("https://acme.com", phones=[phone])[0] == country


def test_local_phone_numbers_say_nothing_on_their_own():
    assert where("https://acme.com", phones=["(021) 3456 7890"]) == (None, [])


def test_single_country_marketplaces():
    url = "https://zjhengxin.en.made-in-china.com/product/abc/China-Encoder.html"
    html = "<div>Province &amp; City: Zhejiang, China</div><div>Place of Origin: China</div>"
    assert where(url, html) == ("China", ["address on page", "made-in-china.com supplier"])
    assert where("https://www.indiamart.com/proddetail/x.html")[0] == "India"


def test_global_marketplaces_use_the_pages_own_clues():
    assert where("https://www.alibaba.com/product-detail/x.html") == (None, [])
    assert where("https://www.alibaba.com/product-detail/x.html", phones=["+90 212 555 0000"])[0] == "Turkey"


# ---- combining ----

def test_clues_that_agree_are_all_shown():
    html = "<footer><p>Head office: Gulberg III, Lahore, Pakistan</p></footer>"
    assert where("https://shop.pk/p", html, ["+92 300 1234567"]) == (
        "Pakistan (Lahore)", ["address on page", ".pk website", "phone +92"])


def test_the_stronger_clues_win_a_disagreement():
    # a .com.pk reseller shipping goods from China: the site, phone and address say Pakistan
    html = "<p>Address: Hall Road, Lahore, Pakistan</p><p>Ships from China</p>"
    assert where("https://store.com.pk/p", html)[0] == "Pakistan (Lahore)"


def test_pakistans_own_checks_count():
    assert where("https://acme.com", pk=["Pakistani phone number"]) == ("Pakistan", ["phone +92"])
    assert where("https://acme.com", pk=["address in Karachi"]) == ("Pakistan (Karachi)", ["Karachi on page"])


def test_a_pkr_price_alone_is_too_weak():
    """Some sites convert prices for the visitor, so a PKR price doesn't place the seller."""
    assert where("https://acme.com", pk=["price in PKR"]) == (None, [])
    assert where("https://acme.com", phones=["+92 21 111 222 333"], pk=["price in PKR"]) == (
        "Pakistan", ["phone +92", "price in PKR"])


def test_broken_structured_data_is_ignored():
    html = '<script type="application/ld+json">{not json</script><p>Address: Dubai, UAE</p>'
    assert where("https://x.com", html) == ("United Arab Emirates (Dubai)", ["address on page"])


# ---- no tokens ----

@pytest.mark.parametrize("device", sorted(DEVICES))
def test_the_model_is_not_asked_for_it(device):
    d = DEVICES[device]
    fields = " ".join(d.extraction_model.model_fields)
    assert "vendor" not in fields and "country" not in fields
    assert "vendor" not in extractor.SYSTEM.lower()


# ---- through the pipeline ----

def test_results_and_csv_have_the_vendor(monkeypatch):
    def fetch(url, client=None):
        links = ({"vendor": [{"country": "China", "city": "Shenzhen", "source": "address"}], "phones": ["+86 755 1"]}
                 if url.endswith("/0") else {})
        return page_fetcher.FetchResult(url, True, text=PRODUCT_TEXT, links=links)

    monkeypatch.setattr(page_fetcher, "fetch_page", fetch)
    client = TestClient(app)
    sid = client.post("/api/searches", json={"device_type": "camera", "criteria": {}}).json()["id"]
    products = client.get(f"/api/searches/{sid}/results").json()["products"]
    found = [p for p in products if p.get("vendor")]
    assert found and found[0]["vendor"] == "China (Shenzhen)" and found[0]["vendor_evidence"] == ["address on page", "phone +86"]

    rows = list(csv.reader(io.StringIO(client.get(f"/api/searches/{sid}/export.csv").text.lstrip("﻿"))))
    col, why = rows[0].index("Vendor"), rows[0].index("Vendor evidence")
    assert "China (Shenzhen)" in [r[col] for r in rows[1:]] and "address on page; phone +86" in [r[why] for r in rows[1:]]
    assert "" in [r[col] for r in rows[1:]]  # unknown stays blank


def test_downloaded_pages_carry_the_clues(monkeypatch):
    html = ("<html><body><h1>Encoder</h1>" + "<p>An incremental rotary encoder with 1024 PPR.</p>" * 10 +
            "<footer>Address: Plot 5, SITE Area, Karachi, Pakistan</footer></body></html>")

    class Resp:
        status_code, headers, encoding, url = 200, {"content-type": "text/html"}, "utf-8", "https://shop.com/p"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def iter_bytes(self):
            yield html.encode()

    class Client:
        def stream(self, method, url):
            return Resp()

    monkeypatch.setattr(page_fetcher, "_robots_allowed", lambda url, client: True)
    page = real_fetch_page("https://shop.com/p", Client())
    assert page.ok and page.links["vendor"] == [{"country": "Pakistan", "city": "Karachi", "source": "address"}]
