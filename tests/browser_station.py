"""Deterministic, isolated backend for Playwright. Never invoke a receiver."""

import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import uvicorn

from meteor_auto.api import create_app
from meteor_auto.config import Config

FIXED = datetime(2026, 12, 17, 22, tzinfo=UTC)


def serve():
    with (
        TemporaryDirectory() as tmp,
        patch("meteor_auto.api.utc_now", return_value=FIXED),
        patch("meteor_auto.scheduler.utc_now", return_value=FIXED),
        patch("meteor_auto.scheduler.execute", return_value=("decoded", "Fixture only")),
    ):
        root = Path(tmp)
        cfg = Config(
            paths={
                "elements": Path(__file__).parent / "data" / "weather.json",
                "cache": root / "cache",
                "outputs": root / "outputs",
                "logs": root / "logs",
                "recordings": root / "inbox",
            },
            satdump={"path": sys.executable},
        )
        cfg.paths.recordings.mkdir()
        (cfg.paths.recordings / "weather.cadu").write_bytes(bytes(1024))
        uvicorn.run(create_app(cfg), host="127.0.0.1", port=8897, log_level="warning")


if __name__ == "__main__":
    serve()
