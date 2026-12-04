"""The power supply device: criteria, reading pages, its checks, search wording, and a full search."""
import csv
import io

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.devices import get_device
from app.devices.power_supply import (POWER_SUPPLY_CHECKS, PowerSupplyCriteria, PowerSupplyExtraction, amps,
                                      input_range, max_temp, normalize_power_supply, percent, title_volts, volts,
                                      watts)
from app.graph import nodes
from app.graph.checks import check_product
from app.main import app
from app.services import extractor, query_planner

from .test_extraction import FakeLLM

real_extract_page = extractor.extract_page  # captured before the autouse fakes replace it
PSU = get_device("power_supply")


def unit(**kw):
    base = dict(title="psu", source_url="https://s.test/p", price=9000, currency="PKR", output_voltage_v=24.0,
                output_current_a=10.0, output_power_w=240.0, input_type="Single-phase AC", input_min_v=85.0,
                input_max_v=264.0, mounting="DIN rail", efficiency_pct=93.0, ip_rating=20, max_temp_c=70.0,
                certifications=["CE", "UL", "RoHS"], pfc=True, dc_ok=True, fanless=True)
    return {**base, **kw}


def check(criteria, product, **kw):
    return check_product(criteria, product, checks=PSU.checks, units=PSU.units, **kw)


# ---- criteria and form ----

def test_form_fields_map_to_criteria():
    fields = {f.name for f in PSU.fields}
    assert fields <= set(PowerSupplyCriteria.model_fields) and set(POWER_SUPPLY_CHECKS) <= fields


def test_brand_is_not_a_requirement():
    assert "brand" not in PowerSupplyCriteria.model_fields and "brand" not in {f.name for f in PSU.fields}


def test_criteria_validate():
    c = PowerSupplyCriteria.model_validate({"output_voltage": {"value": 24, "required": True},
                                            "mounting": {"value": "DIN rail"}})
    assert c.output_voltage.value == 24 and c.mounting.value == "DIN rail"
    with pytest.raises(ValidationError):
        PowerSupplyCriteria.model_validate({"mounting": {"value": "Magnetic"}})


# ---- reading what pages write ----

@pytest.mark.parametrize("text, v", [("24 V DC", 24), ("24VDC (adj. 21.6-28.8 V)", 24), ("+12V", 12),
                                     ("DC 48V output", 48), ("adjustable", None)])
def test_output_voltage(text, v):
    assert volts(text) == v


@pytest.mark.parametrize("title, v", [("AC 220V to DC 24V power supply", 24), ("24VDC 10A DIN rail", 24),
                                      ("85-264VAC input 24V output", 24), ("230VAC to 24V", 24),
                                      ("12V 24V dual output", None)])
def test_voltage_from_a_title(title, v):
    assert title_volts(title) == v


@pytest.mark.parametrize("text, a", [("10 A", 10), ("500 mA", 0.5), ("20 Amps", 20)])
def test_current(text, a):
    assert amps(text) == a


@pytest.mark.parametrize("text, w", [("240 W", 240), ("1.2 kW", 1200), ("480W", 480)])
def test_power(text, w):
    assert watts(text) == w


@pytest.mark.parametrize("text, want", [
    ("85-264 VAC, 120-370 VDC", ("Single-phase AC", 85, 264)), ("100~240VAC", ("Single-phase AC", 100, 240)),
    ("AC 90-264V", ("Single-phase AC", 90, 264)), ("230 VAC", ("Single-phase AC", 230, 230)),
    ("3 x 340-575 VAC", ("Three-phase AC", 340, 575)), ("3-phase 380-480 VAC", ("Three-phase AC", 380, 480)),
    ("18-36 VDC", ("DC input", 18, 36)), ("9-36V DC", ("DC input", 9, 36)), ("", (None, None, None)),
])
def test_input(text, want):
    assert input_range(text) == want


@pytest.mark.parametrize("text, t", [("-25 to +70 °C (derating above 55 °C)", 70), ("-30℃~+70℃", 70),
                                     ("25-70 °C", 70), ("-40...+60°C", 60), ("0 to 50 degrees C", 50)])
def test_hottest_ambient(text, t):
    assert max_temp(text) == t


def test_efficiency():
    assert percent("up to 93.5%") == 93.5 and percent("high") is None


def test_two_of_volts_amps_watts_give_the_third():
    out, _ = normalize_power_supply({"output_voltage": "24 V", "output_current": "10 A"})
    assert out["output_power_w"] == 240
    out, _ = normalize_power_supply({"output_voltage": "24 V", "output_power": "120 W"})
    assert out["output_current_a"] == 5


def test_a_typical_din_rail_unit():
    out, flags = normalize_power_supply({
        "title": "Mean Well HDR-60-24 24V 2.5A DIN Rail Power Supply", "input_voltage": "85-264VAC",
        "certifications": ["CE", "cUL", "CB", "RoHS compliant"], "cooling": "Free air convection"})
    assert (out["output_voltage_v"], out["output_current_a"], out["output_power_w"]) == (24, 2.5, 60)
    assert (out["mounting"], out["fanless"], out["brand"]) == ("DIN rail", True, "Mean Well")
    assert out["certifications"] == ["CE", "UL", "CB", "RoHS"] and flags == []


@pytest.mark.parametrize("text, want", [("Fan cooled", False), ("forced air", False), ("convection", True), ("", None)])
def test_cooling(text, want):
    assert normalize_power_supply({"cooling": text})[0]["fanless"] is want


def test_unreadable_values_are_flagged_not_guessed():
    out, flags = normalize_power_supply({"output_voltage": "adjustable", "input_voltage": "universal"})
    assert out["output_voltage_v"] is None and out["input_min_v"] is None and len(flags) == 2


def test_null_lists_from_the_model_are_accepted():
    raw = PowerSupplyExtraction(is_product_page=False, is_listing_page=True, certifications=None)
    assert normalize_power_supply(raw.model_dump())[0]["certifications"] == []


# ---- the power supply's checks ----

def test_output_voltage_must_match():
    c = {"output_voltage": {"value": 24, "required": True}}
    assert check(c, unit())["met"] == ["Output voltage"]
    assert check(c, unit(output_voltage_v=12.0))["dropped_for"] == ["Output voltage: does not meet requirement"]


def test_your_input_voltage_must_be_in_its_range():
    c = {"mains_voltage": {"value": 400, "required": True}}
    assert check(c, unit(input_type="Three-phase AC", input_min_v=340.0, input_max_v=575.0))["met"] == ["Input voltage"]
    assert check(c, unit())["dropped_for"] == ["Input voltage: does not meet requirement"]


def test_minimums_and_certifications():
    c = {"min_current": {"value": 10, "required": True}, "min_max_temp": {"value": 60, "required": True},
         "certifications": {"value": ["CE", "UL"], "required": True}}
    assert check(c, unit())["met"] == ["Output current", "Max ambient temperature", "Certifications"]
    assert len(check(c, unit(output_current_a=5.0, certifications=["CE"]))["dropped_for"]) == 2


def test_flexible_current():
    c = {"min_current": {"value": 10, "flexible": True}}
    assert check(c, unit(output_current_a=8.5), tolerance=0.2)["close_notes"] == ["Output current: 8.5 A, close to your 10 A"]


def test_filter_uses_the_power_supply_checks():
    c = {"mounting": {"value": "DIN rail", "required": True}, "budget_min": None, "budget_max": None}
    out = nodes.filter_products({"device_type": "power_supply", "criteria": c,
                                 "products": [unit(title="din"), unit(title="box", mounting="Enclosed / panel")]})
    assert [p["title"] for p in out["candidates"]] == ["din"]


# ---- reading pages ----

def test_chargers_and_bench_supplies_are_the_wrong_kind(monkeypatch):
    llm = FakeLLM([PowerSupplyExtraction(is_product_page=True, is_right_device_type=False, title="Lab bench PSU")])
    monkeypatch.setattr(extractor, "_llm", lambda *a: llm)
    assert real_extract_page("power_supply", "https://s.test/b", "", "30V 5A lab power supply") == ("wrong_type", None)


def test_a_power_supply_page_becomes_a_product(monkeypatch):
    raw = PowerSupplyExtraction(is_product_page=True, is_right_device_type=True, title="Phoenix QUINT4-PS/1AC/24DC/10",
                                brand="Phoenix Contact", output_voltage="24 V DC", output_current="10 A",
                                input_voltage="100-240 V AC (-15%/+10%), 110-250 V DC", mounting="DIN rail TS 35",
                                efficiency="94.5 %", ip_rating="IP20", operating_temperature="-25 °C ... 70 °C",
                                certifications=["UL 61010", "CE"], pfc=True, dc_ok=True, cooling="convection",
                                price=60000, currency="PKR")
    monkeypatch.setattr(extractor, "_llm", lambda *a: FakeLLM([raw]))
    kind, p = real_extract_page("power_supply", "https://s.test/quint", "", "Phoenix Contact power supply 24 V 10 A")
    assert kind == "product"
    assert (p["output_voltage_v"], p["output_current_a"], p["output_power_w"]) == (24, 10, 240)
    assert (p["input_type"], p["input_min_v"], p["input_max_v"]) == ("Single-phase AC", 100, 240)
    assert (p["mounting"], p["efficiency_pct"], p["ip_rating"], p["max_temp_c"]) == ("DIN rail", 94.5, 20, 70)
    assert (p["certifications"], p["pfc"], p["dc_ok"], p["fanless"], p["brand"]) == (
        ["CE", "UL"], True, True, True, "Phoenix Contact")


# ---- search wording ----

def test_queries_say_power_supply_with_volts_and_amps():
    crit = {"currency": "PKR", "output_voltage": {"value": 24, "required": True},
            "min_current": {"value": 10, "required": True}, "mounting": {"value": "DIN rail", "required": True}}
    items = query_planner.spec_items(PSU, crit)
    qs = query_planner.fallback_queries(PSU, items, 1, crit)
    assert qs[0] == "industrial power supply 24 V 10 A DIN rail price in Pakistan"
    assert "bench / lab power supplies" in query_planner._prompt(PSU, items, crit, 1, [])


# ---- a whole search through the API ----

def test_a_power_supply_search_runs_end_to_end():
    client = TestClient(app)
    devices = {d["key"]: d for d in client.get("/api/devices").json()}
    assert devices["power_supply"]["enabled"] and devices["power_supply"]["label"] == "Power supply"

    sid = client.post("/api/searches", json={"device_type": "power_supply", "criteria": {
        "currency": "PKR", "output_voltage": {"value": 24, "required": True},
        "mains_voltage": {"value": 230, "required": True}}}).json()["id"]
    products = client.get(f"/api/searches/{sid}/results").json()["products"]
    assert products and all(p["output_voltage_v"] == 24 and p["input_min_v"] <= 230 <= p["input_max_v"]
                            for p in products)

    rows = list(csv.reader(io.StringIO(client.get(f"/api/searches/{sid}/export.csv").text.lstrip("﻿"))))
    assert {"output_voltage_v", "output_current_a", "output_power_w", "input_min_v", "mounting", "brand"} <= set(rows[0])
    history = client.get("/api/searches").json()[0]
    assert history["device_label"] == "Power supply" and history["specs"] == "24 V, 230 V"
