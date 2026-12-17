"""Acquire and validate CelesTrak GP elements or an operator-provided offline file."""

import itertools
import json
import logging
import math
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
from filelock import FileLock
from sgp4.io import verify_checksum
from skyfield.api import EarthSatellite, load

from .config import Paths
from .utils import utc_now

URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP=weather&FORMAT=json"
TARGETS = {57166: "METEOR-M 2-3", 59051: "METEOR-M 2-4", 38771: "METOP-B", 43689: "METOP-C"}
MAX_AGE = timedelta(days=7)
REFRESH = 6 * 3600
RETRY = 2 * 3600
TS = load.timescale(builtin=True)
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Catalog:
    satellites: dict[int, EarthSatellite]
    source: str
    warning: str | None = None


def parse_elements(text: str, now: datetime) -> dict[int, EarthSatellite]:
    """Only propagate known spacecraft. Reject invalid and out-of-date records."""
    result = {}
    if text.lstrip().startswith("["):
        records = json.loads(text)
        if not all(isinstance(record, dict) for record in records):
            raise ValueError("Expected GP records")
        candidates = (
            EarthSatellite.from_omm(TS, r) for r in records if int(r["NORAD_CAT_ID"]) in TARGETS
        )
    else:
        candidates = _tle_satellites(text)
    for sat in candidates:
        epoch = sat.epoch.utc_datetime()
        if not timedelta(days=-1) <= now - epoch <= MAX_AGE:
            continue
        orbit = sat.model
        if not (
            13 < orbit.no_kozai * 1440 / math.tau < 16
            and 0 <= orbit.ecco < 0.1
            and all(math.isfinite(v) for v in sat.at(sat.epoch).position.km)
        ):
            raise ValueError(f"Invalid orbit for {orbit.satnum}")
        result[orbit.satnum] = sat
    if not result:
        raise ValueError("No supported spacecraft with recent elements (maximum age 7 days)")
    return result


def _tle_satellites(text: str):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for first, second in itertools.pairwise(lines):
        if not first.startswith("1 ") or not second.startswith("2 "):
            continue
        if not first[2:7].isdigit() or int(first[2:7]) not in TARGETS:
            continue
        if (
            len(first) != 69
            or len(second) != 69
            or first[2:7] != second[2:7]
            or not first[-1].isdigit()
            or not second[-1].isdigit()
        ):
            raise ValueError("Mismatched or truncated TLE")
        verify_checksum(first, second)
        yield EarthSatellite(first, second, TARGETS[int(first[2:7])], TS)


def catalog(paths: Paths, now: datetime | None = None) -> Catalog:
    now = now or utc_now()
    if paths.elements:
        return Catalog(
            parse_elements(paths.elements.read_text(encoding="utf-8-sig"), now), "Local file"
        )

    paths.cache.mkdir(exist_ok=True, parents=True)
    cache = paths.cache / "weather.json"
    attempted = paths.cache / "weather.attempt"
    with FileLock(str(paths.cache / "weather.lock"), timeout=25):
        cached = {}
        if cache.exists():
            try:
                cached = parse_elements(cache.read_text(encoding="utf-8"), now)
            except (KeyError, ValueError, TypeError, OverflowError, OSError):
                log.warning("Unusable GP cache", exc_info=True)
            if cached and 0 <= time.time() - cache.stat().st_mtime < REFRESH:
                return Catalog(cached, "CelesTrak cache")
        if not attempted.exists() or time.time() - attempted.stat().st_mtime >= RETRY:
            attempted.touch()
            try:
                response = httpx.get(URL, timeout=12, headers={"User-Agent": "meteor-auto/1.0"})
                response.raise_for_status()
                fresh = parse_elements(response.text, now)
                if cached.keys() - fresh.keys():
                    raise ValueError("Incomplete replacement catalog")
                staged = cache.with_suffix(".tmp")
                staged.write_text(response.text, encoding="utf-8")
                staged.replace(cache)
                return Catalog(fresh, "CelesTrak")
            except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError, OSError):
                log.warning("GP refresh failed", exc_info=True)
        if cached:
            return Catalog(cached, "CelesTrak cache", "Refresh failed. Using cached orbits.")
        raise ValueError(
            "No recent orbits. Check the station log or set paths.elements. Retry in 2 h."
        )
