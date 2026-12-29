"""Synthetic image products and a fake Responses endpoint. No radio or provider required."""

import base64
import io
import json
from unittest.mock import Mock

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, PngImagePlugin

from meteor_auto.api import create_app
from meteor_auto.inspection import local_flags
from meteor_auto.runner import Decode, decode, record_sources, recordings
from meteor_auto.scheduler import Queue


@pytest.fixture
def run(cfg, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    cfg.paths.recordings.mkdir()
    queue = Queue(cfg)
    client = TestClient(create_app(cfg), base_url="http://127.0.0.1", headers={"X-Meteor": "1"})

    def add(name="private-site.cadu", content=b"synthetic", status="decoded"):
        (cfg.paths.recordings / name).write_bytes(content)
        item = next(i for i in recordings(cfg).values() if i["name"] == name)
        work = decode(cfg, Decode(recording=item["id"], pipeline="meteor_m2-x_lrpt"))
        key = queue.reserve(work)
        folder = cfg.paths.outputs / key
        folder.mkdir(parents=True)
        record_sources(cfg, work, folder)
        queue.finish(key, status, "Fixture only")
        return folder

    folder = add()
    info = PngImagePlugin.PngInfo()
    info.add_text("Coordinates", "PRIVATE-LOCATION")
    Image.new("RGB", (1024, 768), "white").save(folder / "PRIVATE-LOCATION.png", pnginfo=info)
    (folder / "satdump.log").write_text(
        "\n".join([f"line {i}" for i in range(20)]) + "\nPRIVATE-LOCATION"
    )
    return client, folder, add


def test_local_triage_preserves_decoder_facts_and_filters_bad_files(run):
    client, folder, _ = run
    original = (folder / "PRIVATE-LOCATION.png").read_bytes()
    Image.linear_gradient("L").save(folder / "clean.png")
    (folder / "bad.jpg").write_bytes(b"not an image")
    (folder / "frames.json").write_text("{")
    result = client.get(f"/api/jobs/{folder.name}/inspection").json()
    assert result["status"] == "decoded" and result["vision_available"] is False
    assert result["total"] == 3 and len(result["log"].splitlines()) == 12
    blank = result["images"][0]
    assert blank["width"] == 1024 and blank["height"] == 768
    assert blank["flags"] == [{"defect": "blank", "region": "whole"}]
    assert next(p for p in result["images"] if p["name"] == "clean.png")["flags"] == []
    assert "error" in next(p for p in result["images"] if p["name"] == "bad.jpg")
    assert result["warnings"]
    assert (folder / "PRIVATE-LOCATION.png").read_bytes() == original
    assert client.get("/api/jobs").json()[0]["status"] == "decoded"


def test_bands_and_clipping_are_local_observations():
    pixels = np.full((120, 30), 255, dtype=np.uint8)
    pixels[:40:2] = 5
    pixels[42:45] = 60
    flags = local_flags(Image.fromarray(pixels))
    assert {"defect": "horizontal bands", "region": "top"} in flags
    assert {"defect": "clipping", "region": "middle"} in flags
    assert {"defect": "blank", "region": "bottom"} in flags


def test_frames_only_and_content_bound_comparison(run):
    client, folder, add = run
    peer = add("copy.cadu", status="frames")
    other = add(content=b"different recording")
    report = {
        "stream.cadu": {
            "aligned": 31,
            "bad_sync": 2,
            "trailing_bytes": 123,
            "channels": [
                {"spacecraft": 13, "vcid": 1, "frames": 31, "duplicates": 1, "discontinuities": 4}
            ],
        }
    }
    (peer / "frames.json").write_text(json.dumps(report))
    url = f"/api/jobs/{peer.name}/inspection"
    result = client.get(url, params={"against": folder.name}).json()
    assert result["images"] == [] and result["status"] == "frames"
    assert result["frames"][0]["channels"][0]["discontinuities"] == 4
    assert [p["id"] for p in result["peers"]] == [folder.name]
    assert client.get(url, params={"against": other.name}).status_code == 409
    assert client.get(url, params={"against": peer.name}).status_code == 409
    assert client.get(url, params={"page": -1}).status_code == 422


def test_opt_in_sends_only_visible_redacted_png_and_fails_closed(run, monkeypatch):
    client, folder, _ = run
    url = f"/api/jobs/{folder.name}"
    selection = {"name": "PRIVATE-LOCATION.png", "mask": [0]}
    result = client.post(url + "/thumbnail", json=selection).json()
    image = Image.open(io.BytesIO(base64.b64decode(result["src"].split(",")[1])))
    assert image.size == (512, 384) and not image.info
    assert image.getpixel((1, 1)) == (128, 128, 128) and image.getpixel((511, 383)) == (
        255,
        255,
        255,
    )
    data = {**selection, "preview_sha256": result["preview_sha256"], "approved": True}
    mock = Mock()
    monkeypatch.setattr("meteor_auto.inspection.httpx.post", mock)
    assert client.post(url + "/vision", json=data).status_code == 503
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-key")
    for bad in (
        {"name": "../bad.png"},
        {"name": "satdump.log"},
        {"mask": [99]},
        {"mask": []},
        {"approved": False},
        {"approved": 1},
        {"extra": "text"},
    ):
        assert client.post(url + "/vision", json=data | bad).status_code in {404, 422}
    assert not mock.called

    def response(kind, status="completed", body=""):
        mock.return_value = httpx.Response(
            200,
            request=httpx.Request("POST", "https://api.openai.com/v1/responses"),
            json={
                "status": status,
                "output": [{"type": "message", "content": [{"type": kind, "text": body}]}],
            },
        )
        return client.post(url + "/vision", json=data)

    assert response("refusal").status_code == 503
    assert response("output_text", "incomplete").status_code == 503
    assert (
        response(
            "output_text", body='{"findings":[{"defect":"bad antenna","region":"bottom"}]}'
        ).status_code
        == 503
    )
    good = [{"defect": "blank", "region": "whole"}]
    assert response("output_text", body=json.dumps({"findings": good})).json() == {
        "name": selection["name"],
        "findings": good,
    }
    payload = mock.call_args.kwargs["json"]
    assert payload["store"] is False and payload["text"]["format"]["strict"] is True
    assert payload["input"][0]["content"][1]["image_url"] == result["src"]
    assert all(
        v not in json.dumps(payload)
        for v in ("PRIVATE-LOCATION", "private-site", folder.name, "fixture-key")
    )
    Image.new("RGB", (200, 200), "red").save(folder / selection["name"])
    assert client.post(url + "/vision", json=data).status_code == 422
    assert mock.call_count == 4
