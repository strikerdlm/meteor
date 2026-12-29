"""Deterministic, isolated backend for Playwright. Never invoke a receiver."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import uvicorn
from PIL import Image

from meteor_auto.api import create_app
from meteor_auto.config import Config
from meteor_auto.runner import record_sources

FIXED = datetime(2026, 12, 17, 22, tzinfo=UTC)


def synthetic_decode(cfg, work, directory, stop):
    folder = cfg.paths.outputs / directory
    folder.mkdir(parents=True)
    Image.new("RGB", (128, 96), "#121212").save(folder / "test.png")
    (folder / "satdump.log").write_text("Fixture only\nDecoder exit 0", encoding="utf-8")
    (folder / "frames.json").write_text(
        json.dumps(
            {
                "weather.cadu": {
                    "aligned": 12,
                    "bad_sync": 1,
                    "trailing_bytes": 0,
                    "channels": [
                        {
                            "spacecraft": 3,
                            "vcid": 1,
                            "frames": 12,
                            "duplicates": 0,
                            "discontinuities": 2,
                        }
                    ],
                }
            }
        ),
        encoding="utf-8",
    )
    record_sources(cfg, work, folder)
    return "decoded", "Fixture only"


def serve():
    with (
        TemporaryDirectory() as tmp,
        patch("meteor_auto.api.utc_now", return_value=FIXED),
        patch("meteor_auto.scheduler.utc_now", return_value=FIXED),
        patch("meteor_auto.runner.utc_now", return_value=FIXED),
        patch("meteor_auto.scheduler.execute", side_effect=synthetic_decode),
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
