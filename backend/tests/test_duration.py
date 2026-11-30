"""How long a search took: from its start to its results, shown under the results and in past searches."""
from fastapi.testclient import TestClient

from app.main import app
from app.services import store


def test_duration_from_start_to_finish():
    assert store._duration("2026-11-27T10:00:00+00:00", "2026-11-27T10:02:14.25+00:00") == 134.2
    assert store._duration("2026-11-27T10:00:00+00:00", None) is None  # still running
    assert store._duration("garbage", "2026-11-27T10:00:00+00:00") is None


def test_results_and_history_carry_it():
    client = TestClient(app)
    sid = client.post("/api/searches", json={"device_type": "camera", "criteria": {}}).json()["id"]
    took = client.get(f"/api/searches/{sid}/results").json()["search"]["duration_seconds"]
    assert took is not None and took >= 0
    history = client.get("/api/searches").json()
    items = history if isinstance(history, list) else history.get("searches", [])
    assert any(s["id"] == sid and s["duration_seconds"] is not None for s in items)
