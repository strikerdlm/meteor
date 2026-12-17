import argparse
import json
import logging
import shutil
import signal
from pathlib import Path
from threading import Event
from uuid import uuid4

import uvicorn
import yaml
from dotenv import load_dotenv

from . import __version__
from .api import create_app
from .config import Config, load_config
from .frames import inspect_cadu
from .predict import find_passes
from .runner import Decode, capture, command, decode, execute, recordings
from .scheduler import Queue
from .tle import catalog
from .utils import setup_logging, utc_now


def build_parser():
    parser = argparse.ArgumentParser(prog="meteor-auto")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--env", default=".env")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--lookahead", type=int)
    parser.add_argument("--min-elev", type=float)
    parser.add_argument("--horizon", type=float)
    parser.add_argument("--band", choices=("lrpt", "hrpt", "all"))
    sub = parser.add_subparsers(dest="command", required=True)
    web = sub.add_parser("serve", help="Start the local console, API and reserved jobs")
    web.add_argument("--port", type=int, default=8000)
    listing = sub.add_parser("list-passes", help="Show upcoming contacts in UTC")
    listing.add_argument("--hours", type=int)
    listing.add_argument("--json", action="store_true")
    run = sub.add_parser("run", help="Continuously schedule and capture upcoming passes")
    run.add_argument("--dry-run", action="store_true")
    offline = sub.add_parser("decode", help="Decode a local recording with SatDump")
    offline.add_argument("file", type=Path)
    offline.add_argument("--pipeline", default="meteor_m2-x_lrpt")
    offline.add_argument("--samplerate", type=int, default=1024000)
    offline.add_argument("--noaa", type=int, choices=(15, 18, 19))
    offline.add_argument("--start-timestamp", type=int)
    offline.add_argument("--dry-run", action="store_true")
    inspect = sub.add_parser(
        "inspect", help="Inspect aligned METEOR LRPT CADU counters without SatDump"
    )
    inspect.add_argument("file", type=Path)
    return parser


def automate(cfg: Config):
    queue = Queue(cfg)
    with queue.workers() as stop:
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        while not stop.is_set():
            try:
                queue.replenish(utc_now())
            except Exception:
                logging.exception("Automatic forecast failed. Retrying in five minutes.")
            stop.wait(300)


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    load_dotenv(args.env)
    try:
        if args.command == "inspect":
            report = inspect_cadu(args.file)
            print(json.dumps(report, indent=2))
            return 0 if report["aligned"] else 1
        cfg = load_config(args.config)
        for field in ("lookahead", "min_elev", "horizon", "band"):
            if getattr(args, field) is not None:
                setattr(cfg, field, getattr(args, field))
        if getattr(args, "hours", None) is not None:
            cfg.lookahead = args.hours
        setup_logging(cfg.paths.logs)
        if args.command == "serve":
            uvicorn.run(create_app(cfg), host="127.0.0.1", port=args.port, proxy_headers=False)
            return 0
        if args.command == "decode":
            cfg.paths.recordings = args.file.parent
            key = next((k for k, i in recordings(cfg).items() if i["name"] == args.file.name), None)
            if not key:
                raise ValueError("Missing, empty or unsupported recording")
            work = decode(
                cfg,
                Decode(
                    recording=key,
                    pipeline=args.pipeline,
                    samplerate=args.samplerate,
                    noaa=args.noaa,
                    start_timestamp=args.start_timestamp,
                ),
            )
            if args.dry_run:
                print(command(cfg, work, cfg.paths.outputs / "preview", utc_now()))
                return 0
            directory = "decode_" + uuid4().hex[:12]
            status, message = execute(cfg, work, directory, Event())
            print(status, message, cfg.paths.outputs / directory)
            return 0 if status == "decoded" else 1
        if args.command == "run" and not args.dry_run:
            if not shutil.which(cfg.satdump.path):
                raise ValueError("SatDump executable unavailable")
            automate(cfg)
            return 0
        now = utc_now()
        orbits = catalog(cfg.paths, now)
        if orbits.warning:
            logging.warning(orbits.warning)
        passes = find_passes(cfg, orbits, cfg.plan(), now)
        if getattr(args, "json", False):
            print("[" + ",".join(p.model_dump_json() for p in passes) + "]")
            return 0
        if not passes:
            print("No passes in the lookahead window.")
        for p in passes:
            print(
                f"{p.satellite} AOS {p.aos:%Y-%m-%d %H:%M:%SZ} TCA {p.tca:%H:%M:%SZ} "
                f"LOS {p.los:%H:%M:%SZ} max {p.elevation:.1f} deg {p.frequency / 1e6:.3f} MHz"
            )
            if args.command == "run":
                work = capture(cfg, p, cfg.qth)
                print("[DRY-RUN]", command(cfg, work, cfg.paths.outputs / p.id, now))
        return 0
    except (OSError, ValueError, TypeError, OverflowError, KeyError, yaml.YAMLError) as exc:
        parser.error(str(exc))
