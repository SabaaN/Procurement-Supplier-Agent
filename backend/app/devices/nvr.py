"""NVR (network video recorder for IP cameras) criteria, spec and form."""
import re
from typing import Literal, get_args

from pydantic import BaseModel, PositiveFloat, PositiveInt

from .base import SHARED_FIELDS, DeviceDefinition, FieldDef, ProductBase, Req, SharedCriteria
from .compare import all_of, at_least, equals
from .parse import pick_all

Compression = Literal["H.265+", "H.265", "H.264+", "H.264"]
Smart = Literal["Face recognition", "ANPR / number plates", "Perimeter protection", "People & vehicle detection"]
Brand = Literal[
    "Hikvision", "Dahua", "Uniview", "CP Plus", "Tiandy", "TVT", "Hanwha", "Axis", "Bosch", "Honeywell",
    "Milesight", "Reolink", "EZVIZ", "Imou", "Ajax", "Provision-ISR", "Lorex", "Swann", "Annke",
]


class NvrCriteria(SharedCriteria):
    """What the buyer asks for. Every spec is optional and carries its own level."""

    min_channels: Req[PositiveInt] | None = None  # IP cameras it can record
    min_resolution_mp: Req[PositiveFloat] | None = None  # the highest camera resolution it records
    min_bandwidth: Req[PositiveFloat] | None = None  # Mbps of incoming video
    min_poe_ports: Req[PositiveInt] | None = None  # cameras it powers itself
    min_hdd_bays: Req[PositiveInt] | None = None
    min_hdd_tb: Req[PositiveFloat] | None = None  # largest disk per bay
    compression: Req[list[Compression]] | None = None  # all of these
    hdmi_4k: Req[bool] | None = None
    raid: Req[bool] | None = None
    onvif: Req[bool] | None = None  # records other brands' cameras
    smart_features: Req[list[Smart]] | None = None  # all of these
    alarm_io: Req[bool] | None = None


class NvrSpec(ProductBase):
    """What was extracted from a product page. Every spec is nullable: not on page -> None."""

    channels: int | None = None
    max_resolution_mp: float | None = None
    bandwidth_mbps: float | None = None
    poe_ports: int | None = None  # 0: none built in
    hdd_bays: int | None = None
    max_hdd_tb: float | None = None  # per disk
    compression: list[Compression] = []
    hdmi_4k: bool | None = None
    raid: bool | None = None
    onvif: bool | None = None
    smart_features: list[Smart] = []
    alarm_io: bool | None = None
    brand: Brand | None = None  # read off the page and shown in results; not a search requirement
    extra_specs: dict[str, str] = {}


def _stub_spec(i: int, url: str) -> NvrSpec:
    """Fake product for pipeline tests (no Groq)."""
    return NvrSpec(
        title=f"Stub NVR {i + 1}",
        supplier="stub-supplier",
        source_url=url,
        price=18000 + 12000 * i,
        currency="PKR",
        channels=[8, 16, 32][i % 3],
        max_resolution_mp=[8.0, 8.0, 12.0][i % 3],
        bandwidth_mbps=[80.0, 160.0, 256.0][i % 3],
        poe_ports=[8, 16, 0][i % 3],
        hdd_bays=[1, 2, 4][i % 3],
        max_hdd_tb=[10.0, 10.0, 16.0][i % 3],
        compression=[["H.265+", "H.265", "H.264"], ["H.265+", "H.265", "H.264+", "H.264"], ["H.265", "H.264"]][i % 3],
        hdmi_4k=[False, True, True][i % 3],
        raid=[False, False, True][i % 3],
        onvif=True,
        smart_features=[[], ["People & vehicle detection"], ["Face recognition", "Perimeter protection"]][i % 3],
        alarm_io=[False, True, True][i % 3],
        brand=["Hikvision", "Dahua", "Uniview"][i % 3],
    )


class NvrExtraction(BaseModel):
    """What the LLM fills in from one page. Deliberately loose: Python normalises it."""

    is_product_page: bool
    is_listing_page: bool = False
    is_right_device_type: bool | None = None  # see NVR_HINT
    title: str | None = None
    supplier: str | None = None
    part_number: str | None = None
    price: float | None = None
    currency: str | None = None
    moq: int | None = None
    brand: str | None = None
    channels: str | None = None  # as written: "16CH", "up to 32 IP cameras"
    max_resolution: str | None = None  # as written: "up to 12MP", "8MP (4K)"
    incoming_bandwidth: str | None = None  # as written: "160 Mbps"
    poe_ports: str | None = None  # as written: "16 PoE ports", "no PoE"
    hdd: str | None = None  # as written: "2 SATA, up to 10 TB each"
    compression: list[str] | None = None  # null allowed: models write null for 'none found'
    video_output: str | None = None  # as written: "HDMI up to 4K, VGA"
    raid: bool | None = None
    onvif: bool | None = None
    smart_features: list[str] | None = None  # null allowed: models write null for 'none found'
    alarm_io: str | None = None  # as written: "16 in / 4 out", "none"


NVR_HINT = (
    "NVR (network video recorder for IP cameras). is_right_device_type: true for NVRs that record IP cameras "
    "(standalone recorders, PoE NVRs, mini NVRs, and hybrid / XVR recorders that take IP cameras), from makers "
    "like Hikvision, Dahua, Uniview, CP Plus, Tiandy, TVT, Hanwha, Milesight, Reolink, EZVIZ, Imou. false for "
    "DVRs or XVRs for analog cameras only, the cameras themselves, CCTV kits or bundles sold with cameras, PoE "
    "switches, hard drives, monitors, VMS software and accessories. "
    "Copy each spec exactly as written, with its unit: channels (e.g. '16CH', 'up to 32 IP cameras'), "
    "max_resolution (the highest camera resolution it records, e.g. 'up to 12MP', '8MP / 4K'), "
    "incoming_bandwidth (e.g. '160 Mbps'), poe_ports (e.g. '16 PoE ports'; write 'none' if it says no PoE), "
    "hdd (bays and disk size, e.g. '2 SATA, up to 10 TB each'), compression (every codec listed, e.g. H.265+, "
    "H.265, H.264+, H.264), video_output (e.g. 'HDMI up to 4K, VGA'), alarm_io (e.g. '16/4', 'none'). "
    "raid: true if it supports RAID. onvif: true if it supports ONVIF. smart_features: every analytics feature "
    "listed (e.g. face recognition, ANPR / licence plate recognition, line crossing / intrusion, human and "
    "vehicle detection). brand: the maker. Report the price of a single unit."
)

# --- normalisation: loose LLM text -> the exact values our criteria use ---
_COMPRESSION = [
    (r"h\.?\s?265\s?\+|h\.?\s?265\s?plus|smart\s?(h\.?\s?)?265|\bh265p\b", "H.265+"),
    (r"h\.?\s?265(?!\s?\+|\s?plus)|\bhevc\b", "H.265"),
    (r"h\.?\s?264\s?\+|h\.?\s?264\s?plus|smart\s?(h\.?\s?)?264", "H.264+"),
    (r"h\.?\s?264(?!\s?\+|\s?plus)|\bavc\b", "H.264"),
]
_SMART = [
    (r"face|facial", "Face recognition"),
    (r"anpr|\blpr\b|licen[cs]e plate|number plate|plate recognition|vehicle plate", "ANPR / number plates"),
    (r"perimeter|line crossing|line-crossing|intrusion|tripwire|region (entrance|exit)|cross[\s-]?line",
     "Perimeter protection"),
    (r"human (and|&|/) vehicle|people (and|&|/) vehicle|vehicle (and|&|/) human|\bsmd\b|acusense|smart motion"
     r"|human detection|vehicle detection|person detection|target classification",
     "People & vehicle detection"),
]
_BRAND = [(rf"\b{re.escape(b.lower())}\b", b) for b in get_args(Brand)] + [
    (r"\bhik\b|hikvison|hik-?connect", "Hikvision"),
    (r"\bcpplus\b|cp-plus", "CP Plus"),
    (r"\bunv\b", "Uniview"),
]


def _int(text, pattern) -> int | None:
    m = re.search(pattern, str(text or "").lower())
    return int(m.group(1)) if m else None


def channels(value) -> int | None:
    """'16CH', '16-channel', 'up to 32 IP cameras', '16' -> the number of IP channels."""
    s = str(value or "").lower()
    n = (_int(s, r"(\d{1,3})\s*-?\s*(?:ch\b|chs\b|channels?|ip\s*cam|cameras?)")
         or _int(s, r"^\s*(\d{1,3})\s*$"))
    return n if n and n <= 512 else None


def resolution_mp(value) -> float | None:
    """'up to 12MP' -> 12, '8MP / 4K' -> 8, '4K' -> 8, '32 megapixel' -> 32. The highest written."""
    s = str(value or "").lower()
    found = [float(m) for m in re.findall(r"(\d+(?:\.\d+)?)\s*(?:mp\b|megapixels?|m\s*pixels?)", s)]
    if re.search(r"\b4k\b|3840\s*[x×]\s*2160", s):
        found.append(8.0)
    if re.search(r"\b8k\b|7680\s*[x×]\s*4320", s):
        found.append(32.0)
    best = max(found, default=None)
    return best if best and best <= 100 else None


def bandwidth_mbps(value) -> float | None:
    """'160 Mbps' -> 160, '1.5 Gbps' -> 1500. The largest written."""
    s = str(value or "").lower()
    found = [float(m) for m in re.findall(r"(\d+(?:\.\d+)?)\s*mb(?:ps|it)", s)]
    found += [float(m) * 1000 for m in re.findall(r"(\d+(?:\.\d+)?)\s*gb(?:ps|it)", s)]
    best = max(found, default=None)
    return best if best and best <= 10_000 else None


def poe_ports(value, model: str | None = None) -> int | None:
    """'16 PoE ports' -> 16, 'no PoE' -> 0. Failing that, a model code ending /16P or -16P
    (Hikvision / Dahua style) says 16."""
    s = str(value or "").lower()
    if re.search(r"\b(no|without|non)[\s-]*poe\b", s) or re.fullmatch(r"\s*(0|none|no|n/?a)\s*", s):
        return 0
    n = _int(s, r"(\d{1,2})\s*(?:x\s*)?(?:-?\s*ports?\s*)?(?:independent\s*)?(?:ieee\s*802\.3\w*\s*)?poe") \
        or _int(s, r"poe[^0-9]{0,20}(\d{1,2})\s*(?:ports?|ch)") or _int(s, r"^\s*(\d{1,2})\s*$")
    if n is None and model:
        n = _int(model, r"[-/](\d{1,2})p\b")
    return n if n is not None and n <= 64 else None


def hdd(value) -> tuple[int | None, float | None]:
    """'2 SATA, up to 10 TB each' -> (2, 10). 'up to 20 TB total' over 2 bays -> 10 per disk.
    A size with neither 'each' nor 'total' is taken as per disk (how makers usually write it)."""
    s = str(value or "").lower()
    bays = _int(s, r"(\d{1,2})\s*(?:x\s*)?(?:sata|hdds?|hard\s*dis[ck]s?|bays?|disks?|drives?)\b") \
        or _int(s, r"(?:sata|hdd)[^0-9]{0,12}[x×]\s*(\d{1,2})")
    m = re.search(r"(\d+(?:\.\d+)?)\s*tb", s)
    size = float(m.group(1)) if m else None
    if size and re.search(r"total|in all|overall|combined", s) and bays:
        size = round(size / bays, 1)
    return (bays if bays and bays <= 32 else None), (size if size and size <= 100 else None)


def alarm_io(value) -> bool | None:
    """'16/4', '4 in, 1 out' -> True; 'none', '0/0' -> False; nothing written -> None."""
    s = str(value or "").strip().lower()
    if not s:
        return None
    if re.search(r"\b(no|none|not supported|n/a)\b", s) or re.fullmatch(r"0\s*/\s*0|0", s):
        return False
    return True if re.search(r"\d|yes|supported|alarm", s) else None


def hdmi_4k(value) -> bool | None:
    """'HDMI up to 4K, VGA' -> True; 'HDMI 1080p' -> False; nothing about video out -> None."""
    s = str(value or "").lower()
    if re.search(r"\b[48]k\b|3840|2160|4096|7680", s):
        return True
    return False if re.search(r"hdmi|vga|1080|1920|1280", s) else None


def normalize_nvr(raw: dict) -> tuple[dict, list[str]]:
    """Loose extraction -> NvrSpec fields, plus flags. Unknown values become None, never guessed."""
    title = raw.get("title") or ""
    model = raw.get("part_number") or title
    compression = pick_all(raw.get("compression") or [], _COMPRESSION)
    for plus, base in (("H.265+", "H.265"), ("H.264+", "H.264")):  # a "+" codec is the plain one with extras
        if plus in compression and base not in compression:
            compression.append(base)
    compression = [c for c in get_args(Compression) if c in compression]
    bays, size = hdd(raw.get("hdd"))
    brand = pick_all(raw.get("brand") or "", _BRAND) or pick_all(title, _BRAND)
    out = {
        "channels": channels(raw.get("channels")) or channels(title),
        "max_resolution_mp": resolution_mp(raw.get("max_resolution")) or resolution_mp(title),
        "bandwidth_mbps": bandwidth_mbps(raw.get("incoming_bandwidth")),
        "poe_ports": poe_ports(raw.get("poe_ports"), model),
        "hdd_bays": bays,
        "max_hdd_tb": size,
        "compression": compression,
        "hdmi_4k": hdmi_4k(raw.get("video_output")),
        "raid": raw.get("raid"),
        "onvif": raw.get("onvif"),
        "smart_features": [s for s in get_args(Smart) if s in pick_all(raw.get("smart_features") or [], _SMART)],
        "alarm_io": alarm_io(raw.get("alarm_io")),
        "brand": brand[0] if brand else None,
    }
    flags = []
    for name, field in [("channels", "channels"), ("max_resolution", "max_resolution_mp"),
                        ("incoming_bandwidth", "bandwidth_mbps"), ("poe_ports", "poe_ports")]:
        if raw.get(name) not in (None, "") and out[field] is None:
            flags.append(f"{name}: unrecognised value {raw[name]!r}")
    if raw.get("hdd") and bays is None and size is None:
        flags.append(f"hdd: unrecognised value {raw['hdd']!r}")
    return out, flags


# criteria field -> (product spec field, comparison, label)
NVR_CHECKS = {
    "min_channels": ("channels", at_least, "Channels"),
    "min_resolution_mp": ("max_resolution_mp", at_least, "Max camera resolution"),
    "min_bandwidth": ("bandwidth_mbps", at_least, "Incoming bandwidth"),
    "min_poe_ports": ("poe_ports", at_least, "PoE ports"),
    "min_hdd_bays": ("hdd_bays", at_least, "HDD bays"),
    "min_hdd_tb": ("max_hdd_tb", at_least, "Max capacity per HDD"),
    "compression": ("compression", all_of, "Video compression"),
    "hdmi_4k": ("hdmi_4k", equals, "4K HDMI output"),
    "raid": ("raid", equals, "RAID"),
    "onvif": ("onvif", equals, "ONVIF"),
    "smart_features": ("smart_features", all_of, "Smart features"),
    "alarm_io": ("alarm_io", equals, "Alarm inputs/outputs"),
}
NVR_UNITS = {"min_channels": "CH", "min_resolution_mp": "MP", "min_bandwidth": "Mbps", "min_hdd_tb": "TB"}


NVR = DeviceDefinition(
    key="nvr",
    label="NVR",
    criteria_model=NvrCriteria,
    spec_model=NvrSpec,
    stub_spec=_stub_spec,
    extraction_model=NvrExtraction,
    extraction_hint=NVR_HINT,
    normalize=normalize_nvr,
    checks=NVR_CHECKS,
    units=NVR_UNITS,
    search_term="NVR",
    brands=get_args(Brand),
    page_words=("nvr", "network video recorder", "recorder", "channel", "poe", "h.265", "hdd", "ip camera"),
    search_hint=(
        "The buyer wants an NVR (network video recorder) for IP cameras, from makers such as Hikvision, Dahua, "
        "Uniview, CP Plus or Tiandy; don't restrict it to one brand. Say 'NVR' or 'network video recorder' in "
        "the query, with the channel count when given (e.g. '16 channel NVR', '8CH PoE NVR'). Never write "
        "queries that would find analog DVRs, CCTV kits with cameras, PoE switches or hard drives."
    ),
    fields=[
        FieldDef(name="min_channels", label="Channels", kind="number", unit="CH",
                 help="At least: how many IP cameras it can record"),
        FieldDef(name="min_resolution_mp", label="Max camera resolution", kind="number", unit="MP",
                 help="At least, e.g. 8 for 4K cameras"),
        FieldDef(name="min_bandwidth", label="Incoming bandwidth", kind="number", unit="Mbps",
                 help="At least: total video it can take in, e.g. 160"),
        FieldDef(name="min_poe_ports", label="PoE ports", kind="number", search_word="PoE",
                 help="At least: cameras it powers itself, without a separate switch"),
        FieldDef(name="min_hdd_bays", label="HDD bays", kind="number", search_word="HDD",
                 help="At least"),
        FieldDef(name="min_hdd_tb", label="Max capacity per HDD", kind="number", unit="TB",
                 help="At least, e.g. 10"),
        FieldDef(name="compression", label="Video compression", kind="multiselect",
                 options=list(get_args(Compression)), search_word="", help="All of these"),
        FieldDef(name="hdmi_4k", label="4K HDMI output", kind="toggle", help="For a 4K monitor"),
        FieldDef(name="raid", label="RAID", kind="toggle", help="Keeps recordings if a disk fails"),
        FieldDef(name="onvif", label="ONVIF", kind="toggle", help="Records cameras of other brands"),
        FieldDef(name="smart_features", label="Smart features", kind="multiselect", options=list(get_args(Smart)),
                 search_word="", help="All of these"),
        FieldDef(name="alarm_io", label="Alarm inputs/outputs", kind="toggle",
                 help="For sensors, sirens or door contacts"),
        *SHARED_FIELDS,
    ],
)
