"""Preferred brand: the buyer can name a brand to favour. Pure Python, no model calls.

A preferred brand never filters anything out. One search query per attempt names it (so its products turn
up), the other queries stay brand-free (so other brands still do), and in the results its products come first
within each group (exact matches, close matches, closest matches), so a preferred-brand product that misses
a spec never jumps above one that matches.
"""
import re
from urllib.parse import urlsplit

# other ways pages write a brand
ALIASES = {
    "Mean Well": ("meanwell", "mean-well"),
    "Allen-Bradley": ("allen bradley", "rockwell automation"),
    "Phoenix Contact": ("phoenixcontact",),
    "Pepperl+Fuchs": ("pepperl fuchs", "pepperl-fuchs", "p+f"),
    "Teledyne FLIR": ("flir", "teledyne"),
    "Schneider Electric": ("schneider",),
    "Schneider": ("schneider electric",),
    "TDK-Lambda": ("tdk lambda", "tdk"),
    "Weidmüller": ("weidmuller", "weidmueller"),
    "Kübler": ("kubler", "kuebler"),
    "Daheng Imaging": ("daheng",),
    "Hikvision": ("hik vision", "hikvison"),
}


def _pattern(name: str) -> str:
    """'Phoenix Contact' -> matches 'phoenix contact', 'phoenix-contact', 'phoenixcontact' as whole words."""
    words = [re.escape(w) for w in re.split(r"[\s-]+", name.lower()) if w]
    return r"(?<![a-z0-9])" + r"[\s-]?".join(words) + r"(?![a-z0-9])"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def matches(product: dict, brand: str | None) -> bool:
    """Is this product the brand? Its brand field, its title, model, company, or the maker's own website
    (hikvision.com) say so."""
    if not brand:
        return False
    if (product.get("brand") or "").lower() == brand.lower():
        return True
    names = (brand, *ALIASES.get(brand, ()))
    text = " ".join(str(product.get(k) or "") for k in ("title", "part_number", "company_name", "supplier")).lower()
    if any(re.search(_pattern(n), text) for n in names):
        return True
    host = _slug(urlsplit(product.get("source_url") or "").netloc)  # 'www.tp-link.com' -> 'wwwtplinkcom'
    # the maker's own site: hikvision.com, tp-link.com (only names long enough not to match by chance)
    return any(len(_slug(n)) >= 4 and _slug(n) in host for n in names)


def names_brand(query: str, brand: str) -> bool:
    return any(re.search(_pattern(n), query.lower()) for n in (brand, *ALIASES.get(brand, ())))


def without_brand(query: str, brand: str) -> str:
    out = query
    for n in (brand, *ALIASES.get(brand, ())):
        out = re.sub(_pattern(n), " ", out, flags=re.I)
    return " ".join(out.split())


def with_brand(query: str, brand: str) -> str:
    return query if names_brand(query, brand) else f"{brand} {query}"


def brand_mix(queries: list[str], brand: str | None) -> list[str]:
    """Exactly one query names the preferred brand; the rest don't, so other brands still turn up.
    Rewrites queries, never adds any (unless there's only one: then a brand-free one is kept too)."""
    if not brand or not queries:
        return queries
    named = [i for i, q in enumerate(queries) if names_brand(q, brand)]
    out = list(queries)
    if not named:
        if len(out) == 1:
            out.append(with_brand(out[0], brand))
        else:
            out[-1] = with_brand(without_brand(out[0], brand), brand)
    else:
        for i in named[1:]:
            out[i] = without_brand(out[i], brand)
    return list(dict.fromkeys(q for q in out if q))
