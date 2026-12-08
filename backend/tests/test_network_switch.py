"""The network switch device: criteria, reading pages, its checks, search wording, and a full search."""
import csv
import io

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.devices import get_device
from app.devices.network_switch import (SWITCH_CHECKS, SwitchCriteria, SwitchExtraction, normalize_switch, poe_watts,
                                        ports, sfp, speed)
from app.graph import nodes
from app.graph.checks import check_product
from app.main import app
from app.services import extractor, query_planner

from .test_extraction import FakeLLM

real_extract_page = extractor.extract_page  # captured before the autouse fakes replace it
SWITCH = get_device("network_switch")


def switch(**kw):
    base = dict(title="switch", source_url="https://s.test/p", price=15000, currency="PKR", ports=16,
                port_speed="Gigabit (1 Gbps)", poe_ports=16, poe_budget_w=250.0, sfp_ports=2,
                management="Smart / web-managed", mounting="Rack (19 inch)", industrial=False, dual_power=False,
                ring=False)
    return {**base, **kw}


def check(criteria, product, **kw):
    return check_product(criteria, product, checks=SWITCH.checks, units=SWITCH.units, **kw)


# ---- criteria and form ----

def test_form_fields_map_to_criteria():
    fields = {f.name for f in SWITCH.fields}
    assert fields <= set(SwitchCriteria.model_fields) and set(SWITCH_CHECKS) <= fields


def test_brand_is_not_a_requirement():
    assert "brand" not in SwitchCriteria.model_fields and "brand" not in {f.name for f in SWITCH.fields}


def test_criteria_validate():
    c = SwitchCriteria.model_validate({"min_poe_ports": {"value": 8, "required": True},
                                       "port_speed": {"value": "Gigabit (1 Gbps)"}})
    assert c.min_poe_ports.value == 8
    with pytest.raises(ValidationError):
        SwitchCriteria.model_validate({"management": {"value": "Fully magic"}})


# ---- reading what pages write ----

@pytest.mark.parametrize("text, n", [("24 x 10/100/1000Base-T", 24), ("24-Port Gigabit", 24), ("16 PoE + 2 uplink", 18),
                                     ("8 x RJ45", 8), ("5", 5), ("many", None)])
def test_ports(text, n):
    assert ports(text) == n


@pytest.mark.parametrize("text, want", [
    ("10/100/1000 Mbps", "Gigabit (1 Gbps)"), ("Gigabit", "Gigabit (1 Gbps)"), ("10/100 Mbps", "Fast Ethernet (100 Mbps)"),
    ("Fast Ethernet", "Fast Ethernet (100 Mbps)"), ("2.5G", "2.5 Gigabit"), ("10GbE", "10 Gigabit"),
    ("10/100/1000 with 10G SFP+ uplink", "Gigabit (1 Gbps)"),  # a 10G fibre uplink isn't the RJ45 speed
    ("4 x 10G SFP+, 24 x 10/100/1000", "Gigabit (1 Gbps)"),
])
def test_speed(text, want):
    assert speed(text) == want


@pytest.mark.parametrize("text, n", [("4 x 1G SFP", 4), ("2 combo SFP", 2), ("none", 0), ("2 x 10G SFP+", 2),
                                     ("2 Gigabit SFP ports", 2)])
def test_fibre_ports(text, n):
    assert sfp(text) == n


def test_poe_budget():
    assert poe_watts("PoE budget: 370W total") == 370 and poe_watts("none") is None


@pytest.mark.parametrize("text, want", [
    ("unmanaged", "Unmanaged"), ("plug and play", "Unmanaged"), ("web smart", "Smart / web-managed"),
    ("easy smart", "Smart / web-managed"), ("Layer 2 managed", "Managed (L2)"), ("L2+ managed", "Managed (L2)"),
    ("Layer 3 managed", "Managed (L3)"),
])
def test_management(text, want):
    assert normalize_switch({"management": text})[0]["management"] == want


@pytest.mark.parametrize("text, want", [("DIN-rail", "DIN rail"), ("19-inch rack", "Rack (19 inch)"),
                                        ("desktop / wall mount", "Desktop / wall")])
def test_mounting(text, want):
    assert normalize_switch({"mounting": text})[0]["mounting"] == want


def test_a_poe_switch_title():
    out, flags = normalize_switch({"title": "Hikvision DS-3E0318P-E/M 16-Port Fast Ethernet Unmanaged PoE Switch",
                                   "sfp_ports": "1 Gigabit SFP", "poe_budget": "230 W"})
    assert (out["ports"], out["poe_ports"], out["port_speed"], out["management"]) == (
        16, 16, "Fast Ethernet (100 Mbps)", "Unmanaged")
    assert (out["sfp_ports"], out["poe_budget_w"], out["brand"], out["mounting"]) == (1, 230, "Hikvision", None)
    assert flags == []


def test_an_industrial_din_rail_switch():
    out, _ = normalize_switch({"title": "MOXA EDS-208A 8-port unmanaged Ethernet switch",
                               "operating_temperature": "-40 to 75°C", "mounting": "DIN-rail", "dual_power": True})
    assert (out["ports"], out["mounting"], out["industrial"], out["dual_power"], out["brand"]) == (
        8, "DIN rail", True, True, "Moxa")


def test_no_poe_and_office_temperature():
    out, _ = normalize_switch({"poe_ports": "none", "operating_temperature": "0 to 40 °C"})
    assert out["poe_ports"] == 0 and out["industrial"] is False


# ---- the switch's checks ----

def test_speed_and_management_accept_better():
    c = {"port_speed": {"value": "Gigabit (1 Gbps)", "required": True},
         "management": {"value": "Smart / web-managed", "required": True}}
    assert check(c, switch(port_speed="10 Gigabit", management="Managed (L3)"))["met"] == ["Port speed", "Management"]
    assert len(check(c, switch(port_speed="Fast Ethernet (100 Mbps)", management="Unmanaged"))["dropped_for"]) == 2


def test_counts_are_minimums():
    c = {"min_poe_ports": {"value": 8, "required": True}, "min_poe_budget": {"value": 120, "required": True},
         "min_sfp_ports": {"value": 2, "required": True}}
    assert check(c, switch())["met"] == ["PoE ports", "PoE budget", "SFP (fibre) ports"]
    assert len(check(c, switch(poe_ports=0, sfp_ports=0))["dropped_for"]) == 2


def test_flexible_port_count():
    c = {"min_ports": {"value": 16, "flexible": True}}
    assert check(c, switch(ports=14), tolerance=0.2)["close_notes"] == ["Ethernet ports: 14, close to your 16"]


def test_filter_uses_the_switch_checks():
    c = {"industrial": {"value": True, "required": True}, "budget_min": None, "budget_max": None}
    out = nodes.filter_products({"device_type": "network_switch", "criteria": c,
                                 "products": [switch(title="office"), switch(title="din", industrial=True)]})
    assert [p["title"] for p in out["candidates"]] == ["din"]


# ---- reading pages ----

def test_routers_are_the_wrong_kind(monkeypatch):
    llm = FakeLLM([SwitchExtraction(is_product_page=True, is_right_device_type=False, title="4G router")])
    monkeypatch.setattr(extractor, "_llm", lambda *a: llm)
    assert real_extract_page("network_switch", "https://s.test/r", "", "4G LTE router with 4 ports") == ("wrong_type", None)


def test_a_switch_page_becomes_a_product(monkeypatch):
    raw = SwitchExtraction(is_product_page=True, is_right_device_type=True, title="TP-Link TL-SG1218MP",
                           brand="TP-Link", ethernet_ports="16 x 10/100/1000 PoE+ ports, 2 x Gigabit RJ45",
                           port_speed="10/100/1000 Mbps", poe_ports="16 PoE+", poe_budget="250 W",
                           sfp_ports="2 combo SFP", management="unmanaged", mounting="19-inch rack mount",
                           operating_temperature="0–40 °C", price=38000, currency="PKR")
    monkeypatch.setattr(extractor, "_llm", lambda *a: FakeLLM([raw]))
    kind, p = real_extract_page("network_switch", "https://s.test/sg1218", "", "TP-Link 16 port PoE switch")
    assert kind == "product"
    assert (p["ports"], p["poe_ports"], p["poe_budget_w"], p["sfp_ports"]) == (18, 16, 250, 2)
    assert (p["port_speed"], p["management"], p["mounting"], p["industrial"], p["brand"]) == (
        "Gigabit (1 Gbps)", "Unmanaged", "Rack (19 inch)", False, "TP-Link")


# ---- search wording ----

def test_queries_say_switch_with_ports_and_poe():
    crit = {"currency": "PKR", "min_ports": {"value": 16, "required": True},
            "min_poe_ports": {"value": 16, "required": True}}
    items = query_planner.spec_items(SWITCH, crit)
    qs = query_planner.fallback_queries(SWITCH, items, 1, crit)
    assert qs[0] == "network switch 16 port 16 PoE price in Pakistan"
    assert "routers, Wi-Fi access points" in query_planner._prompt(SWITCH, items, crit, 1, [])


# ---- a whole search through the API ----

def test_a_switch_search_runs_end_to_end():
    client = TestClient(app)
    devices = {d["key"]: d for d in client.get("/api/devices").json()}
    assert devices["network_switch"]["enabled"] and devices["network_switch"]["label"] == "Network switch"

    sid = client.post("/api/searches", json={"device_type": "network_switch", "criteria": {
        "currency": "PKR", "min_poe_ports": {"value": 8, "required": True}}}).json()["id"]
    products = client.get(f"/api/searches/{sid}/results").json()["products"]
    assert products and all(p["poe_ports"] >= 8 for p in products)

    rows = list(csv.reader(io.StringIO(client.get(f"/api/searches/{sid}/export.csv").text.lstrip("﻿"))))
    assert {"ports", "port_speed", "poe_ports", "poe_budget_w", "sfp_ports", "management", "brand"} <= set(rows[0])
    assert client.get("/api/searches").json()[0]["specs"] == "PoE ports 8"
