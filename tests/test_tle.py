import json
import os
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from meteor_auto.tle import catalog, parse_elements


def test_checked_offline_tle_with_noncanonical_name():
    text = """Operator label
1 57166U 23091A   25261.04012797 -.00000003  00000+0  17820-4 0  9991
2 57166  98.6513 316.0145 0003051 230.5802 129.5107 14.24010387115785"""
    now = datetime(2025, 9, 18, tzinfo=UTC)
    assert set(parse_elements(text, now)) == {57166}
    with pytest.raises(ValueError):
        parse_elements(text[:-1] + "0", now)


def test_age_and_unrelated_objects(cfg, now):
    data = cfg.paths.elements.read_text()
    assert set(parse_elements(data, now)) == {57166, 59051, 38771, 43689}
    with pytest.raises(ValueError):
        parse_elements(data, now + timedelta(days=8))
    records = json.loads(data)
    records[0]["NORAD_CAT_ID"] = 33591
    records[0]["OBJECT_NAME"] = "METEOR-M 2-3"
    assert len(parse_elements(json.dumps(records), now)) == 3


def test_atomic_cache_and_rate_limit(cfg, monkeypatch, now):
    original = cfg.paths.elements.read_text()
    cfg.paths.elements = None
    calls = []

    def get(url, **_):
        calls.append(url)
        return httpx.Response(
            200,
            text=original if len(calls) == 1 else "<html>blocked</html>",
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx, "get", get)
    assert catalog(cfg.paths, now).source == "CelesTrak"
    assert catalog(cfg.paths, now).source == "CelesTrak cache"
    assert len(calls) == 1
    path = cfg.paths.cache / "weather.json"
    for item in (path, cfg.paths.cache / "weather.attempt"):
        os.utime(item, (1, 1))
    assert catalog(cfg.paths, now).warning
    assert catalog(cfg.paths, now).warning
    assert path.read_text() == original
    assert len(calls) == 2
