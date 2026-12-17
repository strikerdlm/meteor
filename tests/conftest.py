from datetime import UTC, datetime
from pathlib import Path

import pytest

from meteor_auto.config import Config
from meteor_auto.predict import find_passes
from meteor_auto.tle import catalog

EPOCH = datetime(2026, 12, 17, 22, tzinfo=UTC)
FIXTURE = Path(__file__).parent / "data" / "weather.json"


@pytest.fixture
def now():
    return EPOCH


@pytest.fixture
def cfg(tmp_path):
    return Config(
        paths={
            "elements": FIXTURE,
            "outputs": tmp_path / "products",
            "cache": tmp_path / "cache",
            "recordings": tmp_path / "inbox",
            "logs": tmp_path / "logs",
        }
    )


@pytest.fixture
def passes(cfg, now):
    return find_passes(cfg, catalog(cfg.paths, now), cfg.plan(), now)
