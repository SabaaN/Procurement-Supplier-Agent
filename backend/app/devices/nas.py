"""NAS (network-attached storage) criteria, spec and form."""
import re
from typing import Literal, get_args

from pydantic import BaseModel, PositiveFloat, PositiveInt

from .base import SHARED_FIELDS, DeviceDefinition, FieldDef, ProductBase, Req, SharedCriteria
from .compare import at_least, contains, equals
from .network_switch import at_least_level
from .parse import pick_all, pick_re

Drives = Literal["Diskless", "With drives"]
FormFactor = Literal["Desktop", "Rackmount"]
# ordered slowest to fastest: a wanted speed also accepts anything faster
NetSpeed = Literal["1 GbE", "2.5 GbE", "10 GbE"]
Raid = Literal["RAID 1", "RAID 5", "RAID 6", "RAID 10"]
Brand = Literal["Synology", "QNAP", "Asustor", "TerraMaster", "Western Digital", "Buffalo", "UGREEN", "TrueNAS"]

NET_SPEEDS = list(get_args(NetSpeed))


class NasCriteria(SharedCriteria):
    """What the buyer asks for. Every spec is optional and carries its own level."""

    min_bays: Req[PositiveInt] | None = None
    drives_included: Req[Drives] | None = None  # the form starts on Diskless, Must have
    min_capacity_tb: Req[PositiveFloat] | None = None  # raw, before RAID; only NAS sold with drives have one
    form_factor: Req[FormFactor] | None = None
    network_speed: Req[NetSpeed] | None = None  # this speed or faster
    min_lan_ports: Req[PositiveInt] | None = None
    min_ram_gb: Req[PositiveFloat] | None = None
    raid_level: Req[Raid] | None = None
    min_nvme_slots: Req[PositiveInt] | None = None
    pcie_slot: Req[bool] | None = None
    hot_swap: Req[bool] | None = None
    redundant_psu: Req[bool] | None = None
    min_camera_channels: Req[PositiveInt] | None = None


class NasSpec(ProductBase):
    """What was extracted from a product page. Every spec is nullable: not on page -> None."""

    bays: int | None = None
    drives_included: Drives | None = None
    capacity_tb: float | None = None  # raw capacity of the drives it comes with
    form_factor: FormFactor | None = None
    network_speed: NetSpeed | None = None  # fastest built-in network port
    lan_ports: int | None = None
    ram_gb: float | None = None  # installed, not the maximum
    raid_levels: list[Raid] = []
    nvme_slots: int | None = None  # 0: none
    pcie_slot: bool | None = None
    hot_swap: bool | None = None
    redundant_psu: bool | None = None
    camera_channels: int | None = None  # IP cameras its surveillance software supports
    brand: Brand | None = None  # read off the page and shown in results; not a search requirement
    extra_specs: dict[str, str] = {}


def _stub_spec(i: int, url: str) -> NasSpec:
    """Fake product for pipeline tests (no Groq)."""
    return NasSpec(
        title=f"Stub NAS {i + 1}",
        supplier="stub-supplier",
        source_url=url,
        price=60000 + 40000 * i,
        currency="PKR",
        bays=[2, 4, 8][i % 3],
        drives_included=["Diskless", "Diskless", "With drives"][i % 3],
        capacity_tb=[None, None, 32.0][i % 3],
        form_factor=["Desktop", "Desktop", "Rackmount"][i % 3],
        network_speed=["1 GbE", "2.5 GbE", "10 GbE"][i % 3],
        lan_ports=[1, 2, 4][i % 3],
        ram_gb=[2.0, 4.0, 8.0][i % 3],
        raid_levels=[["RAID 1"], ["RAID 1", "RAID 5", "RAID 10"], ["RAID 1", "RAID 5", "RAID 6", "RAID 10"]][i % 3],
        nvme_slots=[0, 2, 2][i % 3],
        pcie_slot=[False, False, True][i % 3],
        hot_swap=[False, True, True][i % 3],
        redundant_psu=[False, False, True][i % 3],
        camera_channels=[20, 40, 80][i % 3],
        brand=["Synology", "QNAP", "Asustor"][i % 3],
        badges=[["Diskless"], ["Diskless"], ["Drives included"]][i % 3],
    )


class NasExtraction(BaseModel):
    """What the LLM fills in from one page. Deliberately loose: Python normalises it."""

    is_product_page: bool
    is_listing_page: bool = False
    is_right_device_type: bool | None = None  # see NAS_HINT
    title: str | None = None
    supplier: str | None = None
    part_number: str | None = None
    price: float | None = None
    currency: str | None = None
    moq: int | None = None
    brand: str | None = None
    bays: str | None = None  # as written: "4-bay", "8 x 3.5\" SATA"
    drives: str | None = None  # as written: "diskless", "includes 4 x 4 TB WD Red", "16TB"
    form_factor: str | None = None  # as written: "desktop", "tower", "2U rackmount"
    network: str | None = None  # as written: "2 x 1GbE RJ-45, 2 x 10GbE SFP+"
    memory: str | None = None  # as written: "4 GB DDR4 (expandable to 32 GB)"
    raid: str | None = None  # as written: "RAID 0, 1, 5, 6, 10, JBOD, SHR"
    m2_slots: str | None = None  # as written: "2 x M.2 2280 NVMe"; "none"
    pcie_slot: bool | None = None
    hot_swap: bool | None = None
    redundant_psu: bool | None = None
    surveillance: str | None = None  # as written: "up to 40 IP cameras (2 free licenses)"


NAS_HINT = (
    "NAS (network-attached storage). is_right_device_type: true for NAS units of any size, desktop or rackmount, "
    "sold empty (diskless) or with drives, from makers like Synology (DiskStation, RackStation), QNAP, Asustor, "
    "TerraMaster, Western Digital (My Cloud), Buffalo (LinkStation, TeraStation), UGREEN, TrueNAS. false for "
    "NVRs and DVRs, DAS and USB drive enclosures, external hard drives, hard drives or SSDs sold on their own "
    "(even 'NAS drives' like WD Red or Seagate IronWolf), NAS add-ons (expansion units such as Synology DX/RX or "
    "QNAP TL, rack rails, RAM modules, network cards), routers with a USB storage port, servers, mini PCs and "
    "cloud storage plans. Copy each spec exactly as written: bays (e.g. '4-bay', '8 x 3.5\" SATA'), drives "
    "(whether it comes with drives: e.g. 'diskless', 'without HDD', 'includes 4 x 4 TB', or the capacity in the "
    "title such as '16TB'), form_factor (e.g. 'desktop', 'tower', '2U rackmount'), network (every built-in "
    "network port with its speed, e.g. '2 x 1GbE RJ-45, 2 x 10GbE SFP+'), memory (installed RAM and the "
    "maximum, e.g. '4 GB DDR4, expandable to 32 GB'), raid (every RAID level listed, e.g. 'RAID 0, 1, 5, 6, "
    "10, JBOD, SHR'), m2_slots (M.2 / NVMe SSD slots, e.g. '2 x M.2 2280 NVMe'; 'none' if it has none), "
    "surveillance (how many IP cameras its surveillance software supports, e.g. 'up to 40 IP cameras'). "
    "pcie_slot: true if it has a PCIe expansion slot. hot_swap: true if drives can be swapped while it runs. "
    "redundant_psu: true if it has two (redundant) power supplies. brand: the maker. Report the price of a "
    "single unit, and say in drives whether that price includes drives."
)

# --- normalisation: loose LLM text -> the exact values our criteria use ---
_DISKLESS = r"diskless|without\s+(hdds?|hard\s*dri\w*|drives?|disks?|storage)|no\s+(hdds?|drives?|disks?)\b|barebone|" \
            r"enclosure\s+only|(hdds?|drives?|disks?)\s+not\s+included|0\s*tb\b"
_POPULATED = r"includ\w*\s+\d|\d+\s*x\s*\d+(\.\d+)?\s*tb|pre-?install|pre-?populated|populated|with\s+\d+(\.\d+)?\s*tb|" \
             r"(hdds?|drives?|disks?)\s+included|\b\d+(\.\d+)?\s*tb\b"
_FORM = [
    (r"rack|\b[1-4]\s*u\b|\brs\s*\d|\bts-\d+[a-z]*u\b|\btvs-\w+u\b", "Rackmount"),
    (r"desktop|tower|desk|table", "Desktop"),
]
_BRAND = [(rf"\b{re.escape(b.lower())}\b", b) for b in get_args(Brand)] + [
    (r"diskstation|rackstation|\bds\d{3,4}\+?|\brs\d{3,4}", "Synology"),
    (r"\bwd\b|my\s*cloud", "Western Digital"),
    (r"lockerstor|drivestor|nimbustor|flashstor", "Asustor"),
    (r"terra\s*master", "TerraMaster"),
    (r"linkstation|terastation", "Buffalo"),
    (r"ixsystems|true\s*nas", "TrueNAS"),
    (r"\bnasync\b", "UGREEN"),
]


def _int(text, pattern) -> int | None:
    m = re.search(pattern, str(text or "").lower())
    return int(m.group(1)) if m else None


def bays(value) -> int | None:
    """'4-bay' -> 4, '8 x 3.5" SATA' -> 8, '12 bays' -> 12."""
    s = str(value or "").lower()
    n = _int(s, r"(\d{1,2})\s*[-\s]?\s*bays?\b") \
        or _int(s, r"(\d{1,2})\s*x\s*(?:3\.5|2\.5|sata|hdd|ssd|drive|disk)") \
        or _int(s, r"^\s*(\d{1,2})\s*$")
    return n if n and n <= 60 else None


def capacity_tb(value) -> float | None:
    """'4 x 4TB' -> 16, '16TB' -> 16, '2 x 8 TB WD Red' -> 16, '500 GB' -> 0.5. None for diskless."""
    s = str(value or "").lower()
    m = re.search(r"(\d{1,2})\s*x\s*(\d+(?:\.\d+)?)\s*(tb|gb)", s)
    if m:
        size = float(m.group(2)) / (1000 if m.group(3) == "gb" else 1)
        tb = int(m.group(1)) * size
    else:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(tb|gb)\b", s)
        if not m:
            return None
        tb = float(m.group(1)) / (1000 if m.group(2) == "gb" else 1)
    tb = round(tb, 2)
    return tb if 0 < tb <= 2000 else None


def drives(value, title: str = "") -> Drives | None:
    """Whether the price includes drives: 'diskless' / 'without HDD' -> Diskless; 'includes 4 x 4TB' or a
    capacity in the title ('DS923+ 16TB') -> With drives. A capacity limit ('supports up to 80 TB') doesn't count."""
    for text in (str(value or ""), title):
        s = re.sub(r"(up\s*to|max(imum)?|supports?|capacity\s*of\s*up\s*to)\s*\d+(\.\d+)?\s*tb\b", " ", text.lower())
        if re.search(_DISKLESS, s):
            return "Diskless"
        if re.search(_POPULATED, s):
            return "With drives"
    return None


def net_speed(value) -> NetSpeed | None:
    """The fastest built-in network port: '2 x 1GbE, 2 x 10GbE SFP+' -> 10 GbE; '2.5GbE' -> 2.5 GbE."""
    s = str(value or "").lower()
    if re.search(r"\b10\s*g(be|bps|b|bit|igabit)?\b|10gbase|sfp\+|10000\s*mbps|\b25\s*g", s):
        return "10 GbE"
    if re.search(r"2\.5\s*g|2500\s*mbps|\b5\s*gbe", s):
        return "2.5 GbE"
    if re.search(r"\b1\s*g(be|bps|b)?\b|gigabit|1000\s*mbps|\bgbe\b|10/100/1000", s):
        return "1 GbE"
    return None


def lan_ports(value) -> int | None:
    """Every built-in network port: '2 x 1GbE RJ-45, 2 x 10GbE SFP+' -> 4, 'Dual 2.5GbE' -> 2."""
    s = str(value or "").lower()
    counts = [int(n) for n in re.findall(r"(\d{1,2})\s*x\s*(?:[\d.]+\s*g|rj-?45|gigabit|lan|sfp|ethernet|10/100)", s)]
    if counts:
        n = sum(counts)
    elif re.search(r"\bdual\b", s):
        n = 2
    elif re.search(r"\bquad\b", s):
        n = 4
    elif re.search(r"[\d.]+\s*g(be|bps)|gigabit|rj-?45|ethernet|lan", s):
        n = 1
    else:
        n = None
    return n if n and n <= 32 else None


def ram_gb(value) -> float | None:
    """The installed memory: '4 GB DDR4 (expandable to 32 GB)' -> 4, '8GB' -> 8, '512 MB' -> 0.5."""
    s = re.sub(r"(expand\w*|up\s*to|max(imum)?)[^,;)]*", " ", str(value or "").lower())
    m = re.search(r"(\d+(?:\.\d+)?)\s*(gb|mb)\b", s)
    if not m:
        return None
    gb = float(m.group(1)) / (1024 if m.group(2) == "mb" else 1)
    return round(gb, 2) if 0 < gb <= 2048 else None


def raid_levels(value) -> list[Raid]:
    """'RAID 0, 1, 5, 6, 10, JBOD' -> RAID 1, 5, 6, 10 (the levels the form asks about)."""
    s = str(value or "").lower()
    nums = set()
    for m in re.finditer(r"raid\s*((?:\d{1,2}\s*(?:,|/|&|and|\+)?\s*)+)", s):
        nums |= set(re.findall(r"\d{1,2}", m.group(1)))
    return [f"RAID {n}" for n in ("1", "5", "6", "10") if n in nums]


def nvme_slots(value) -> int | None:
    """'2 x M.2 2280 NVMe' -> 2, 'M.2 NVMe slot' -> 1, 'none' -> 0."""
    s = str(value or "").lower()
    if re.fullmatch(r"\s*(0|none|no|n/?a|not\s+supported)\s*", s):
        return 0
    n = _int(s, r"(\d)\s*x\s*m\.?2") or _int(s, r"(?<![\w.])(\d)\s*(?:x\s*)?(?:m\.?2|nvme)") \
        or (1 if re.search(r"m\.?2|nvme", s) else None)
    return n if n is not None and n <= 16 else None


def camera_channels(value) -> int | None:
    """'up to 40 IP cameras (2 free licenses)' -> 40, '25 channels' -> 25."""
    s = str(value or "").lower()
    n = _int(s, r"(?:up\s*to\s*)?(\d{1,3})\s*(?:ip\s*)?(?:cameras?|cams?|channels?|ch\b)")
    return n if n and n <= 512 else None


def normalize_nas(raw: dict) -> tuple[dict, list[str]]:
    """Loose extraction -> NasSpec fields, plus flags. Unknown values become None, never guessed."""
    title = raw.get("title") or ""
    included = drives(raw.get("drives"), title)
    capacity = capacity_tb(raw.get("drives")) or (capacity_tb(title) if included == "With drives" else None)
    brand = pick_all(raw.get("brand") or "", _BRAND) or pick_all(title, _BRAND)
    out = {
        "bays": bays(raw.get("bays")) or bays(title),
        "drives_included": included,
        "capacity_tb": capacity if included == "With drives" else None,
        "form_factor": pick_re(raw.get("form_factor"), _FORM) or pick_re(title, _FORM),
        "network_speed": net_speed(raw.get("network")) or net_speed(title),
        "lan_ports": lan_ports(raw.get("network")),
        "ram_gb": ram_gb(raw.get("memory")),
        "raid_levels": raid_levels(raw.get("raid")),
        "nvme_slots": nvme_slots(raw.get("m2_slots")),
        "pcie_slot": raw.get("pcie_slot"),
        "hot_swap": raw.get("hot_swap"),
        "redundant_psu": raw.get("redundant_psu"),
        "camera_channels": camera_channels(raw.get("surveillance")),
        "brand": brand[0] if brand else None,
        # shown next to the product: diskless and populated prices aren't comparable
        "badges": {"Diskless": ["Diskless"], "With drives": ["Drives included"]}.get(included, []),
    }
    flags = []
    for name, field in [("bays", "bays"), ("memory", "ram_gb"), ("network", "network_speed")]:
        if raw.get(name) not in (None, "") and out[field] is None:
            flags.append(f"{name}: unrecognised value {raw[name]!r}")
    return out, flags


# criteria field -> (product spec field, comparison, label)
NAS_CHECKS = {
    "min_bays": ("bays", at_least, "Drive bays"),
    "drives_included": ("drives_included", equals, "Drives included"),
    "min_capacity_tb": ("capacity_tb", at_least, "Installed capacity"),
    "form_factor": ("form_factor", equals, "Form factor"),
    "network_speed": ("network_speed", at_least_level(NET_SPEEDS), "Network speed"),
    "min_lan_ports": ("lan_ports", at_least, "Network ports"),
    "min_ram_gb": ("ram_gb", at_least, "RAM"),
    "raid_level": ("raid_levels", contains, "RAID level"),
    "min_nvme_slots": ("nvme_slots", at_least, "M.2 NVMe slots"),
    "pcie_slot": ("pcie_slot", equals, "PCIe slot"),
    "hot_swap": ("hot_swap", equals, "Hot-swappable bays"),
    "redundant_psu": ("redundant_psu", equals, "Redundant power supply"),
    "min_camera_channels": ("camera_channels", at_least, "IP camera channels"),
}
NAS_UNITS = {"min_capacity_tb": "TB", "min_ram_gb": "GB"}


NAS = DeviceDefinition(
    key="nas",
    label="NAS",
    criteria_model=NasCriteria,
    spec_model=NasSpec,
    stub_spec=_stub_spec,
    extraction_model=NasExtraction,
    extraction_hint=NAS_HINT,
    normalize=normalize_nas,
    checks=NAS_CHECKS,
    units=NAS_UNITS,
    search_term="NAS",
    brands=get_args(Brand),
    page_words=("nas", "network attached storage", "network-attached storage", "bay", "raid", "diskstation",
                "rackstation", "storage server"),
    search_hint=(
        "The buyer wants a NAS (network-attached storage), from makers such as Synology, QNAP, Asustor or "
        "TerraMaster; don't restrict it to one brand. Say 'NAS' with the bay count and type when given (e.g. "
        "'4 bay NAS diskless', '8 bay rackmount NAS 10GbE'). Never write queries that would find NVRs or DVRs, "
        "external hard drives, USB drive enclosures, or hard drives sold on their own (such as 'NAS hard drive')."
    ),
    fields=[
        FieldDef(name="min_bays", label="Drive bays", kind="number", search_word="bay",
                 help="At least: how many drives it holds"),
        FieldDef(name="drives_included", label="Drives included", kind="select", options=list(get_args(Drives)),
                 search_word="", default="Diskless", default_level="must",
                 help="Diskless and with-drives prices can't be compared: choose Any to see both, each marked"),
        FieldDef(name="min_capacity_tb", label="Installed capacity", kind="number", unit="TB",
                 help="At least, raw (before RAID): only for NAS sold with drives"),
        FieldDef(name="form_factor", label="Form factor", kind="select", options=list(get_args(FormFactor)),
                 search_word="", help="Rackmount fits a 19-inch server rack"),
        FieldDef(name="network_speed", label="Network speed", kind="select", options=NET_SPEEDS, search_word="",
                 help="Its fastest port: this speed or faster"),
        FieldDef(name="min_lan_ports", label="Network ports", kind="number", search_word="LAN",
                 help="At least: built-in network ports"),
        FieldDef(name="min_ram_gb", label="RAM", kind="number", unit="GB", help="At least: installed memory"),
        FieldDef(name="raid_level", label="RAID level", kind="select", options=list(get_args(Raid)),
                 search_word="", help="It must support this RAID level"),
        FieldDef(name="min_nvme_slots", label="M.2 NVMe slots", kind="number", search_word="M.2",
                 help="At least: slots for SSD cache"),
        FieldDef(name="pcie_slot", label="PCIe slot", kind="toggle",
                 help="For adding a 10GbE card or more storage later"),
        FieldDef(name="hot_swap", label="Hot-swappable bays", kind="toggle",
                 help="Drives can be replaced while it runs"),
        FieldDef(name="redundant_psu", label="Redundant power supply", kind="toggle",
                 help="Two power supplies: keeps running if one fails (mostly rackmount)"),
        FieldDef(name="min_camera_channels", label="IP camera channels", kind="number", search_word="camera",
                 help="At least: cameras its surveillance software can record"),
        *SHARED_FIELDS,
    ],
)
