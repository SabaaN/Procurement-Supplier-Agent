"""Match score from 0 to 100 in plain Python: reproducible and explainable, no LLM.

Three parts, weighted 50 / 30 / 20:
- preferences: the buyer's Flexible and Nice-to-have specs the page meets (a close one counts half), and the
  preferred brand, if one was chosen, as one more preference. Skipped when the buyer set none.
- price: compared with the cheapest result. Cheapest = full marks; each 1% dearer loses 1%, so twice the
  cheapest price or more scores nothing. A price within the buyer's maximum budget keeps at least half.
  No price on the page = half marks: unknown, not bad ("price on request" is common for industrial parts).
- page detail: each warning on the product removes a quarter. A missing price isn't counted again here.
A part that doesn't apply is left out and the others are scaled up to 100.

score_detail carries what the score was made of, for the explanation shown when hovering the score.
"""
from ..devices.camera import CAMERA_CHECKS
from ..services import brands

WEIGHTS = {"preferences": 50, "price": 30, "confidence": 20}
FLAG_PENALTY = 0.25  # each warning removes this share of the page-detail part
CLOSE_CREDIT = 0.5  # a flexible spec that is close counts half
NO_PRICE = 0.5  # price part for a product whose page shows no price
IN_BUDGET = 0.5  # price part never drops below this for a price within the buyer's maximum budget
# warnings that only say the price is missing: already scored in the price part, so not counted twice
PRICE_FLAGS = {"price_missing", "price_not_found_on_page"}


def _preference_items(criteria: dict, checks) -> list[str]:
    return [label for name, (_spec, _compare, label) in checks.items()
            if (req := criteria.get(name)) and (req.get("flexible") or not req.get("required"))]


def preference_share(criteria: dict, product: dict, checks=CAMERA_CHECKS) -> float | None:
    """Share of the buyer's flexible and nice-to-have specs that the page verifiably meets
    (a close flexible spec counts half), with the preferred brand as one more preference.
    None when the buyer set none."""
    met, of = _preference_points(criteria, product, checks)
    return None if not of else met / of


def _preference_points(criteria: dict, product: dict, checks) -> tuple[float, int]:
    labels = _preference_items(criteria, checks)
    brand = criteria.get("preferred_brand")
    met = set(product.get("requirements_met", []))
    close = set(product.get("requirements_close", []))
    points = sum(1 if label in met else CLOSE_CREDIT if label in close else 0 for label in labels)
    if brand:
        points += 1 if brands.matches(product, brand) else 0
    return points, len(labels) + (1 if brand else 0)


def price_share(price: float | None, cheapest: float | None, budget_max: float | None = None) -> float:
    """Cheapest = 1; 10% dearer = 0.9; twice the cheapest or more = 0. Within budget_max: at least IN_BUDGET.
    No price = NO_PRICE."""
    if price is None or cheapest is None:
        return NO_PRICE
    if price <= 0 or cheapest <= 0:
        return 1.0
    share = round(max(0.0, min(1.0, 2 - price / cheapest)), 4)
    if budget_max and price <= budget_max:
        share = max(share, IN_BUDGET)
    return share


def score_products(criteria: dict, products: list[dict], checks=CAMERA_CHECKS) -> list[dict]:
    """Adds match_score, score_breakdown (each part 0 to 1) and score_detail to each product.
    Prices under the buyer's minimum budget count as the minimum: cheaper than the floor earns nothing extra."""
    floor = criteria.get("budget_min") or 0
    budget_max = criteria.get("budget_max")

    def priced(p):
        return None if p.get("price_buyer") is None else max(p["price_buyer"], floor)

    prices = [priced(p) for p in products if priced(p) is not None]
    cheapest = min(prices) if prices else None
    brand = criteria.get("preferred_brand")

    scored = []
    for p in products:
        warnings = [f for f in p.get("flags", []) if f not in PRICE_FLAGS]
        met, of = _preference_points(criteria, p, checks)
        price = priced(p)
        parts = {
            "preferences": None if not of else met / of,
            "price": price_share(price, cheapest, budget_max),
            "confidence": max(0.0, 1 - FLAG_PENALTY * len(warnings)),
        }
        used = {k: v for k, v in parts.items() if v is not None}  # skip components that don't apply
        total_weight = sum(WEIGHTS[k] for k in used)
        score = 100 * sum(WEIGHTS[k] * v for k, v in used.items()) / total_weight
        detail = {
            # "preferences": scored against the buyer's preferences; "price_and_detail": none were set
            "basis": "preferences" if of else "price_and_detail",
            "preferences_met": met, "preferences_of": of,
            "brand": brand, "brand_matched": brands.matches(p, brand) if brand else None,
            "price_known": price is not None,
            "price_above_cheapest": None if price is None or not cheapest else round(price / cheapest - 1, 3),
            "within_budget": None if price is None or not budget_max else price <= budget_max,
            "warnings": warnings,
        }
        scored.append({
            **p,
            "match_score": round(score, 1),
            "score_breakdown": {k: None if v is None else round(v, 2) for k, v in parts.items()},
            "score_detail": detail,
        })
    return scored
