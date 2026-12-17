from datetime import UTC, datetime, timedelta

import pytest

from meteor_auto.predict import find_passes
from meteor_auto.tle import catalog


def test_bogota_reference_and_doppler(passes):
    assert len(passes) == 5
    p = passes[0]
    assert p.norad == 57166
    assert abs((p.aos - datetime(2026, 12, 18, 0, 59, 17, tzinfo=UTC)).total_seconds()) < 1
    assert abs((p.los - datetime(2026, 12, 18, 1, 12, 46, tzinfo=UTC)).total_seconds()) < 1
    assert p.elevation == pytest.approx(21.06, abs=0.05)
    assert p.samples[12].range_km == pytest.approx(1735.38, abs=1)
    assert p.samples[12].time == p.tca
    assert p.samples[0].doppler_hz > 2500 and p.samples[-1].doppler_hz < -2500
    assert all(0 <= s.azimuth <= 360 and 750 < s.height < 900 for s in p.samples)
    assert p.track[65][0] == pytest.approx(p.samples[12].lat, abs=0.001)


def test_window_includes_entire_contact_at_both_edges(cfg, now, passes):
    orbit = catalog(cfg.paths, now)
    cfg.lookahead = 1
    for start in (passes[0].tca, passes[0].aos - timedelta(minutes=59)):
        p = find_passes(cfg, orbit, cfg.plan(), start)[0]
        assert abs((p.aos - passes[0].aos).total_seconds()) < 1
        assert abs((p.los - passes[0].los).total_seconds()) < 1


def test_horizon_is_separate_from_peak(cfg, now, passes):
    cfg.horizon = 10
    cfg.min_elev = 40
    events = find_passes(cfg, catalog(cfg.paths, now), cfg.plan(), now)
    assert len(events) == 2
    assert events[-1].los < passes[-1].los
    assert events[-1].samples[0].elevation == pytest.approx(10, abs=0.1)


def test_band_selection_and_stale_forecast(cfg, now):
    cfg.band = "hrpt"
    elements = catalog(cfg.paths, now)
    passes = find_passes(cfg, elements, cfg.plan(), now)
    assert {p.norad for p in passes} == {38771, 43689}
    assert {p.frequency for p in passes} == {1701300000}
    assert not find_passes(cfg, elements, cfg.plan(), now + timedelta(days=8))
