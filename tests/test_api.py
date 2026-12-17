import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from meteor_auto.api import create_app
from meteor_auto.runner import capture
from meteor_auto.scheduler import Conflict, Queue


@pytest.fixture
def client(cfg, monkeypatch, now):
    cfg.satdump.path = sys.executable
    monkeypatch.setattr("meteor_auto.api.utc_now", lambda: now)
    monkeypatch.setattr("meteor_auto.scheduler.utc_now", lambda: now)
    # No lifespan here: this client deliberately tests the persistent queue at rest.
    return TestClient(create_app(cfg), base_url="http://127.0.0.1", headers={"X-Meteor": "1"})


def test_forecast_reservation_and_cancellation(client, cfg):
    station = client.get("/api/station").json()
    assert "path" not in station["radio"]
    plan = client.post("/api/forecast", json=station["plan"]).json()
    p = plan["passes"][0]
    choice = {"forecast": plan["id"], "pass_id": p["id"]}
    preview = client.post("/api/preview", json=choice).json()
    assert "satdump" in preview["command"] and "<output>" in preview["command"]
    assert client.get("/api/jobs").json() == []
    job = client.post("/api/captures", json=choice)
    assert job.status_code == 201
    assert client.post("/api/captures", json=choice).status_code == 409
    key = job.json()["id"]
    assert Queue(cfg).list()[0]["id"] == key
    assert client.delete("/api/jobs/" + key).status_code == 200
    assert client.delete("/api/jobs/" + key).status_code == 409
    assert client.get("/api/jobs").json()[0]["status"] == "cancelled"


def test_untrusted_requests_and_invalid_input(client, cfg):
    assert client.get("/api/station", headers={"Host": "other.site"}).status_code == 400
    for headers in ({"X-Meteor": ""}, {"Origin": "http://bad.invalid"}):
        assert client.post("/api/forecast", headers=headers, json={}).status_code == 403
    assert client.post("/api/forecast", json={"lookahead": 300}).status_code == 422
    assert client.post("/api/forecast", json={"satdump": {"path": "foo"}}).status_code == 422
    forged = {"forecast": "made-up", "pass_id": "missing"}
    assert client.post("/api/captures", json=forged).status_code == 409
    assert client.post("/api/captures", json={**forged, "command": "bad"}).status_code == 422
    assert (
        client.post(
            "/api/decodes", json={"recording": "../secret", "pipeline": "noaa_apt", "noaa": 19}
        ).status_code
        == 422
    )
    cfg.satdump.path = "nonexistent-executable"
    assert not client.get("/api/station").json()["ready"]


def test_expired_forecast(client, monkeypatch, now):
    result = client.post("/api/forecast", json={}).json()
    monkeypatch.setattr("meteor_auto.api.utc_now", lambda: now + timedelta(minutes=11))
    choice = {"forecast": result["id"], "pass_id": result["passes"][0]["id"]}
    assert client.post("/api/captures", json=choice).status_code == 409


def test_allowlisted_downloads(client, cfg):
    cfg.paths.recordings.mkdir()
    (cfg.paths.recordings / "capture.cadu").write_bytes(bytes(1024))
    recording = client.get("/api/recordings").json()[0]
    request = {"recording": recording["id"], "pipeline": "meteor_m2-x_lrpt"}
    response = client.post("/api/decodes", json=request)
    assert response.status_code == 201
    assert client.post("/api/decodes", json=request).status_code == 409
    key = response.json()["id"]
    base = "/api/jobs/" + key + "/file"
    folder = cfg.paths.outputs / key / "nested"
    folder.mkdir(parents=True)
    (folder / "test.png").write_bytes(b"data")
    assert client.get(base + "s").json()[0]["image"]
    assert client.get(base, params={"name": "nested/test.png"}).content == b"data"
    for name in ["../secret", "request.json", "nested/../nested/test.png"]:
        assert client.get(base, params={"name": name}).status_code == 404


def test_atomic_reservations_and_late_start(cfg, now, passes, monkeypatch):
    monkeypatch.setattr("meteor_auto.scheduler.utc_now", lambda: now)
    work = capture(cfg, passes[0], cfg.qth)
    queue = Queue(cfg)

    def attempt(_):
        try:
            return queue.reserve(work)
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=5) as pool:
        keys = list(filter(None, pool.map(attempt, range(5))))
    assert len(keys) == 1
    assert not queue.claim("capture", work.start - timedelta(seconds=1))
    assert queue.claim("capture", work.aos)[0] == keys[0]
    assert not queue.claim("capture", work.aos)
    queue.finish(keys[0], "failed", "test")
    queue.reserve(capture(cfg, passes[1], cfg.qth))
    assert not queue.claim("capture", passes[1].los)
    assert queue.list()[0]["status"] == "missed"


def test_replenish_respects_cancellation(cfg, passes, monkeypatch):
    start = passes[0].aos - timedelta(minutes=15)
    monkeypatch.setattr("meteor_auto.scheduler.utc_now", lambda: start)
    queue = Queue(cfg)
    queue.replenish(start)
    assert len(queue.list()) == 1
    queue.cancel(queue.list()[0]["id"])
    queue.replenish(start + timedelta(minutes=5))
    assert [j["status"] for j in queue.list()] == ["cancelled"]


def test_failed_automatic_receptions_try_alternate_once(cfg, now, passes, monkeypatch):
    monkeypatch.setattr("meteor_auto.scheduler.utc_now", lambda: now)
    queue = Queue(cfg)
    sequence = []
    for index in [0, 1, 3, 3]:
        work = queue.auto_work(passes[index])
        sequence.append(work.frequency)
        key = queue.reserve(work)
        queue.finish(key, "failed", "No lock")
    assert sequence == [137900000, 137900000, 137100000, 137900000]
