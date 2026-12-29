"""Build shell-free SatDump commands and inventory the actual output of each run."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event
from typing import Literal

from pydantic import Field

from .config import QTH, Config, Settings
from .frames import inspect_cadu
from .predict import PassEvent
from .utils import utc_now

log = logging.getLogger(__name__)
Profile = Literal["primary", "backup", "fallback", "alternate"]
Decoder = Literal[
    "meteor_m2-x_lrpt", "meteor_m2-x_lrpt_80k", "meteor_hrpt", "metop_ahrpt", "noaa_apt"
]
LEVELS = {
    ".cadu": "cadu",
    ".s": "soft",
    ".soft": "soft",
    ".wav": "audio_wav",
    ".cs16": "baseband",
    ".cf32": "baseband",
    ".cs8": "baseband",
    ".cu8": "baseband",
}
IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
PRODUCTS = IMAGES | {".cadu", ".hpt", ".tif", ".tiff", ".cbor"}


class Decode(Settings):
    recording: str
    pipeline: Decoder
    samplerate: int = Field(1024000, ge=100000, le=20000000)
    noaa: Literal[15, 18, 19] | None = None
    start_timestamp: int | None = Field(None, ge=1, le=4102444800)


class Work(Settings):
    satellite: str
    pipeline: Decoder
    start: datetime
    end: datetime
    pass_id: str | None = None
    qth: QTH | None = None
    aos: datetime | None = None
    los: datetime | None = None
    frequency: int | None = None
    norad: int | None = None
    epoch: datetime | None = None
    recording: str | None = None
    level: str | None = None
    sample_rate: int | None = None
    noaa: int | None = None
    start_timestamp: int | None = None


def capture(cfg: Config, p: PassEvent, qth: QTH, profile: Profile = "primary") -> Work:
    metop = p.mode == "AHRPT"
    if metop and profile != "primary":
        raise ValueError("MetOp requires the AHRPT profile")
    pipeline = (
        cfg.pipelines.fallback if profile in ("alternate", "fallback") else cfg.pipelines.primary
    )
    return Work(
        satellite=p.satellite,
        norad=p.norad,
        epoch=p.epoch,
        qth=qth,
        pass_id=p.id,
        pipeline="metop_ahrpt" if metop else pipeline,
        frequency=cfg.frequencies.backup if profile in ("alternate", "backup") else p.frequency,
        start=p.aos - timedelta(seconds=cfg.satdump.pre_seconds),
        end=p.los + timedelta(seconds=cfg.satdump.post_seconds),
        aos=p.aos,
        los=p.los,
        sample_rate=cfg.satdump.airspy_rate if metop else cfg.satdump.samplerate,
    )


def inside(root: Path, name: str) -> Path:
    """Reject traversal, junction escapes, symlinks and non-regular files."""
    path = root / name
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("File unavailable")
    return path.resolve()


def recordings(cfg: Config) -> dict[str, dict]:
    folder = cfg.paths.recordings
    if not folder.is_dir():
        return {}
    options = {}
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() not in LEVELS or path.is_symlink() or not path.is_file():
            continue
        stat = path.stat()
        if stat.st_size:
            key = hashlib.sha256(
                f"{path.name}:{stat.st_size}:{stat.st_mtime_ns}".encode()
            ).hexdigest()
            options[key] = {
                "id": key,
                "name": path.name,
                "bytes": stat.st_size,
                "level": LEVELS[path.suffix.lower()],
            }
    return options


def decode(cfg: Config, request: Decode) -> Work:
    item = recordings(cfg).get(request.recording)
    if not item:
        raise ValueError("Recording is missing or has changed")
    apt = request.pipeline == "noaa_apt"
    if apt != (item["level"] == "audio_wav"):
        raise ValueError(
            "WAV audio requires NOAA APT. Use CADU, soft or raw IQ for other pipelines."
        )
    if apt and not request.noaa:
        raise ValueError("Specify the NOAA satellite number")
    now = utc_now()
    return Work(
        satellite=item["name"],
        pipeline=request.pipeline,
        recording=request.recording,
        start=now,
        end=now + timedelta(hours=2),
        level=item["level"],
        sample_rate=request.samplerate,
        noaa=request.noaa,
        start_timestamp=request.start_timestamp,
    )


def command(cfg: Config, work: Work, output: Path, now: datetime) -> list[str]:
    radio = cfg.satdump
    args = [radio.path]
    if work.recording:
        item = recordings(cfg).get(work.recording)
        if not item:
            raise ValueError("Recording changed after queueing")
        source = inside(cfg.paths.recordings, item["name"])
        if radio.cli == "v2":
            args.append("pipeline")
        args.extend([work.pipeline, work.level, str(source), str(output.resolve())])
        if work.level == "baseband":
            args.extend(
                [
                    "--samplerate",
                    str(work.sample_rate),
                    "--baseband_format",
                    source.suffix[1:].lower(),
                    "--dc_block",
                ]
            )
        if work.pipeline == "noaa_apt":
            args.extend(["--satellite_number", str(work.noaa)])
            if work.start_timestamp:
                args.extend(["--start_timestamp", str(work.start_timestamp)])
        return args

    if radio.cli == "v2":
        args.append("legacy")
    airspy = work.pipeline == "metop_ahrpt"
    seconds = math.ceil((work.end - max(now, work.start)).total_seconds())
    if seconds <= 0:
        raise ValueError("Contact has ended")
    args.extend(
        [
            "live",
            work.pipeline,
            str(output.resolve()),
            "--source",
            "airspy" if airspy else "rtlsdr",
            "--samplerate",
            str(work.sample_rate),
            "--frequency",
            str(work.frequency),
            "--timeout",
            str(seconds),
            "--dc_block",
            "--finish_processing",
        ]
    )
    if airspy:
        args.extend(["--general_gain", str(radio.airspy_gain)])
    else:
        args.extend(["--agc"] if radio.agc else ["--gain", str(radio.gain)])
        if radio.ppm:
            args.extend(["--ppm_correction", str(radio.ppm)])
    if radio.bias:
        args.append("--bias")
    if radio.http_bind:
        args.extend(["--http_server", radio.http_bind])
    return args


def inventory(folder: Path) -> list[dict]:
    """Expose only recognized nonempty products rooted in this specific run."""
    result = []
    for path in sorted(folder.rglob("*")):
        suffix = path.suffix.lower()
        if suffix not in PRODUCTS and path.name not in {
            "dataset.json",
            "satdump.log",
            "frames.json",
        }:
            continue
        name = path.relative_to(folder).as_posix()
        try:
            file = inside(folder, name)
            size = file.stat().st_size
        except (ValueError, OSError):
            continue
        if size:
            result.append({"name": name, "bytes": size, "image": suffix in IMAGES})
    return result


def classify(folder: Path, returncode: int) -> tuple[str, str]:
    items = inventory(folder)
    if returncode:
        return "failed", f"SatDump exited with code {returncode}"
    images = [p for p in items if p["image"] or p["name"].lower().endswith((".tif", ".tiff"))]
    if images:
        message = f"{len(images)} image files"
        for product in items:
            if Path(product["name"]).name != "dataset.json" or product["bytes"] > 1_000_000:
                continue
            try:
                metadata = json.loads((folder / product["name"]).read_text(encoding="utf-8"))
                if isinstance(metadata, dict) and metadata.get("timestamp") in (-1, 0):
                    message += " · No valid dataset time. Projections may be missing."
                    break
            except (OSError, ValueError):
                log.warning("Unreadable dataset metadata")
        return "decoded", message
    for item in items:
        if item["name"].lower().endswith(".cadu") and item["bytes"] >= 1024:
            return "frames", "CADU recorded, no image products"
    return "failed", "No image or frame output"


def record_sources(cfg: Config, work: Work, folder: Path) -> None:
    """Keep content identities outside the public product list for local comparisons."""
    if work.recording:
        item = recordings(cfg).get(work.recording)
        if not item:
            return
        paths = [inside(cfg.paths.recordings, item["name"])]
    else:
        paths = [
            inside(folder, p["name"])
            for p in inventory(folder)
            if Path(p["name"]).suffix.lower() in LEVELS
        ]
    receipts = []
    for path in paths:
        before = path.stat()
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns):
            receipts.append(digest)
    if receipts:
        with (folder / "recording-sha256.json").open("x", encoding="ascii") as stream:
            json.dump(receipts, stream)


def execute(cfg: Config, work: Work, directory: str, stop: Event) -> tuple[str, str]:
    folder = (cfg.paths.outputs / directory).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    binary = shutil.which(cfg.satdump.path)
    if not binary:
        return "failed", "SatDump executable unavailable"
    now = utc_now()
    args = command(cfg, work, folder, now)
    args[0] = str(Path(binary).resolve())
    (folder / "request.json").write_text(work.model_dump_json(indent=2), encoding="utf-8")
    timeout = 7200 if work.recording else (work.end - now).total_seconds() + 300
    log.info("Starting %s for %s", work.pipeline, work.satellite)
    # Avoid retaining a full pass of SDR output in memory. Always reap on shutdown.
    with (
        (folder / "satdump.log").open("wb") as stream,
        subprocess.Popen(
            args,
            stdout=stream,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        ) as child,
    ):
        try:
            while child.poll() is None:
                if stop.wait(0.5):
                    return "interrupted", "Station stopped"
                if (utc_now() - now).total_seconds() > timeout:
                    return "failed", "SatDump timed out"
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
    status, message = classify(folder, child.returncode)
    if work.pipeline.startswith("meteor_m2-x") and not child.returncode:
        streams = [
            inside(folder, p["name"])
            for p in inventory(folder)
            if p["name"].lower().endswith(".cadu")
        ]
        if work.level == "cadu":
            streams = [Path(args[args.index("cadu") + 1])]
        if streams:
            reports = {stream.name: inspect_cadu(stream) for stream in streams}
            (folder / "frames.json").write_text(json.dumps(reports, indent=2), encoding="utf-8")
            count = sum(report["aligned"] for report in reports.values())
            if status == "frames" and count == 0:
                status, message = "failed", "No aligned LRPT frames"
            message += f" · {count} aligned CADUs"
    result = status, message
    (folder / "result.json").write_text(
        json.dumps(
            {"status": result[0], "message": result[1], "products": inventory(folder)}, indent=2
        ),
        encoding="utf-8",
    )
    try:
        record_sources(cfg, work, folder)
    except (ValueError, OSError):
        log.warning("Source fingerprint unavailable for %s", directory)
    return result
