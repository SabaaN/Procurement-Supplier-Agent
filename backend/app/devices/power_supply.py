"""Power supply (industrial switching power supply) criteria, spec and form."""
import re
from typing import Literal, get_args

from pydantic import BaseModel, PositiveFloat, PositiveInt

from .base import SHARED_FIELDS, DeviceDefinition, FieldDef, ProductBase, Req, SharedCriteria
from .compare import all_of, at_least, equals, same_number, within_range
from .parse import ip_rating, pick, pick_all

InputType = Literal["Single-phase AC", "Three-phase AC", "DC input"]
Mounting = Literal["DIN rail", "Enclosed / panel", "Open frame", "Adapter / desktop", "Rack"]
Cert = Literal["CE", "UL", "CB", "RoHS"]
Brand = Literal[
    "Mean Well", "Phoenix Contact", "Siemens", "Omron", "Schneider Electric", "Weidmüller", "Puls", "TDK-Lambda",
    "Murrelektronik", "Delta", "Mornsun", "ABB", "Allen-Bradley", "Wago", "Traco", "Cosel", "XP Power", "Recom",
    "Idec", "Chint", "Delixi", "Sick", "Eaton", "Lovato",
]


class PowerSupplyCriteria(SharedCriteria):
    """What the buyer asks for. Every spec is optional and carries its own level."""

    output_voltage: Req[PositiveFloat] | None = None  # V DC out, e.g. 24
    min_current: Req[PositiveFloat] | None = None  # A
    min_power: Req[PositiveFloat] | None = None  # W
    input_type: Req[InputType] | None = None
    mains_voltage: Req[PositiveFloat] | None = None  # V: the buyer's supply, must be in the input range
    mounting: Req[Mounting] | None = None
    min_efficiency: Req[PositiveFloat] | None = None  # %
    min_ip: Req[PositiveInt] | None = None
    min_max_temp: Req[float] | None = None  # °C: the hottest ambient it runs in
    certifications: Req[list[Cert]] | None = None  # all of these
    pfc: Req[bool] | None = None
    dc_ok: Req[bool] | None = None
    fanless: Req[bool] | None = None


class PowerSupplySpec(ProductBase):
    """What was extracted from a product page. Every spec is nullable: not on page -> None."""

    output_voltage_v: float | None = None
    output_current_a: float | None = None
    output_power_w: float | None = None
    input_type: InputType | None = None
    input_min_v: float | None = None
    input_max_v: float | None = None
    mounting: Mounting | None = None
    efficiency_pct: float | None = None
    ip_rating: int | None = None
    max_temp_c: float | None = None
    certifications: list[Cert] = []
    pfc: bool | None = None
    dc_ok: bool | None = None
    fanless: bool | None = None
    brand: Brand | None = None  # read off the page and shown in results; not a search requirement
    extra_specs: dict[str, str] = {}


def _stub_spec(i: int, url: str) -> PowerSupplySpec:
    """Fake product for pipeline tests (no Groq)."""
    return PowerSupplySpec(
        title=f"Stub power supply {i + 1}",
        supplier="stub-supplier",
        source_url=url,
        price=4500 + 6000 * i,
        currency="PKR",
        output_voltage_v=[24.0, 24.0, 12.0][i % 3],
        output_current_a=[5.0, 10.0, 20.0][i % 3],
        output_power_w=[120.0, 240.0, 240.0][i % 3],
        input_type=["Single-phase AC", "Single-phase AC", "Three-phase AC"][i % 3],
        input_min_v=[85.0, 90.0, 340.0][i % 3],
        input_max_v=[264.0, 264.0, 575.0][i % 3],
        mounting=["DIN rail", "DIN rail", "Enclosed / panel"][i % 3],
        efficiency_pct=[89.0, 93.0, 91.0][i % 3],
        ip_rating=20,
        max_temp_c=[70.0, 70.0, 60.0][i % 3],
        certifications=[["CE", "RoHS"], ["CE", "UL", "CB", "RoHS"], ["CE"]][i % 3],
        pfc=[False, True, True][i % 3],
        dc_ok=[False, True, False][i % 3],
        fanless=[True, True, False][i % 3],
        brand=["Mean Well", "Phoenix Contact", "Mornsun"][i % 3],
    )


class PowerSupplyExtraction(BaseModel):
    """What the LLM fills in from one page. Deliberately loose: Python normalises it."""

    is_product_page: bool
    is_listing_page: bool = False
    is_right_device_type: bool | None = None  # see POWER_SUPPLY_HINT
    title: str | None = None
    supplier: str | None = None
    part_number: str | None = None
    price: float | None = None
    currency: str | None = None
    moq: int | None = None
    brand: str | None = None
    output_voltage: str | None = None  # as written: "24 V DC (adjustable 22.5-28.5 V)"
    output_current: str | None = None  # as written: "10 A"
    output_power: str | None = None  # as written: "240 W"
    input_voltage: str | None = None  # as written: "85-264 VAC, 120-370 VDC", "3 x 340-575 VAC"
    mounting: str | None = None  # as written: "DIN rail", "enclosed", "open frame"
    efficiency: str | None = None  # as written: "up to 93%"
    ip_rating: str | None = None
    operating_temperature: str | None = None  # as written: "-25 to +70 °C (derating above 55 °C)"
    certifications: list[str] | None = None  # null allowed: models write null for 'none found'
    pfc: bool | None = None
    dc_ok: bool | None = None
    cooling: str | None = None  # as written: "free air convection", "fan"


POWER_SUPPLY_HINT = (
    "Power supply (industrial switching power supply, SMPS). is_right_device_type: true for AC-DC and DC-DC "
    "power supplies for control panels and machines: DIN-rail, enclosed / panel-mount, open-frame and "
    "industrial adapter types, and constant-voltage LED power supplies, from makers like Mean Well, Phoenix "
    "Contact, Siemens, Omron, Weidmüller, Puls, TDK-Lambda, Mornsun. false for lab / bench power supplies with "
    "adjustable knobs, UPS units, inverters, battery and phone / laptop chargers, PC (ATX) power supplies, plain "
    "transformers, constant-current LED drivers, power banks, and bare DIY converter modules. "
    "Copy each spec exactly as written, with its unit: output_voltage (e.g. '24 V DC'), output_current "
    "(e.g. '10 A'), output_power (e.g. '240 W'), input_voltage (every input range, e.g. '85-264 VAC, "
    "120-370 VDC' or '3 x 340-575 VAC'), mounting (e.g. 'DIN rail'), efficiency (e.g. '93%'), ip_rating, "
    "operating_temperature (e.g. '-25 to +70 °C'), certifications (e.g. CE, UL, cUL, CB, RoHS), cooling (e.g. "
    "'free air convection' or 'fan'). pfc: true if it has power factor correction (PFC). dc_ok: true if it has "
    "a DC OK signal, relay or LED. brand: the maker. Report the price of a single unit."
)

# --- normalisation: loose LLM text -> the exact values our criteria use ---
_MOUNTING = [
    (r"din|35\s*mm\s*rail|ts\s*35|rail[\s-]?mount", "DIN rail"),
    (r"open[\s-]?frame|pcb|open type|u[\s-]?bracket", "Open frame"),
    (r"adapt[eo]r|desktop|plug[\s-]?in|wall[\s-]?mount(ed)? adapter|external", "Adapter / desktop"),
    (r"\brack\b|\b1u\b|19\s*(\"|inch)", "Rack"),
    (r"enclosed|panel|chassis|metal case|box|cabinet|wall[\s-]?mount|screw", "Enclosed / panel"),
]
_CERT = [
    (r"\bce\b", "CE"),
    (r"\bc?ul\b|\bul\s?\d|\bcul|\bcurus|\bul[\s-]?listed|\bul[\s-]?recogni", "UL"),
    (r"\bcb\b|\biecee\b", "CB"),
    (r"\brohs\b", "RoHS"),
]
_BRAND = [(rf"\b{re.escape(b.lower())}\b", b) for b in get_args(Brand)] + [
    (r"mean\s*well|meanwell|\bmw\b", "Mean Well"),
    (r"weidmuller|weidmueller", "Weidmüller"),
    (r"\bschneider\b", "Schneider Electric"),
    (r"\btdk\b|\blambda\b", "TDK-Lambda"),
    (r"\bmurr\b", "Murrelektronik"),
    (r"\bphoenix\b", "Phoenix Contact"),
    (r"rockwell", "Allen-Bradley"),
]
_NUM = r"(\d+(?:[.,]\d+)?)"


def _num(text: str) -> float:
    return float(text.replace(",", "."))


def volts(value) -> float | None:
    """The output voltage: '24 V DC' -> 24, '24VDC (adj. 21.6-28.8 V)' -> 24, '+12V' -> 12."""
    m = re.search(rf"{_NUM}\s*v(?:dc|ac|olts?)?\b", str(value or "").lower())
    v = _num(m.group(1)) if m else None
    return v if v and v <= 1000 else None


def title_volts(title: str) -> float | None:
    """The output voltage from a title: the DC one ('AC 220V to DC 24V' -> 24, '24VDC 10A' -> 24). A title
    with several plain voltages and no DC marked says nothing for sure."""
    s = str(title or "").lower()
    m = re.search(rf"{_NUM}\s*v\s*dc\b|\bdc\s*{_NUM}\s*v\b", s)
    if m:
        v = _num(m.group(1) or m.group(2))
        return v if v <= 1000 else None
    plain = re.findall(rf"{_NUM}\s*v(?!ac|\s*ac)\b", s)
    return _num(plain[0]) if len(plain) == 1 and _num(plain[0]) <= 1000 else None


def amps(value) -> float | None:
    """'10 A' -> 10, '500 mA' -> 0.5. The first current written."""
    s = str(value or "").lower()
    m = re.search(rf"{_NUM}\s*(ma|a|amps?)\b", s)
    if not m:
        return None
    a = _num(m.group(1)) / (1000 if m.group(2) == "ma" else 1)
    return a if 0 < a <= 2000 else None


def watts(value) -> float | None:
    """'240 W' -> 240, '1.2 kW' -> 1200. The first power written."""
    s = str(value or "").lower()
    m = re.search(rf"{_NUM}\s*(kw|w|watts?)\b", s)
    if not m:
        return None
    w = _num(m.group(1)) * (1000 if m.group(2) == "kw" else 1)
    return w if 0 < w <= 100_000 else None


def input_range(value) -> tuple[InputType | None, float | None, float | None]:
    """'85-264 VAC, 120-370 VDC' -> ('Single-phase AC', 85, 264); '3 x 340-575 VAC' -> three-phase;
    '18-36 VDC' -> DC input. AC ranges come first: they're what the buyer plugs into."""
    s = str(value or "").lower().replace("~", "-").replace("–", "-").replace(" to ", "-")
    if not s.strip():
        return None, None, None
    three = re.search(r"3\s*[x×]|3[\s-]?phase|three[\s-]?phase|3\s*ph\b|3ac|3\s*~", s)
    ranges = []
    for m in re.finditer(rf"{_NUM}\s*v?\s*-\s*{_NUM}\s*v?\s*(ac|dc|vac|vdc)?", s):
        lo, hi = _num(m.group(1)), _num(m.group(2))
        kind = (m.group(3) or "").replace("v", "") or ("dc" if "dc" in s and "ac" not in s else "ac")
        if 0 < lo < hi <= 1000:
            ranges.append((kind, lo, hi))
    if not ranges:  # a single value: '230 VAC', '24 VDC'
        m = re.search(rf"{_NUM}\s*v?\s*(ac|dc|vac|vdc)\b", s)
        if m:
            v = _num(m.group(1))
            ranges.append((m.group(2).replace("v", ""), v, v))
    if not ranges:
        return None, None, None
    kind, lo, hi = next((r for r in ranges if r[0] == "ac"), ranges[0])
    if kind == "dc":
        return "DC input", lo, hi
    return ("Three-phase AC" if three else "Single-phase AC"), lo, hi


def percent(value) -> float | None:
    """'up to 93.5%' -> 93.5; the highest percentage written."""
    found = [_num(m) for m in re.findall(rf"{_NUM}\s*%", str(value or ""))]
    best = max((f for f in found if 0 < f <= 100), default=None)
    return best


def max_temp(value) -> float | None:
    """'-25 to +70 °C (derating above 55 °C)' -> 70: the hottest ambient written."""
    s = str(value or "").lower().replace("℃", "°c").replace("−", "-")
    found = []
    for m in re.finditer(rf"([+-]?)\s*{_NUM}\s*(?:°\s*c|deg(?:rees)?\s*c|°)", s):
        v = _num(m.group(2))
        before = s[:m.start()].rstrip()
        # '-25 °C' is minus 25; in '25-70 °C' the dash is a range, not a minus
        if m.group(1) == "-" and not (before and before[-1].isdigit()):
            v = -v
        found.append(v)
    best = max(found, default=None)
    return best if best is not None and -60 <= best <= 150 else None


def normalize_power_supply(raw: dict) -> tuple[dict, list[str]]:
    """Loose extraction -> PowerSupplySpec fields, plus flags. Unknown values become None, never guessed."""
    title = raw.get("title") or ""
    volt = volts(raw.get("output_voltage")) or title_volts(title)
    amp = amps(raw.get("output_current")) or amps(title)
    watt = watts(raw.get("output_power")) or watts(title)
    if volt and amp and not watt:  # P = V x I: pages often give two of the three
        watt = round(volt * amp, 1)
    elif volt and watt and not amp:
        amp = round(watt / volt, 2)
    kind, lo, hi = input_range(raw.get("input_voltage"))
    cooling = str(raw.get("cooling") or "").lower()
    brand = pick_all(raw.get("brand") or "", _BRAND) or pick_all(title, _BRAND)
    out = {
        "output_voltage_v": volt,
        "output_current_a": amp,
        "output_power_w": watt,
        "input_type": kind,
        "input_min_v": lo,
        "input_max_v": hi,
        "mounting": pick(raw.get("mounting"), _MOUNTING) or pick(title, _MOUNTING[:4]),
        "efficiency_pct": percent(raw.get("efficiency")),
        "ip_rating": ip_rating(raw.get("ip_rating")),
        "max_temp_c": max_temp(raw.get("operating_temperature")),
        "certifications": [c for c in get_args(Cert) if c in pick_all(raw.get("certifications") or [], _CERT)],
        "pfc": raw.get("pfc"),
        "dc_ok": raw.get("dc_ok"),
        "fanless": (True if re.search(r"convection|fanless|no fan|passive", cooling)
                    else False if re.search(r"\bfan\b|forced", cooling) else None),
        "brand": brand[0] if brand else None,
    }
    flags = []
    for name, field in [("output_voltage", "output_voltage_v"), ("output_current", "output_current_a"),
                        ("output_power", "output_power_w"), ("input_voltage", "input_min_v")]:
        if raw.get(name) not in (None, "") and out[field] is None:
            flags.append(f"{name}: unrecognised value {raw[name]!r}")
    return out, flags


# criteria field -> (product spec field, comparison, label)
POWER_SUPPLY_CHECKS = {
    "output_voltage": ("output_voltage_v", same_number, "Output voltage"),
    "min_current": ("output_current_a", at_least, "Output current"),
    "min_power": ("output_power_w", at_least, "Output power"),
    "input_type": ("input_type", equals, "Input"),
    "mains_voltage": (("input_min_v", "input_max_v"), within_range, "Input voltage"),
    "mounting": ("mounting", equals, "Mounting"),
    "min_efficiency": ("efficiency_pct", at_least, "Efficiency"),
    "min_ip": ("ip_rating", at_least, "IP rating"),
    "min_max_temp": ("max_temp_c", at_least, "Max ambient temperature"),
    "certifications": ("certifications", all_of, "Certifications"),
    "pfc": ("pfc", equals, "PFC"),
    "dc_ok": ("dc_ok", equals, "DC OK signal"),
    "fanless": ("fanless", equals, "Fanless"),
}
POWER_SUPPLY_UNITS = {"output_voltage": "V", "min_current": "A", "min_power": "W", "mains_voltage": "V",
                      "min_efficiency": "%", "min_max_temp": "°C"}


POWER_SUPPLY = DeviceDefinition(
    key="power_supply",
    label="Power supply",
    criteria_model=PowerSupplyCriteria,
    spec_model=PowerSupplySpec,
    stub_spec=_stub_spec,
    extraction_model=PowerSupplyExtraction,
    extraction_hint=POWER_SUPPLY_HINT,
    normalize=normalize_power_supply,
    checks=POWER_SUPPLY_CHECKS,
    units=POWER_SUPPLY_UNITS,
    search_term="industrial power supply",
    page_words=("power supply", "smps", "switching", "din rail", "vdc", "output voltage", "watt", "psu"),
    search_hint=(
        "The buyer wants an industrial switching power supply (SMPS) for a control panel or machine, from makers "
        "such as Mean Well, Phoenix Contact, Siemens, Omron or Mornsun; don't restrict it to one brand. Say "
        "'power supply' or 'SMPS' with the output voltage and current or power when given (e.g. '24V 10A DIN "
        "rail power supply'). Never write queries that would find bench / lab power supplies, UPS units, "
        "chargers, PC power supplies or LED drivers."
    ),
    fields=[
        FieldDef(name="output_voltage", label="Output voltage", kind="number", unit="V",
                 help="DC output, e.g. 24"),
        FieldDef(name="min_current", label="Output current", kind="number", unit="A", help="At least, e.g. 10"),
        FieldDef(name="min_power", label="Output power", kind="number", unit="W", help="At least, e.g. 240"),
        FieldDef(name="input_type", label="Input", kind="select", options=list(get_args(InputType)),
                 search_word=""),
        FieldDef(name="mains_voltage", label="Your input voltage", kind="number", unit="V",
                 help="Must be within its input range, e.g. 230 or 400"),
        FieldDef(name="mounting", label="Mounting", kind="select", options=list(get_args(Mounting)),
                 search_word=""),
        FieldDef(name="min_efficiency", label="Efficiency", kind="number", unit="%", help="At least, e.g. 90"),
        FieldDef(name="min_ip", label="IP rating", kind="number", help="At least, e.g. 20 or 67"),
        FieldDef(name="min_max_temp", label="Max ambient temperature", kind="number", unit="°C",
                 help="At least: the hottest it must run in, e.g. 60"),
        FieldDef(name="certifications", label="Certifications", kind="multiselect", options=list(get_args(Cert)),
                 search_word="", help="All of these"),
        FieldDef(name="pfc", label="PFC", kind="toggle", help="Power factor correction"),
        FieldDef(name="dc_ok", label="DC OK signal", kind="toggle", help="A relay or LED that reports the output is OK"),
        FieldDef(name="fanless", label="Fanless", kind="toggle", help="Cooled by convection: no fan to wear out"),
        *SHARED_FIELDS,
    ],
)
