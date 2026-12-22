"""The NAS device: criteria, reading pages, its checks, search wording, and a full search."""
import csv
import io

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.devices import get_device
from app.devices.nas import (NAS_CHECKS, NasCriteria, NasExtraction, bays, camera_channels, capacity_tb, drives,
                             lan_ports, net_speed, normalize_nas, nvme_slots, raid_levels, ram_gb)
from app.graph.checks import check_product
from app.main import app
from app.services import brands, extractor, query_planner

from .test_extraction import FakeLLM

real_extract_page = extractor.extract_page  # captured before the autouse fakes replace it
NAS = get_device("nas")


def nas(**kw):
    base = dict(title="nas", source_url="https://n.test/p", price=150000, currency="PKR", bays=4,
                drives_included="Diskless", capacity_tb=None, form_factor="Desktop", network_speed="2.5 GbE",
                lan_ports=2, ram_gb=4.0, raid_levels=["RAID 1", "RAID 5", "RAID 10"], nvme_slots=2, pcie_slot=False,
                hot_swap=True, redundant_psu=False, camera_channels=40)
    return {**base, **kw}


def check(criteria, product, **kw):
    return check_product(criteria, product, checks=NAS.checks, units=NAS.units, **kw)


# ---- criteria and form ----

def test_form_fields_map_to_criteria():
    fields = {f.name for f in NAS.fields}
    assert fields <= set(NasCriteria.model_fields) and set(NAS_CHECKS) <= fields
    assert len(NAS_CHECKS) == 13  # every spec kept


def test_drives_included_starts_on_diskless_must_have():
    field = next(f for f in NAS.fields if f.name == "drives_included")
    assert (field.default, field.default_level) == ("Diskless", "must")
    api = TestClient(app).get("/api/devices/nas").json()
    sent = next(f for f in api["fields"] if f["name"] == "drives_included")
    assert (sent["default"], sent["default_level"]) == ("Diskless", "must")


def test_brand_is_not_a_requirement_but_has_a_dropdown_and_maker_sites():
    assert "brand" not in NasCriteria.model_fields
    assert set(NAS.brands) == {"Synology", "QNAP", "Asustor", "TerraMaster", "Western Digital", "Buffalo", "UGREEN",
                               "TrueNAS"}
    assert all(brands.maker_site(b) for b in NAS.brands)


def test_criteria_validate():
    c = NasCriteria.model_validate({"min_bays": {"value": 4, "required": True},
                                    "network_speed": {"value": "10 GbE"}, "raid_level": {"value": "RAID 6"}})
    assert c.min_bays.value == 4
    with pytest.raises(ValidationError):
        NasCriteria.model_validate({"form_factor": {"value": "Pocket"}})


# ---- reading what pages write ----

@pytest.mark.parametrize("text, n", [("4-bay", 4), ("8 x 3.5\" SATA HDD", 8), ("12 bays", 12), ("2", 2),
                                     ("many", None)])
def test_bays(text, n):
    assert bays(text) == n


@pytest.mark.parametrize("value, title, result", [
    ("diskless", "", "Diskless"), ("without HDD", "", "Diskless"), ("HDD not included", "", "Diskless"),
    ("", "Synology DS923+ 4-Bay NAS (Diskless)", "Diskless"),
    ("includes 4 x 4TB WD Red Plus", "", "With drives"), ("", "WD My Cloud EX2 Ultra 8TB", "With drives"),
    ("supports up to 72 TB", "Synology DS923+", None),  # a capacity limit isn't drives
    (None, "QNAP TS-464", None),
])
def test_drives(value, title, result):
    assert drives(value, title) == result


@pytest.mark.parametrize("text, tb", [("4 x 4TB", 16), ("16TB", 16), ("2 x 8 TB WD Red", 16), ("500 GB", 0.5),
                                      ("diskless", None)])
def test_capacity(text, tb):
    assert capacity_tb(text) == tb


@pytest.mark.parametrize("text, speed, ports", [
    ("2 x 1GbE RJ-45, 2 x 10GbE SFP+", "10 GbE", 4), ("Dual 2.5GbE", "2.5 GbE", 2),
    ("1 x Gigabit LAN", "1 GbE", 1), ("4 x 1GbE RJ-45", "1 GbE", 4), ("", None, None),
])
def test_network(text, speed, ports):
    assert (net_speed(text), lan_ports(text)) == (speed, ports)


@pytest.mark.parametrize("text, gb", [("4 GB DDR4 ECC (expandable up to 32 GB)", 4), ("8GB", 8), ("512 MB", 0.5),
                                      ("expandable to 16 GB", None)])
def test_ram(text, gb):
    assert ram_gb(text) == gb


def test_raid_levels_nvme_and_cameras():
    assert raid_levels("RAID 0, 1, 5, 6, 10, JBOD, SHR") == ["RAID 1", "RAID 5", "RAID 6", "RAID 10"]
    assert raid_levels("Basic, JBOD, RAID 0/1") == ["RAID 1"]
    assert (nvme_slots("2 x M.2 2280 NVMe"), nvme_slots("none"), nvme_slots("M.2 NVMe slot")) == (2, 0, 1)
    assert camera_channels("up to 40 IP cameras (2 free licenses)") == 40


def test_normalize_marks_diskless_and_populated():
    out, _ = normalize_nas({"title": "Synology DS923+ 16TB (4 x 4TB)", "drives": "includes 4 x 4TB"})
    assert (out["drives_included"], out["capacity_tb"], out["badges"], out["brand"]) == (
        "With drives", 16, ["Drives included"], "Synology")
    out, _ = normalize_nas({"title": "QNAP TS-464 4-Bay NAS", "drives": "diskless", "form_factor": "tower"})
    assert (out["drives_included"], out["capacity_tb"], out["badges"], out["bays"], out["form_factor"]) == (
        "Diskless", None, ["Diskless"], 4, "Desktop")


def test_rackmount_from_the_model_name():
    out, _ = normalize_nas({"title": "Synology RackStation RS1221+ 8-Bay", "form_factor": None})
    assert out["form_factor"] == "Rackmount" and out["brand"] == "Synology"


# ---- checks ----

def test_diskless_must_have_drops_a_populated_nas():
    crit = {"drives_included": {"value": "Diskless", "required": True}}
    assert check(crit, nas(drives_included="With drives", capacity_tb=16))["dropped_for"]
    assert check(crit, nas())["met"] == ["Drives included"]


def test_raid_speed_and_counts():
    crit = {"raid_level": {"value": "RAID 6", "required": True}}
    assert check(crit, nas())["dropped_for"]
    assert check(crit, nas(raid_levels=["RAID 6"]))["met"] == ["RAID level"]
    crit = {"network_speed": {"value": "2.5 GbE", "required": True}, "min_bays": {"value": 4, "required": True}}
    assert check(crit, nas(network_speed="10 GbE", bays=8))["met"] == ["Drive bays", "Network speed"]
    assert check(crit, nas(network_speed="1 GbE"))["dropped_for"]


# ---- reading a page ----

def test_a_nas_page_becomes_a_product(monkeypatch):
    raw = NasExtraction(is_product_page=True, is_right_device_type=True, title="Synology DiskStation DS923+",
                        brand="Synology", bays="4-bay", drives="Diskless", form_factor="Desktop",
                        network="2 x 1GbE RJ-45 (optional 10GbE)", memory="4 GB DDR4 ECC (expandable up to 32 GB)",
                        raid="RAID 0, 1, 5, 6, 10, SHR", m2_slots="2 x M.2 2280 NVMe", pcie_slot=True, hot_swap=True,
                        redundant_psu=False, surveillance="up to 40 IP cameras", price=210000, currency="PKR")
    monkeypatch.setattr(extractor, "_llm", lambda *a: FakeLLM([raw]))
    kind, p = real_extract_page("nas", "https://n.test/ds923", "", "Synology DS923+ 4-bay NAS")
    assert kind == "product"
    assert (p["bays"], p["drives_included"], p["ram_gb"], p["nvme_slots"], p["camera_channels"]) == (
        4, "Diskless", 4, 2, 40)
    assert p["raid_levels"] == ["RAID 1", "RAID 5", "RAID 6", "RAID 10"] and p["badges"] == ["Diskless"]


def test_an_nvr_is_the_wrong_kind_of_product(monkeypatch):
    llm = FakeLLM([NasExtraction(is_product_page=True, is_right_device_type=False, title="Hikvision 16CH NVR")])
    monkeypatch.setattr(extractor, "_llm", lambda *a: llm)
    assert real_extract_page("nas", "https://n.test/nvr", "", "16 channel NVR, 4 SATA bays") == ("wrong_type", None)
    assert "NVRs and DVRs" in NAS.extraction_hint and "hard drives or SSDs sold on their own" in NAS.extraction_hint


# ---- search wording ----

def test_queries_say_nas_with_bays():
    crit = {"currency": "PKR", "min_bays": {"value": 4, "required": True},
            "drives_included": {"value": "Diskless", "required": True}}
    items = query_planner.spec_items(NAS, crit)
    qs = query_planner.fallback_queries(NAS, items, 1, crit)
    assert qs[0].startswith("NAS 4 bay") and "Diskless" in qs[0] and "Pakistan" not in qs[0]
    assert "NVRs or DVRs" in query_planner._prompt(NAS, items, crit, 1, [])


# ---- a whole search through the API ----

def test_a_nas_search_runs_end_to_end():
    client = TestClient(app)
    devices = {d["key"]: d for d in client.get("/api/devices").json()}
    assert devices["nas"]["enabled"] and devices["nas"]["label"] == "NAS"

    sid = client.post("/api/searches", json={"device_type": "nas", "criteria": {
        "currency": "PKR", "drives_included": {"value": "Diskless", "required": True}}}).json()["id"]
    products = client.get(f"/api/searches/{sid}/results").json()["products"]
    exact = [p for p in products if not p.get("near_miss")]
    assert exact and all(p["drives_included"] == "Diskless" and p["badges"] == ["Diskless"] for p in exact)

    rows = list(csv.reader(io.StringIO(client.get(f"/api/searches/{sid}/export.csv").text.lstrip("﻿"))))
    assert {"bays", "drives_included", "network_speed", "raid_levels", "brand"} <= set(rows[0])
    assert client.get("/api/searches").json()[0]["specs"] == "Diskless"
