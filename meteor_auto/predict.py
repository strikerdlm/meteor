"""Event-based SGP4 forecasting and vectorized topocentric geometry."""

from datetime import datetime, timedelta
from typing import Literal

import numpy as np
from pydantic import BaseModel
from skyfield.api import EarthSatellite, wgs84

from .config import Config, Plan
from .tle import MAX_AGE, TARGETS, TS, Catalog

LIGHT_KM_S = 299792.458


class Sample(BaseModel):
    time: datetime
    lat: float
    lon: float
    height: float
    elevation: float
    azimuth: float
    range_km: float
    doppler_hz: int


class PassEvent(BaseModel):
    id: str
    satellite: str
    norad: int
    epoch: datetime
    aos: datetime
    tca: datetime
    los: datetime
    elevation: float
    frequency: int
    mode: Literal["LRPT", "AHRPT"]
    samples: list[Sample]
    track: list[tuple[float, float, float]]


def _windows(sat, observer, start, end, horizon):
    # Include whole contacts crossing either window boundary. Several peaks may
    # share a single rise and set. Pick the highest instead of grouping triples.
    padding = timedelta(minutes=30)
    # Anchor the search grid so repeated requests in one hour agree to
    # fractions of a second. Filter against the requested bounds below.
    times, events = sat.find_events(
        observer,
        TS.from_datetime(start.replace(minute=0, second=0, microsecond=0) - padding),
        TS.from_datetime(
            end.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1) + padding
        ),
        altitude_degrees=horizon,
    )
    rise, peaks = None, []
    for t, event in zip(times, events, strict=True):
        if event == 0:
            rise, peaks = t.utc_datetime(), []
        elif event == 1 and rise is not None:
            peaks.append((float((sat - observer).at(t).altaz()[0].degrees), t.utc_datetime()))
        elif event == 2 and rise is not None:
            setting = t.utc_datetime()
            if peaks and start < setting and rise < end:
                elevation, peak = max(peaks)
                yield rise, peak, setting, elevation
            rise, peaks = None, []


def _geometry(sat: EarthSatellite, observer, aos, tca, los, frequency):
    # Include the actual apex in the samples, even on asymmetric passes.
    half = 12
    timestamps = [aos + (tca - aos) * i / half for i in range(half)]
    timestamps += [tca + (los - tca) * i / half for i in range(half + 1)]
    times = TS.from_datetimes(timestamps)
    topo = (sat - observer).at(times)
    alt, az, distance = topo.altaz()
    radial = np.sum(topo.position.km * topo.velocity.km_per_s, axis=0) / distance.km
    shift = -frequency * radial / LIGHT_KM_S
    locations = wgs84.geographic_position_of(sat.at(times))
    samples = [
        Sample(
            time=dt,
            lat=round(float(locations.latitude.degrees[i]), 5),
            lon=round(float(locations.longitude.degrees[i]), 5),
            height=round(float(locations.elevation.km[i]), 2),
            elevation=round(float(alt.degrees[i]), 2),
            azimuth=round(float(az.degrees[i]), 2),
            range_km=round(float(distance.km[i]), 2),
            doppler_hz=round(float(shift[i])),
        )
        for i, dt in enumerate(timestamps)
    ]
    # A longer arc provides context on the Earth-fixed globe.
    arc = TS.from_datetimes([tca + timedelta(seconds=i * 20) for i in range(-65, 66)])
    point = wgs84.geographic_position_of(sat.at(arc))
    track = np.stack((point.latitude.degrees, point.longitude.degrees, point.elevation.km), axis=1)
    return samples, track.round(4).tolist()


def find_passes(cfg: Config, catalog: Catalog, plan: Plan, start: datetime) -> list[PassEvent]:
    if start.tzinfo is None:
        raise ValueError("Prediction requires an aware timestamp")
    observer = wgs84.latlon(plan.qth.lat, plan.qth.lon, elevation_m=plan.qth.alt)
    end = start + timedelta(hours=plan.lookahead)
    results = []
    for norad, sat in catalog.satellites.items():
        meteor = norad in (57166, 59051)
        if plan.band != "all" and plan.band != ("lrpt" if meteor else "hrpt"):
            continue
        freq = cfg.frequencies.primary if meteor else 1701300000
        epoch = sat.epoch.utc_datetime()
        for aos, tca, los, elev in _windows(sat, observer, start, end, plan.horizon):
            if elev < plan.min_elev or los - epoch > MAX_AGE:
                continue
            samples, track = _geometry(sat, observer, aos, tca, los, freq)
            results.append(
                PassEvent(
                    id=f"{norad}-{round(aos.timestamp())}",
                    satellite=TARGETS[norad],
                    norad=norad,
                    epoch=epoch,
                    aos=aos,
                    tca=tca,
                    los=los,
                    elevation=round(elev, 2),
                    frequency=freq,
                    mode="LRPT" if meteor else "AHRPT",
                    samples=samples,
                    track=track,
                )
            )
    return sorted(results, key=lambda p: p.aos)
