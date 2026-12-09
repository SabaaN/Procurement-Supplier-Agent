"""Network switch (Ethernet switch) criteria, spec and form."""
import re
from typing import Literal, get_args

from pydantic import BaseModel, PositiveFloat, PositiveInt

from .base import SHARED_FIELDS, DeviceDefinition, FieldDef, ProductBase, Req, SharedCriteria
from .compare import at_least, equals
from .nvr import poe_ports
from .parse import pick_all, pick_re

# ordered slowest to fastest, and simplest to most capable: a wanted level also accepts anything above it
Speed = Literal["Fast Ethernet (100 Mbps)", "Gigabit (1 Gbps)", "2.5 Gigabit", "10 Gigabit"]
Management = Literal["Unmanaged", "Smart / web-managed", "Managed (L2)", "Managed (L3)"]
Mounting = Literal["DIN rail", "Rack (19 inch)", "Desktop / wall"]
Brand = Literal[
    "Cisco", "TP-Link", "Hikvision", "Dahua", "Ubiquiti", "D-Link", "Netgear", "Huawei", "H3C", "Ruijie",
    "MikroTik", "Moxa", "Phoenix Contact", "Siemens", "Hirschmann", "Advantech", "Planet", "Weidmüller",
    "Westermo", "Aruba", "Juniper", "Tenda", "Mercusys", "Uniview", "Allied Telesis", "Zyxel", "Antaira",
]

SPEEDS = list(get_args(Speed))
LEVELS = list(get_args(Management))


def at_least_level(order: list[str]):
    """'This level or better': Gigabit also accepts 10 Gigabit; Managed (L2) also accepts L3."""
    def compare(wanted, actual):
        return None if actual is None else order.index(actual) >= order.index(wanted)
    return compare


class SwitchCriteria(SharedCriteria):
    """What the buyer asks for. Every spec is optional and carries its own level."""

    min_ports: Req[PositiveInt] | None = None  # RJ45 Ethernet ports
    port_speed: Req[Speed] | None = None  # this speed or faster
    min_poe_ports: Req[PositiveInt] | None = None
    min_poe_budget: Req[PositiveFloat] | None = None  # W shared by all PoE ports
    min_sfp_ports: Req[PositiveInt] | None = None  # fibre uplinks
    management: Req[Management] | None = None  # this level or more
    mounting: Req[Mounting] | None = None
    industrial: Req[bool] | None = None
    dual_power: Req[bool] | None = None
    ring: Req[bool] | None = None


class SwitchSpec(ProductBase):
    """What was extracted from a product page. Every spec is nullable: not on page -> None."""

    ports: int | None = None
    port_speed: Speed | None = None
    poe_ports: int | None = None  # 0: no PoE
    poe_budget_w: float | None = None
    sfp_ports: int | None = None  # 0: none
    management: Management | None = None
    mounting: Mounting | None = None
    industrial: bool | None = None
    dual_power: bool | None = None
    ring: bool | None = None
    brand: Brand | None = None  # read off the page and shown in results; not a search requirement
    extra_specs: dict[str, str] = {}


def _stub_spec(i: int, url: str) -> SwitchSpec:
    """Fake product for pipeline tests (no Groq)."""
    return SwitchSpec(
        title=f"Stub switch {i + 1}",
        supplier="stub-supplier",
        source_url=url,
        price=7000 + 9000 * i,
        currency="PKR",
        ports=[8, 16, 24][i % 3],
        port_speed=["Gigabit (1 Gbps)", "Fast Ethernet (100 Mbps)", "Gigabit (1 Gbps)"][i % 3],
        poe_ports=[8, 16, 0][i % 3],
        poe_budget_w=[120.0, 250.0, None][i % 3],
        sfp_ports=[2, 2, 4][i % 3],
        management=["Unmanaged", "Smart / web-managed", "Managed (L2)"][i % 3],
        mounting=["Desktop / wall", "Rack (19 inch)", "DIN rail"][i % 3],
        industrial=[False, False, True][i % 3],
        dual_power=[False, False, True][i % 3],
        ring=[False, False, True][i % 3],
        brand=["TP-Link", "Hikvision", "Moxa"][i % 3],
    )


class SwitchExtraction(BaseModel):
    """What the LLM fills in from one page. Deliberately loose: Python normalises it."""

    is_product_page: bool
    is_listing_page: bool = False
    is_right_device_type: bool | None = None  # see SWITCH_HINT
    title: str | None = None
    supplier: str | None = None
    part_number: str | None = None
    price: float | None = None
    currency: str | None = None
    moq: int | None = None
    brand: str | None = None
    ethernet_ports: str | None = None  # as written: "24 x 10/100/1000Base-T", "16 PoE + 2 uplink"
    port_speed: str | None = None  # as written: "10/100/1000 Mbps", "Gigabit"
    poe_ports: str | None = None  # as written: "16 PoE ports", "none"
    poe_budget: str | None = None  # as written: "250 W"
    sfp_ports: str | None = None  # as written: "4 x 1G SFP", "2 combo SFP"
    management: str | None = None  # as written: "unmanaged", "web smart", "Layer 2 managed"
    mounting: str | None = None  # as written: "DIN rail", "19-inch rack", "desktop"
    operating_temperature: str | None = None  # as written: "-40 to 75 °C"
    dual_power: bool | None = None
    ring: bool | None = None


SWITCH_HINT = (
    "Network switch (Ethernet switch). is_right_device_type: true for Ethernet switches of any size: unmanaged, "
    "smart and managed switches, PoE switches (e.g. for IP cameras), industrial DIN-rail switches, rack and "
    "desktop switches, from makers like Cisco, TP-Link, Hikvision, Dahua, Ubiquiti, D-Link, Moxa, Phoenix "
    "Contact, Siemens Scalance, Huawei. false for routers, Wi-Fi access points, media converters, PoE "
    "injectors, KVM switches, electrical or light switches, network cards, cables and patch panels. "
    "Copy each spec exactly as written, with its unit: ethernet_ports (the RJ45 ports, e.g. '24 x "
    "10/100/1000Base-T' or '16 PoE + 2 uplink'), port_speed (e.g. '10/100/1000 Mbps', 'Gigabit', '2.5G'), "
    "poe_ports (e.g. '16 PoE ports'; write 'none' if it has no PoE), poe_budget (total PoE power, e.g. '250 W'), "
    "sfp_ports (fibre ports, e.g. '4 x 1G SFP'; 'none' if there are none), management (e.g. 'unmanaged', 'web "
    "smart', 'Layer 2 managed', 'Layer 3'), mounting (e.g. 'DIN rail', '19-inch rack', 'desktop'), "
    "operating_temperature. dual_power: true if it has two (redundant) power inputs. ring: true if it supports "
    "ring redundancy (e.g. ERPS, MRP, X-Ring, Turbo Ring). brand: the maker. Report the price of a single unit."
)

# --- normalisation: loose LLM text -> the exact values our criteria use ---
_MANAGEMENT = [
    (r"un-?managed|plug[\s-]?(and|&|n)[\s-]?play|non[\s-]?managed", "Unmanaged"),
    (r"layer\s*3|\bl3\b|layer\s*3\+", "Managed (L3)"),
    (r"smart|web[\s-]?managed|easy[\s-]?smart|lite[\s-]?managed|semi[\s-]?managed|cloud[\s-]?managed", "Smart / web-managed"),
    (r"managed|layer\s*2|\bl2\+?\b|snmp|vlan", "Managed (L2)"),
]
_MOUNTING = [
    (r"din|35\s*mm\s*rail|rail[\s-]?mount", "DIN rail"),
    (r"rack|19\s*(\"|inch|in\b|”)|\b1u\b", "Rack (19 inch)"),
    (r"desktop|desk|wall|table", "Desktop / wall"),
]
_BRAND = [(rf"\b{re.escape(b.lower())}\b", b) for b in get_args(Brand)] + [
    (r"\bhik\b|hikvison", "Hikvision"),
    (r"scalance", "Siemens"),
    (r"\bunifi\b", "Ubiquiti"),
    (r"\bhpe\b|aruba", "Aruba"),
    (r"weidmuller|weidmueller", "Weidmüller"),
    (r"\bunv\b", "Uniview"),
]


def _int(text, pattern) -> int | None:
    m = re.search(pattern, str(text or "").lower())
    return int(m.group(1)) if m else None


def ports(value) -> int | None:
    """The RJ45 ports: '24 x 10/100/1000Base-T' -> 24, '24-Port Gigabit' -> 24, '16 PoE + 2 uplink' -> 18.
    SFP (fibre) ports are counted separately."""
    s = str(value or "").lower()
    plus = re.findall(r"(\d{1,2})\s*(?:x\s*)?(?:-?\s*ports?\s*)?(?:ge\s*|fe\s*|gigabit\s*|giga\s*)?(?:poe\+?|rj-?45|uplink|"
                      r"10/100(?:/1000)?|base-?t|ethernet|copper|lan)", s)
    if "+" in s and len(plus) >= 2:
        n = sum(int(x) for x in plus)
    else:
        n = _int(s, r"(\d{1,2})\s*[-\s]?\s*(?:x\s*)?(?:ports?|rj-?45|10/100|base-?t|ge\b|fe\b|gigabit|lan)") \
            or _int(s, r"^\s*(\d{1,2})\s*$")
    return n if n and n <= 96 else None


def speed(value) -> Speed | None:
    """'10/100/1000 Mbps', 'Gigabit' -> Gigabit; '10/100' -> Fast Ethernet; '2.5G' -> 2.5 Gigabit; '10GbE' ->
    10 Gigabit. The fastest written for the RJ45 ports."""
    s = str(value or "").lower()
    s = re.sub(r"[\d.]+\s*g\w*\s*(sfp\+?|sfp28|fib(er|re)|optical|uplink)[^,;]*", " ", s)  # fibre uplinks: not the RJ45 speed
    if re.search(r"\b10\s*g(bps|be|b|ig|igabit)?\b|10gbase-?t|10000\s*mbps", s):
        return "10 Gigabit"
    if re.search(r"2\.5\s*g|2500\s*mbps|multi-?gig", s):
        return "2.5 Gigabit"
    if re.search(r"1000|gigabit|\bgbe\b|\bge\b|1\s*g(bps)?\b|giga\b", s):
        return "Gigabit (1 Gbps)"
    if re.search(r"10/100|fast ethernet|\bfe\b|100\s*mbps", s):
        return "Fast Ethernet (100 Mbps)"
    return None


def poe_watts(value) -> float | None:
    """'250 W' -> 250, 'PoE budget: 370W total' -> 370."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*w(?:atts?)?\b", str(value or "").lower())
    w = float(m.group(1)) if m else None
    return w if w and w <= 5000 else None


def sfp(value) -> int | None:
    """'4 x 1G SFP' -> 4, '2 combo SFP' -> 2, 'none' -> 0."""
    s = str(value or "").lower()
    if re.fullmatch(r"\s*(0|none|no|n/?a|without sfp|no sfp)\s*", s):
        return 0
    n = _int(s, r"(\d{1,2})\s*(?:x\s*)?(?:[\w./+-]*\s*){0,2}?(?:sfp|fiber|fibre|optical)") or _int(s, r"^\s*(\d{1,2})\s*$")
    return n if n is not None and n <= 48 else None


def normalize_switch(raw: dict) -> tuple[dict, list[str]]:
    """Loose extraction -> SwitchSpec fields, plus flags. Unknown values become None, never guessed."""
    title = raw.get("title") or ""
    poe = poe_ports(raw.get("poe_ports"))
    if poe is None and re.search(r"\bpoe\+?\b", title.lower()):  # "16-Port Fast Ethernet PoE Switch": 16 PoE ports
        poe = _int(title, r"(\d{1,2})\s*-?\s*(?:ports?\b)[^,;]{0,40}?\bpoe")
    n_ports = ports(raw.get("ethernet_ports")) or ports(title)
    if n_ports is None and poe:
        n_ports = poe  # a 16-port PoE switch has at least 16 ports
    temp = str(raw.get("operating_temperature") or "").lower()
    brand = pick_all(raw.get("brand") or "", _BRAND) or pick_all(title, _BRAND)
    management = pick_re(raw.get("management"), _MANAGEMENT) or pick_re(title, _MANAGEMENT)
    out = {
        "ports": n_ports,
        "port_speed": speed(raw.get("port_speed")) or speed(raw.get("ethernet_ports")) or speed(title),
        "poe_ports": poe,
        "poe_budget_w": poe_watts(raw.get("poe_budget")),
        "sfp_ports": sfp(raw.get("sfp_ports")),
        "management": management,
        "mounting": pick_re(raw.get("mounting"), _MOUNTING) or pick_re(title, _MOUNTING[:2]),
        # industrial grade: wide temperature (down to -20 °C or colder) or sold as industrial / DIN rail
        "industrial": (True if re.search(r"-\s*(2\d|3\d|4\d)\s*°?\s*c?", temp) or "industrial" in title.lower()
                       else False if temp else None),
        "dual_power": raw.get("dual_power"),
        "ring": raw.get("ring"),
        "brand": brand[0] if brand else None,
    }
    flags = []
    for name, field in [("ethernet_ports", "ports"), ("poe_ports", "poe_ports"), ("sfp_ports", "sfp_ports")]:
        if raw.get(name) not in (None, "") and out[field] is None:
            flags.append(f"{name}: unrecognised value {raw[name]!r}")
    return out, flags


# criteria field -> (product spec field, comparison, label)
SWITCH_CHECKS = {
    "min_ports": ("ports", at_least, "Ethernet ports"),
    "port_speed": ("port_speed", at_least_level(SPEEDS), "Port speed"),
    "min_poe_ports": ("poe_ports", at_least, "PoE ports"),
    "min_poe_budget": ("poe_budget_w", at_least, "PoE budget"),
    "min_sfp_ports": ("sfp_ports", at_least, "SFP (fibre) ports"),
    "management": ("management", at_least_level(LEVELS), "Management"),
    "mounting": ("mounting", equals, "Mounting"),
    "industrial": ("industrial", equals, "Industrial grade"),
    "dual_power": ("dual_power", equals, "Dual power input"),
    "ring": ("ring", equals, "Ring redundancy"),
}
SWITCH_UNITS = {"min_poe_budget": "W"}


NETWORK_SWITCH = DeviceDefinition(
    key="network_switch",
    label="Network switch",
    criteria_model=SwitchCriteria,
    spec_model=SwitchSpec,
    stub_spec=_stub_spec,
    extraction_model=SwitchExtraction,
    extraction_hint=SWITCH_HINT,
    normalize=normalize_switch,
    checks=SWITCH_CHECKS,
    units=SWITCH_UNITS,
    search_term="network switch",
    brands=get_args(Brand),
    page_words=("switch", "ethernet", "port", "poe", "sfp", "gigabit", "rj45", "managed"),
    search_hint=(
        "The buyer wants an Ethernet network switch (e.g. a PoE switch for IP cameras, or an industrial DIN-rail "
        "switch), from makers such as TP-Link, Hikvision, Cisco, D-Link, Moxa or Phoenix Contact; don't restrict "
        "it to one brand. Say 'switch' with the port count and type when given (e.g. '16 port PoE switch', '8 "
        "port industrial Ethernet switch DIN rail'). Never write queries that would find routers, Wi-Fi access "
        "points, media converters or electrical switches."
    ),
    fields=[
        FieldDef(name="min_ports", label="Ethernet ports", kind="number", search_word="port",
                 help="At least: RJ45 ports, not counting fibre"),
        FieldDef(name="port_speed", label="Port speed", kind="select", options=SPEEDS, search_word="",
                 help="This speed or faster"),
        FieldDef(name="min_poe_ports", label="PoE ports", kind="number", search_word="PoE",
                 help="At least: ports that power cameras or access points"),
        FieldDef(name="min_poe_budget", label="PoE budget", kind="number", unit="W",
                 help="At least: total power for all PoE ports, e.g. 120"),
        FieldDef(name="min_sfp_ports", label="SFP (fibre) ports", kind="number", search_word="SFP",
                 help="At least: fibre uplinks"),
        FieldDef(name="management", label="Management", kind="select", options=LEVELS, search_word="",
                 help="This level or more"),
        FieldDef(name="mounting", label="Mounting", kind="select", options=list(get_args(Mounting)),
                 search_word=""),
        FieldDef(name="industrial", label="Industrial grade", kind="toggle",
                 help="Wide temperature range, for panels and harsh sites"),
        FieldDef(name="dual_power", label="Dual power input", kind="toggle",
                 help="Two power inputs: keeps running if one fails"),
        FieldDef(name="ring", label="Ring redundancy", kind="toggle",
                 help="ERPS, MRP or a maker's ring: the network survives a cut cable"),
        *SHARED_FIELDS,
    ],
)
