"""The NVR device: criteria, reading pages, its checks, search wording, and a full search."""
import csv
import io

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.devices import get_device
from app.devices.nvr import (NVR_CHECKS, NvrCriteria, NvrExtraction, alarm_io, bandwidth_mbps, channels, hdd,
                             hdmi_4k, normalize_nvr, poe_ports, resolution_mp)
from app.graph import nodes
from app.graph.checks import check_product
from app.main import app
from app.services import extractor, query_planner

from .test_extraction import FakeLLM

real_extract_page = extractor.extract_page  # captured before the autouse fakes replace it
NVR = get_device("nvr")


def recorder(**kw):
    base = dict(title="nvr", source_url="https://s.test/p", price=40000, currency="PKR", channels=16,
                max_resolution_mp=8.0, bandwidth_mbps=160.0, poe_ports=16, hdd_bays=2, max_hdd_tb=10.0,
                compression=["H.265+", "H.265", "H.264"], hdmi_4k=True, raid=False, onvif=True,
                smart_features=["People & vehicle detection"], alarm_io=True)
    return {**base, **kw}


def check(criteria, product, **kw):
    return check_product(criteria, product, checks=NVR.checks, units=NVR.units, **kw)


# ---- criteria and form ----

def test_form_fields_map_to_criteria():
    fields = {f.name for f in NVR.fields}
    assert fields <= set(NvrCriteria.model_fields) and set(NVR_CHECKS) <= fields


def test_brand_is_not_a_requirement():
    assert "brand" not in NvrCriteria.model_fields and "brand" not in {f.name for f in NVR.fields}


def test_criteria_validate():
    c = NvrCriteria.model_validate({"min_channels": {"value": 16, "required": True},
                                    "compression": {"value": ["H.265+"]}, "onvif": {"value": True}})
    assert c.min_channels.value == 16 and c.onvif.value is True
    with pytest.raises(ValidationError):
        NvrCriteria.model_validate({"compression": {"value": ["MJPEG"]}})


# ---- reading what pages write ----

@pytest.mark.parametrize("text, n", [("16CH", 16), ("16-channel", 16), ("up to 32 IP cameras", 32), ("8", 8),
                                     ("8 Channel PoE NVR", 8), ("lots", None)])
def test_channels(text, n):
    assert channels(text) == n


@pytest.mark.parametrize("text, mp", [("up to 12MP", 12), ("8MP / 4K", 8), ("4K", 8), ("32 megapixel", 32),
                                      ("8K", 32), ("1080p", None)])
def test_camera_resolution(text, mp):
    assert resolution_mp(text) == mp


@pytest.mark.parametrize("text, mbps", [("160 Mbps", 160), ("1.5 Gbps", 1500), ("256Mbps incoming", 256)])
def test_bandwidth(text, mbps):
    assert bandwidth_mbps(text) == mbps


@pytest.mark.parametrize("text, model, n", [
    ("16 PoE ports", None, 16), ("8 x PoE", None, 8), ("16 independent PoE network interfaces", None, 16),
    ("PoE: 8 ports", None, 8), ("no PoE", None, 0), ("none", None, 0),
    (None, "DS-7616NI-Q2/16P", 16), (None, "NVR4216-16P-4KS2", 16),  # Hikvision / Dahua model codes
    (None, "DS-7608NI-K2", None), ("8 PoE", "DS-7616NI-Q2/16P", 8),  # the page wins over the code
])
def test_poe_ports(text, model, n):
    assert poe_ports(text, model) == n


@pytest.mark.parametrize("text, bays, tb", [
    ("2 SATA, up to 10 TB each", 2, 10), ("4 SATA interfaces, up to 16TB capacity for each HDD", 4, 16),
    ("up to 20 TB total, 2 HDD", 2, 10), ("1 SATA up to 6TB", 1, 6), ("HDD: 2 x SATA", 2, None),
])
def test_disks(text, bays, tb):
    assert hdd(text) == (bays, tb)


@pytest.mark.parametrize("text, want", [("16/4", True), ("4 in, 1 out", True), ("none", False), ("0/0", False),
                                        ("", None)])
def test_alarm_io(text, want):
    assert alarm_io(text) is want


@pytest.mark.parametrize("text, want", [("HDMI up to 4K, VGA", True), ("1 HDMI (1080p), 1 VGA", False), ("", None)])
def test_4k_output(text, want):
    assert hdmi_4k(text) is want


def test_codecs_and_features():
    out, flags = normalize_nvr({"compression": ["Smart H.265+", "H.264+"],
                                "smart_features": ["Line crossing, intrusion", "AcuSense human and vehicle",
                                                   "Face picture comparison", "LPR"]})
    assert out["compression"] == ["H.265+", "H.265", "H.264+", "H.264"]  # a "+" codec includes the plain one
    assert out["smart_features"] == ["Face recognition", "ANPR / number plates", "Perimeter protection",
                                     "People & vehicle detection"]
    assert flags == []


def test_title_fills_gaps_and_names_the_brand():
    out, _ = normalize_nvr({"title": "Hikvision DS-7616NI-Q2/16P 16CH 4K PoE NVR"})
    assert (out["channels"], out["poe_ports"], out["max_resolution_mp"], out["brand"]) == (16, 16, 8.0, "Hikvision")


def test_unreadable_values_are_flagged_not_guessed():
    out, flags = normalize_nvr({"channels": "many", "poe_ports": "lots"})
    assert out["channels"] is None and out["poe_ports"] is None and len(flags) == 2


def test_null_lists_from_the_model_are_accepted():
    raw = NvrExtraction(is_product_page=False, is_listing_page=True, compression=None, smart_features=None)
    out, _ = normalize_nvr(raw.model_dump())
    assert out["compression"] == [] and out["smart_features"] == []


# ---- the NVR's checks ----

def test_counts_are_minimums():
    c = {"min_channels": {"value": 16, "required": True}, "min_poe_ports": {"value": 8, "required": True},
         "min_hdd_tb": {"value": 8, "required": True}}
    assert check(c, recorder())["met"] == ["Channels", "PoE ports", "Max capacity per HDD"]
    assert len(check(c, recorder(channels=8, poe_ports=0))["dropped_for"]) == 2


def test_flexible_channel_count():
    c = {"min_channels": {"value": 16, "flexible": True}}
    assert check(c, recorder(channels=14), tolerance=0.2)["close_notes"] == ["Channels: 14 CH, close to your 16 CH"]


def test_codecs_and_features_need_all_ticked():
    c = {"compression": {"value": ["H.265+", "H.264"], "required": True},
         "smart_features": {"value": ["Face recognition"], "required": True}}
    result = check(c, recorder())
    assert result["met"] == ["Video compression"] and result["dropped_for"] == [
        "Smart features: does not meet requirement"]


def test_yes_no_features():
    c = {"onvif": {"value": True, "required": True}, "raid": {"value": True, "required": True}}
    assert check(c, recorder(raid=True))["met"] == ["RAID", "ONVIF"]
    assert check(c, recorder())["dropped_for"] == ["RAID: does not meet requirement"]


def test_filter_uses_the_nvr_checks():
    c = {"min_poe_ports": {"value": 8, "required": True}, "budget_min": None, "budget_max": None}
    out = nodes.filter_products({"device_type": "nvr", "criteria": c,
                                 "products": [recorder(title="poe"), recorder(title="no poe", poe_ports=0)]})
    assert [p["title"] for p in out["candidates"]] == ["poe"]


# ---- reading pages ----

def test_dvrs_and_kits_are_the_wrong_kind(monkeypatch):
    llm = FakeLLM([NvrExtraction(is_product_page=True, is_right_device_type=False, title="8CH DVR kit")])
    monkeypatch.setattr(extractor, "_llm", lambda *a: llm)
    assert real_extract_page("nvr", "https://s.test/kit", "", "8 channel DVR with 4 cameras") == ("wrong_type", None)


def test_an_nvr_page_becomes_a_product(monkeypatch):
    raw = NvrExtraction(is_product_page=True, is_right_device_type=True, title="Hikvision DS-7616NI-Q2/16P",
                        part_number="DS-7616NI-Q2/16P", brand="Hikvision", channels="16-ch",
                        max_resolution="Up to 8 MP", incoming_bandwidth="160 Mbps", poe_ports=None,
                        hdd="2 SATA interfaces, up to 10 TB capacity for each HDD",
                        compression=["H.265+", "H.265", "H.264+", "H.264"], video_output="HDMI up to 4K",
                        raid=False, onvif=True, smart_features=None, alarm_io="4/1", price=52000, currency="PKR")
    monkeypatch.setattr(extractor, "_llm", lambda *a: FakeLLM([raw]))
    kind, p = real_extract_page("nvr", "https://s.test/7616", "", "Hikvision DS-7616NI-Q2/16P 16 channel NVR PoE")
    assert kind == "product"
    assert (p["channels"], p["max_resolution_mp"], p["bandwidth_mbps"], p["poe_ports"]) == (16, 8, 160, 16)
    assert (p["hdd_bays"], p["max_hdd_tb"], p["hdmi_4k"], p["onvif"], p["alarm_io"], p["brand"]) == (
        2, 10, True, True, True, "Hikvision")


# ---- search wording ----

def test_queries_say_nvr_with_counts():
    crit = {"currency": "PKR", "min_channels": {"value": 16, "required": True},
            "min_poe_ports": {"value": 16, "required": True}, "onvif": {"value": True, "required": False}}
    items = query_planner.spec_items(NVR, crit)
    qs = query_planner.fallback_queries(NVR, items, 1, crit)
    assert qs[0] == "NVR 16 CH 16 PoE price in Pakistan"
    prompt = query_planner._prompt(NVR, items, crit, 1, [])
    assert "analog DVRs" in prompt and "PoE ports: at least 16" in prompt


# ---- a whole search through the API ----

def test_an_nvr_search_runs_end_to_end():
    client = TestClient(app)
    devices = {d["key"]: d for d in client.get("/api/devices").json()}
    assert devices["nvr"]["enabled"] and devices["nvr"]["label"] == "NVR"

    sid = client.post("/api/searches", json={"device_type": "nvr", "criteria": {
        "currency": "PKR", "onvif": {"value": True, "required": True},
        "min_channels": {"value": 16, "required": True}}}).json()["id"]
    products = client.get(f"/api/searches/{sid}/results").json()["products"]
    assert products and all(p["onvif"] and p["channels"] >= 16 for p in products)

    rows = list(csv.reader(io.StringIO(client.get(f"/api/searches/{sid}/export.csv").text.lstrip("﻿"))))
    assert {"channels", "poe_ports", "hdd_bays", "max_hdd_tb", "compression", "onvif", "brand"} <= set(rows[0])
