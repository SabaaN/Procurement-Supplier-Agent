"""Seller country: only sellers in one country (Pakistan or China). Pure Python, no model calls.

The buyer's choice comes before their currency: with China chosen and prices in PKR, the search still
aims at Chinese manufacturers and suppliers, and prices are still converted to PKR for comparison.

Whether a seller is in the country:
- Pakistan: services/pakistan.py, as before (a .pk website, a Pakistani number, a PKR price, an address
  in a Pakistani city).
- China (and any other country added here): the Vendor column's own detection (services/vendor.py): a
  Chinese address, a +86 number, a .cn website, or a China-only marketplace such as Made-in-China.com.
  Alibaba, AliExpress and DHgate hide most suppliers' addresses but are overwhelmingly Chinese, so their
  pages count as Chinese unless they clearly show another country.
"""
from urllib.parse import urlsplit

from . import pakistan, vendor

CHOICES = ("Pakistan", "China")

# marketplaces whose sellers are almost all in that country, even when a page doesn't say so
LEANING = {"China": ("alibaba.com", "aliexpress.com", "aliexpress.us", "dhgate.com")}

# Tavily's name for each country (its search leans towards results from there)
SEARCH_COUNTRY = {"Pakistan": "pakistan", "China": "china"}


def wanted(criteria: dict | None) -> str | None:
    """The country the buyer chose, or None for anywhere. The older pakistan_only flag still works."""
    criteria = criteria or {}
    country = criteria.get("seller_country")
    if country in CHOICES:
        return country
    return "Pakistan" if criteria.get("pakistan_only") else None


def not_in(country: str) -> str:
    """The reason a product is dropped: 'No sign the seller is in China'."""
    return f"No sign the seller is in {country}"


def is_not_in_reason(reason: str) -> bool:
    return reason.startswith("No sign the seller is in ")


def _leaning(url: str, country: str) -> bool:
    host = urlsplit(url or "").netloc.lower().split(":")[0]
    return any(host == m or host.endswith("." + m) for m in LEANING.get(country, ()))


def _country_of(place: str | None) -> str | None:
    """'China (Shenzhen)' -> 'China'."""
    return place.split(" (")[0] if place else None


def page_matches(page: dict, country: str) -> bool:
    """Before the model reads a page: could its seller be in the country? False skips the page."""
    if country == "Pakistan":
        return bool(pakistan.page_evidence(page))
    place, _ = vendor.page_location(page, pakistan.page_evidence(page))
    found = _country_of(place)
    if found:
        return found == country
    return _leaning(page.get("url", ""), country)


def product_matches(product: dict, country: str) -> bool:
    """After reading: does the product show its seller is in the country?"""
    if country == "Pakistan":
        return bool(product.get("pakistan_evidence"))
    found = _country_of(product.get("vendor"))
    if found:
        return found == country
    return _leaning(product.get("source_url") or "", country)
