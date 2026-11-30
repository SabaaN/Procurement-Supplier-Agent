"""Where the seller is selling from, read from the page in Python: no model call, no tokens.

Clues, strongest first. Each is worth points; the country with the most points wins, and the clues
that agree with it are kept as evidence ("phone +86", ".cn website"), so the buyer can see why.

    4  the seller's address in the page's structured data (schema.org, which shops embed for Google)
    4  a marketplace whose sellers are all in one country (Made-in-China.com, 1688, IndiaMART...)
    3  an address on the page ("Address: Bao'an, Shenzhen, China", "Office: Lahore, Pakistan")
    3  an international phone number (+86, 0092...)
    3  a country website (.pk, .cn, .co.uk...)
    2  "Ships from China"
    1  Pakistan signs that only hint (a price in PKR / Rs: some sites convert prices for the visitor)

Nothing is guessed: a page that shows none of these is "unknown" (None). "Place of origin" and
"Made in" describe where the product was made, and "we ship to" where it can go, so neither counts.

find(html) runs when a page is downloaded, on the raw HTML, because addresses live in footers and
contact blocks that the cleaned page text drops. locate() combines that with the website address and
the phone numbers already read for the contact columns.
"""
import json
import re
from collections import defaultdict
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

# ---- countries ----

# name -> other ways pages write it (matched as whole words, case-insensitive)
COUNTRIES = {
    "Pakistan": [], "China": ["P.R. China", "PR China", "P.R.C.", "PRC", "Mainland China"], "India": [],
    "United Arab Emirates": ["UAE", "U.A.E."], "Saudi Arabia": ["KSA"], "Qatar": [], "Kuwait": [], "Oman": [],
    "Bahrain": [], "Iran": [], "Iraq": [], "Jordan": [], "Israel": [], "Egypt": [], "Afghanistan": [],
    "Turkey": ["Türkiye", "Turkiye"], "Bangladesh": [], "Sri Lanka": [], "Nepal": [],
    "Hong Kong": ["HK SAR"], "Taiwan": [], "Japan": [], "South Korea": ["Korea", "Republic of Korea"],
    "Singapore": [], "Malaysia": [], "Indonesia": [], "Thailand": [], "Vietnam": ["Viet Nam"],
    "Philippines": [], "Australia": [], "New Zealand": [],
    "United States": ["USA", "U.S.A.", "United States of America"], "Canada": [], "Mexico": [], "Brazil": [],
    "Argentina": [], "United Kingdom": ["UK", "U.K.", "England", "Scotland", "Great Britain"],
    "Ireland": [], "Germany": ["Deutschland"], "France": [], "Italy": ["Italia"], "Spain": ["España"],
    "Portugal": [], "Netherlands": ["The Netherlands", "Holland"], "Belgium": [], "Switzerland": [],
    "Austria": [], "Denmark": [], "Sweden": [], "Norway": [], "Finland": [], "Poland": [],
    "Czech Republic": ["Czechia"], "Hungary": [], "Romania": [], "Greece": [], "Russia": [], "Ukraine": [],
    "South Africa": [], "Nigeria": [], "Kenya": [], "Morocco": [],
}

# cities that place an address (only inside an address: "Lahore" alone in a product name says nothing)
CITIES = {
    "Pakistan": ["Karachi", "Lahore", "Islamabad", "Rawalpindi", "Faisalabad", "Multan", "Peshawar", "Quetta",
                 "Sialkot", "Gujranwala"],
    "China": ["Shenzhen", "Guangzhou", "Shanghai", "Beijing", "Hangzhou", "Ningbo", "Dongguan", "Xiamen",
              "Suzhou", "Wenzhou", "Yueqing", "Foshan", "Tianjin", "Wuhan", "Chengdu", "Qingdao", "Nanjing"],
    "India": ["Mumbai", "New Delhi", "Bengaluru", "Bangalore", "Chennai", "Pune", "Ahmedabad", "Kolkata"],
    "United Arab Emirates": ["Dubai", "Sharjah", "Abu Dhabi", "Ajman"],
    "Turkey": ["Istanbul", "Ankara", "Izmir", "Bursa"],
    "Saudi Arabia": ["Riyadh", "Jeddah", "Dammam"],
}

# country websites. Generic ones used everywhere (.co, .io, .ai, .me, .tv, .cc) are left out on purpose.
TLDS = {
    "pk": "Pakistan", "cn": "China", "in": "India", "ae": "United Arab Emirates", "sa": "Saudi Arabia",
    "qa": "Qatar", "kw": "Kuwait", "om": "Oman", "bh": "Bahrain", "ir": "Iran", "iq": "Iraq", "jo": "Jordan",
    "il": "Israel", "eg": "Egypt", "af": "Afghanistan", "tr": "Turkey", "bd": "Bangladesh", "lk": "Sri Lanka",
    "np": "Nepal", "hk": "Hong Kong", "tw": "Taiwan", "jp": "Japan", "kr": "South Korea", "sg": "Singapore",
    "my": "Malaysia", "id": "Indonesia", "th": "Thailand", "vn": "Vietnam", "ph": "Philippines",
    "au": "Australia", "nz": "New Zealand", "us": "United States", "ca": "Canada", "mx": "Mexico",
    "br": "Brazil", "ar": "Argentina", "uk": "United Kingdom", "ie": "Ireland", "de": "Germany",
    "fr": "France", "it": "Italy", "es": "Spain", "pt": "Portugal", "nl": "Netherlands", "be": "Belgium",
    "ch": "Switzerland", "at": "Austria", "dk": "Denmark", "se": "Sweden", "no": "Norway", "fi": "Finland",
    "pl": "Poland", "cz": "Czech Republic", "hu": "Hungary", "ro": "Romania", "gr": "Greece", "ru": "Russia",
    "ua": "Ukraine", "za": "South Africa", "ng": "Nigeria", "ke": "Kenya", "ma": "Morocco",
}

# international dialling codes (longest match wins: +852 is Hong Kong, not +85...)
PHONE_CODES = {
    "1": "United States / Canada", "7": "Russia", "20": "Egypt", "27": "South Africa", "30": "Greece",
    "31": "Netherlands", "32": "Belgium", "33": "France", "34": "Spain", "36": "Hungary", "39": "Italy",
    "40": "Romania", "41": "Switzerland", "43": "Austria", "44": "United Kingdom", "45": "Denmark",
    "46": "Sweden", "47": "Norway", "48": "Poland", "49": "Germany", "52": "Mexico", "54": "Argentina",
    "55": "Brazil", "60": "Malaysia", "61": "Australia", "62": "Indonesia", "63": "Philippines",
    "64": "New Zealand", "65": "Singapore", "66": "Thailand", "81": "Japan", "82": "South Korea",
    "84": "Vietnam", "86": "China", "90": "Turkey", "91": "India", "92": "Pakistan", "93": "Afghanistan",
    "94": "Sri Lanka", "98": "Iran", "212": "Morocco", "234": "Nigeria", "254": "Kenya", "351": "Portugal",
    "353": "Ireland", "358": "Finland", "380": "Ukraine", "420": "Czech Republic", "852": "Hong Kong",
    "880": "Bangladesh", "886": "Taiwan", "962": "Jordan", "964": "Iraq", "965": "Kuwait",
    "966": "Saudi Arabia", "968": "Oman", "971": "United Arab Emirates", "972": "Israel", "973": "Bahrain",
    "974": "Qatar", "977": "Nepal",
}

# marketplaces whose sellers are all in one country. Global ones (Alibaba, Amazon, AliExpress, eBay) are
# not here: their sellers can be anywhere, so the page's own clues decide.
MARKETPLACES = {
    "made-in-china.com": "China", "1688.com": "China", "globalsources.com": "China",
    "indiamart.com": "India", "tradeindia.com": "India", "exportersindia.com": "India",
}

POINTS = {"seller details": 4, "marketplace": 4, "address": 3, "phone": 3, "website": 3, "ships from": 2,
          "hint": 1}

# ---- reading the page ----

_ALIASES = {alias.lower(): name for name, aliases in COUNTRIES.items() for alias in [name, *aliases]}
_COUNTRY = re.compile(r"(?<![\w.])(" + "|".join(re.escape(a) for a in sorted(_ALIASES, key=len, reverse=True))
                      + r")(?![\w])", re.I)
_CITY_OF = {city.lower(): country for country, cities in CITIES.items() for city in cities}
_CITY = re.compile(r"\b(" + "|".join(re.escape(c) for c in sorted(_CITY_OF, key=len, reverse=True)) + r")\b", re.I)
# words that start an address, the seller's location, or a marketplace's supplier location
_ADDRESS = re.compile(
    r"\b(?:address|add(?:r)?\s*:|head\s*(?:office|quarters?)|headquarter(?:s|ed)?|hq\b|office|factory|"
    r"warehouse|showroom|located\s+in|location|based\s+in|province\s*&\s*city|country\s*/\s*region|"
    r"business\s+location|registered\s+in|visit\s+us)", re.I)
# where the product comes from or can go: not where the seller is
_NOT_SELLER = re.compile(r"place\s+of\s+origin|\borigin\b|made\s+in|manufactured\s+in|ship(?:s|ping)?\s+to|"
                         r"deliver(?:y|ed|s)?\s+to|available\s+in|we\s+ship|worldwide", re.I)
_SHIPS_FROM = re.compile(r"\b(?:ships?|shipped|dispatched|sent)\s+from\s*[:\-]?\s*", re.I)
_UPPERCASE_OK = {"uk", "u.k.", "usa", "u.s.a.", "uae", "u.a.e.", "prc", "p.r.c.", "ksa", "hk sar"}

MAX_LINE = 200  # an address line longer than this is a paragraph, not an address


def _country_in(text: str) -> str | None:
    for m in _COUNTRY.finditer(text):
        alias = m.group(1)
        # short codes only in capitals ("UK", not "uk" inside a sentence)
        if alias.lower() in _UPPERCASE_OK and alias != alias.upper():
            continue
        return _ALIASES[alias.lower()]
    return None


def _structured(soup) -> list[tuple[str, str | None, str]]:
    """(country, city, source) from schema.org JSON-LD and microdata addresses."""
    out = []

    def walk(node, seller=False):
        if isinstance(node, list):
            for n in node:
                walk(n, seller)
        elif isinstance(node, dict):
            for key, value in node.items():
                is_seller = seller or key in ("seller", "offeredBy", "provider")
                if key == "address":
                    for addr in value if isinstance(value, list) else [value]:
                        if isinstance(addr, str):
                            country = _country_in(addr)
                            if country:
                                out.append((country, None, "seller details" if seller else "address"))
                        elif isinstance(addr, dict):
                            raw = addr.get("addressCountry")
                            raw = raw.get("name") if isinstance(raw, dict) else raw
                            country = _from_code_or_name(raw)
                            if country:
                                city = addr.get("addressLocality")
                                out.append((country, city if isinstance(city, str) else None,
                                            "seller details" if seller else "address"))
                else:
                    walk(value, is_seller)

    for tag in soup.find_all("script", type=re.compile("ld\\+json", re.I)):
        try:
            walk(json.loads(tag.string or tag.get_text() or "null"))
        except (ValueError, TypeError):
            continue
    for tag in soup.find_all(attrs={"itemprop": "addressCountry"}):
        country = _from_code_or_name(tag.get("content") or tag.get_text(" ", strip=True))
        if country:
            out.append((country, None, "address"))
    return out


def _from_code_or_name(value) -> str | None:
    """'PK' / 'CN' / 'Pakistan' / 'China' -> the country name."""
    if not isinstance(value, str) or not value.strip():
        return None
    v = value.strip()
    if re.fullmatch(r"[A-Za-z]{2}", v):
        return TLDS.get("uk" if v.lower() == "gb" else v.lower())
    return _ALIASES.get(v.lower()) or _country_in(v)


def find(html: str) -> list[dict]:
    """Location clues in the raw HTML: [{'country', 'city', 'source'}], strongest kinds first.
    Empty when the page states none."""
    soup = BeautifulSoup(html, "html.parser")
    clues = [{"country": c, "city": city, "source": s} for c, city, s in _structured(soup)]
    for tag in soup(["script", "style", "noscript", "svg", "template"]):
        tag.decompose()
    lines = [" ".join(t.split()) for t in soup.get_text("\n").split("\n")]
    lines = [t for t in lines if t]

    for i, line in enumerate(lines):
        ships = _SHIPS_FROM.search(line)
        if ships:
            country = _country_in(line[ships.end(): ships.end() + 40])
            if country:
                clues.append({"country": country, "city": None, "source": "ships from"})
            continue
        label = _ADDRESS.search(line)
        if not label:
            continue
        # the address is often on the next line: "Address" / "Plot 12, Korangi, Karachi, Pakistan"
        text = line[label.start():]
        if len(text) < 30 and i + 1 < len(lines):
            text = f"{text} {lines[i + 1]}"
        text = text[:MAX_LINE]
        if _NOT_SELLER.search(text):
            continue
        country = _country_in(text)
        city_m = _CITY.search(text)
        city = city_m.group(1).title() if city_m else None
        if city and country and _CITY_OF[city.lower()] != country:
            city = None  # "Office: Dubai ... Pakistan": trust the country, drop the city
        if country or city:
            clues.append({"country": country or _CITY_OF[city.lower()], "city": city, "source": "address"})
    return clues[:10]


# ---- combining the clues ----

def _host(url: str) -> str:
    return urlsplit(url or "").netloc.lower().split(":")[0].removeprefix("www.")


def _tld_country(host: str) -> str | None:
    return TLDS.get(host.rsplit(".", 1)[-1]) if "." in host else None


def _phone_country(phone: str) -> str | None:
    """Only numbers written internationally (+86 / 0086) say a country; local ones don't."""
    m = re.match(r"\s*(?:\+|00)\s*\(?(\d{1,3})", phone or "")
    if not m:
        return None
    digits = m.group(1) + re.sub(r"\D", "", phone[m.end():])[:2]
    for n in (3, 2, 1):
        if digits[:n] in PHONE_CODES:
            return PHONE_CODES[digits[:n]]
    return None


def locate(url: str, links: dict | None = None, pakistan_evidence: list[str] | None = None
           ) -> tuple[str | None, list[str]]:
    """('China (Shenzhen)', ['address on page', 'phone +86']) or (None, []) when the page doesn't say."""
    links = links or {}
    host = _host(url)
    points: dict[str, int] = defaultdict(int)
    evidence: dict[str, list[str]] = defaultdict(list)
    cities: dict[str, str] = {}

    def add(country, source, note, city=None):
        if not country:
            return
        if note not in evidence[country]:
            points[country] += POINTS[source]
            evidence[country].append(note)
        if city and country not in cities:
            cities[country] = city

    for clue in links.get("vendor") or []:
        note = {"seller details": "seller's address", "address": "address on page",
                "ships from": f"ships from {clue['country']}"}[clue["source"]]
        add(clue["country"], clue["source"], note, clue.get("city"))

    market = next((m for m in MARKETPLACES if host == m or host.endswith("." + m)), None)
    if market:
        add(MARKETPLACES[market], "marketplace", f"{market} supplier")

    tld = host.rsplit(".", 1)[-1] if "." in host else ""
    add(_tld_country(host), "website", f".{tld} website")

    for phone in links.get("phones") or []:
        country = _phone_country(phone)
        code = next((c for c, n in PHONE_CODES.items() if n == country), None)
        add(country, "phone", f"phone +{code}")

    # Pakistan's own checks (services/pakistan.py) also read local numbers (03xx) and city names in the text
    for reason in pakistan_evidence or []:
        if reason == "Pakistani phone number":
            add("Pakistan", "phone", "phone +92")
        elif reason.startswith("address in "):  # a Pakistani city anywhere on the page: a fair sign, not an address
            add("Pakistan", "ships from", f"{reason.removeprefix('address in ')} on page",
                reason.removeprefix("address in "))
        elif reason == "price in PKR":
            add("Pakistan", "hint", "price in PKR")

    if not points:
        return None, []
    best = max(points, key=lambda c: (points[c], -list(points).index(c)))  # ties: the stronger clue came first
    if points[best] < 2:  # only a hint (a PKR price): too weak to name a country
        return None, []
    name = f"{best} ({cities[best]})" if best in cities else best
    return name, evidence[best]


def page_location(page: dict, pakistan_evidence: list[str] | None = None) -> tuple[str | None, list[str]]:
    return locate(page.get("url", ""), page.get("links"), pakistan_evidence)
