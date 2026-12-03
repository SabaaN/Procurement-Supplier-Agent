"""Readable names: past searches get a title, CSV downloads get a file name a person can read."""
import re

from fastapi.testclient import TestClient

from app.main import app, spec_summary


def test_spec_summary():
    crit = {"min_megapixels": {"value": 5.0, "required": True}, "min_fps": {"value": 30, "required": True},
            "interface": {"value": ["GigE", "USB3"]}, "budget_max": 150000, "currency": "PKR"}
    assert spec_summary("camera", crit) == "5 MP, 30 fps, GigE / USB3"
    assert spec_summary("camera", {}) == ""
    assert spec_summary("nvr", {"min_channels": {"value": 16}, "min_poe_ports": {"value": 16}, "onvif": {"value": True},
                                "raid": {"value": True}, "min_hdd_bays": {"value": 2}}) == "16 CH, PoE ports 16, HDD bays 2 +2 more"
    assert spec_summary("no_such_device", {"x": {"value": 1}}) == ""


def test_past_searches_have_a_title_not_a_hash():
    client = TestClient(app)
    client.post("/api/searches", json={"device_type": "nvr", "criteria": {"min_channels": {"value": 16}}})
    item = client.get("/api/searches").json()[0]
    assert item["device_label"] == "NVR" and item["specs"] == "16 CH"


def test_csv_is_named_after_the_device_and_day():
    client = TestClient(app)
    sid = client.post("/api/searches", json={"device_type": "camera", "criteria": {}}).json()["id"]
    header = client.get(f"/api/searches/{sid}/export.csv").headers["content-disposition"]
    assert re.fullmatch(r'attachment; filename="Camera results \d{1,2} [A-Z][a-z]{2} \d{4}\.csv"', header), header
    assert sid[:8] not in header
