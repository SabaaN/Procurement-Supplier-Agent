"""Building blocks shared by every device type (camera, sensor, PLC)."""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Generic, Literal, TypeVar

from pydantic import BaseModel, Field, model_validator

T = TypeVar("T")


class Req(BaseModel, Generic[T]):
    """One requirement: the wanted value, and how firm it is.

    required=True  -> must-have: the product is dropped if its page shows it fails
    flexible=True  -> close is fine: numbers up to FLEXIBLE_TOLERANCE short are kept as close
                      matches (ranked lower), other values that differ are kept as compromises,
                      and the spec is left out of the web searches so nearby values are found
    neither        -> nice-to-have: only affects ranking
    """

    value: T
    required: bool = False
    flexible: bool = False

    @model_validator(mode="after")
    def _one_level(self):
        if self.flexible:
            self.required = False  # flexible wins: it is the softer of the two
        return self


class SharedCriteria(BaseModel):
    """Fields every search has, whatever the device."""

    budget_min: float | None = Field(default=None, ge=0)
    budget_max: float | None = Field(default=None, ge=0)
    currency: str = "PKR"
    quantity: int = Field(default=1, ge=1)
    flexible_budget: bool = False  # keep products a little over budget_max (BUDGET_TOLERANCE), flagged
    # only sellers in this country: searches aim there (before the currency) and others are dropped
    seller_country: Literal["Pakistan", "China"] | None = None
    # a brand to favour: its products come first and one search names it; other brands still appear
    preferred_brand: str | None = Field(None, max_length=60)
    pakistan_only: bool = False  # older form of seller_country="Pakistan", still accepted
    fresh_search: bool = False  # skip the products already found and search the web again
    # Quick: one attempt, saved products first. Detailed: fresh web search, more pages, retries (config.py)
    search_mode: Literal["quick", "detailed"] | None = None  # None: DEFAULT_SEARCH_MODE
    notes: str = ""  # free text; the only input an LLM has to interpret

    @model_validator(mode="after")
    def _detailed_is_fresh(self):
        if self.search_mode == "detailed":
            self.fresh_search = True  # Detailed always reads the web again for current prices
        return self

    @model_validator(mode="after")
    def _seller_country(self):
        if self.pakistan_only and self.seller_country is None:
            self.seller_country = "Pakistan"
        self.pakistan_only = self.seller_country == "Pakistan"
        return self

    @model_validator(mode="after")
    def _check_budget_order(self):
        if (
            self.budget_min is not None
            and self.budget_max is not None
            and self.budget_min > self.budget_max
        ):
            raise ValueError("budget_min must not exceed budget_max")
        return self


class ProductBase(BaseModel):
    """Fields every extracted product has. Missing data stays None, never guessed."""

    title: str
    source_url: str
    supplier: str | None = None
    part_number: str | None = None
    fetched_at: datetime | None = None
    price: float | None = None
    currency: str | None = None
    moq: int | None = None
    shipping_cost: float | None = None
    rating: float | None = None
    review_count: int | None = None
    # read from the page's HTML in Python (services/contacts.py), never by the model
    company_name: str | None = None
    email: str | None = None
    contact_no: str | None = None
    product_link: str | None = None
    datasheet_url: str | None = None  # a PDF the supplier links from the product page
    pakistan_evidence: list[str] = []  # why the seller looks Pakistani (services/pakistan.py); empty: no sign
    shipping_time: str | None = None  # as written on the page, e.g. "Delivery: 3-5 working days" (no model call)
    # where the seller is selling from (services/vendor.py, no model call), e.g. "China (Shenzhen)"; None: unknown
    vendor: str | None = None
    vendor_evidence: list[str] = []  # the clues it rests on, e.g. ["address on page", "phone +86"]
    # product memory (services/catalog.py)
    from_catalog: bool = False  # found by an earlier search, not read again this time
    brand_preferred: bool = False  # the buyer's preferred brand (services/brands.py)
    checked_at: datetime | None = None  # when its page was last read
    price_change: dict | None = None  # {"from", "currency", "since", "pct"}: the price before this one
    price_history: list[dict] = []  # the last few prices: [{"price", "currency", "seen_at"}]
    # filled in by the filter / score steps
    requirements_met: list[str] = []
    requirements_missed: list[str] = []
    flags: list[str] = []
    match_score: float | None = Field(default=None, ge=0, le=100)
    price_buyer: float | None = None  # unit price in the buyer's currency
    fx_rate: float | None = None  # exchange rate used, when the price was converted
    total_cost: float | None = None  # price_buyer x quantity (excludes shipping and duties)
    score_breakdown: dict[str, float | None] = {}  # preferences / price / confidence, each 0 to 1
    score_detail: dict = {}  # what the score was made of, for the explanation on hover (scoring.py)
    badges: list[str] = []  # short notes shown next to the title, e.g. NAS 'Diskless'


class FieldDef(BaseModel):
    """One form input. The frontend renders the dynamic form from a list of these."""

    name: str
    label: str
    kind: Literal["number", "select", "multiselect", "toggle"]
    unit: str | None = None
    options: list[str] = []
    help: str | None = None
    has_required_toggle: bool = True  # shows the Required / Preferred switch
    # Word put after a chosen option in template search queries ("global" + "shutter"). None: the
    # label; "": nothing, for options that read on their own ("through-beam", "M18"). On a number
    # field, the noun after it ("16" + "PoE"); None there means just the number and unit.
    search_word: str | None = None
    # What the form starts with (e.g. NAS drives_included: Diskless, Must have). None: empty.
    default: str | None = None
    default_level: Literal["must", "flexible", "nice"] | None = None


SHARED_FIELDS = [
    FieldDef(name="budget_min", label="Budget min", kind="number", has_required_toggle=False),
    FieldDef(name="budget_max", label="Budget max", kind="number", has_required_toggle=False),
    FieldDef(name="quantity", label="Quantity", kind="number", has_required_toggle=False),
]


@dataclass(frozen=True)
class DeviceDefinition:
    """Everything the agent needs to know about one device type."""

    key: str
    label: str
    criteria_model: type[SharedCriteria]
    spec_model: type[ProductBase]
    fields: list[FieldDef] = field(default_factory=list)
    # What the LLM fills in from a page (loose strings), and how Python turns that into spec_model fields.
    extraction_model: type[BaseModel] | None = None
    extraction_hint: str = ""
    # What to search for, and what the searches must avoid (e.g. CCTV when the buyer wants machine vision).
    search_term: str = ""
    search_hint: str = ""
    # Words that show a page is about this device. A page with none of them and no price is skipped
    # without a model call (see services/triage.py). Lower case; leave empty to never skip this way.
    page_words: tuple[str, ...] = ()
    # Brands offered in the "Preferred brand" dropdown (services/brands.py). Empty: no dropdown.
    brands: tuple[str, ...] = ()
    normalize: Callable[[dict], tuple[dict, list[str]]] | None = None
    # Requirement checks: criteria field -> (spec field or tuple of fields, comparison, label), see compare.py.
    checks: dict = field(default_factory=dict)
    units: dict = field(default_factory=dict)  # criteria field -> unit shown in close-match notes
    # Used only by tests, to fake products without calling Groq.
    stub_spec: Callable[[int, str], ProductBase] | None = None
