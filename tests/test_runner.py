import os
import sys
from threading import Event

import pytest

from meteor_auto.predict import find_passes
from meteor_auto.runner import (
    Decode,
    capture,
    classify,
    command,
    decode,
    execute,
    inventory,
    recordings,
)
from meteor_auto.tle import catalog


def test_versions_margin_and_gain(cfg, passes, now):
    p = passes[0]
    work = capture(cfg, p, cfg.qth)
    args = command(cfg, work, cfg.paths.outputs, now)
    assert args[1:3] == ["live", "meteor_m2-x_lrpt"]
    assert "--finish_processing" in args and "--no-agc" not in args
    assert args[args.index("--frequency") + 1] == "137900000"
    assert int(args[args.index("--timeout") + 1]) == 989
    cfg.satdump.cli = "v2"
    cfg.satdump.bias = True
    cfg.satdump.agc = True
    cfg.satdump.ppm = -5
    args = command(cfg, capture(cfg, p, cfg.qth, "alternate"), cfg.paths.outputs, p.aos)
    assert args[1:4] == ["legacy", "live", "meteor_m2-x_lrpt_80k"]
    assert "137100000" in args and "--agc" in args and "--bias" in args
    assert "--gain" not in args and "-5" in args
    assert int(args[args.index("--timeout") + 1]) == 869


def test_l_band_profile(cfg, now):
    cfg.band = "hrpt"
    p = find_passes(cfg, catalog(cfg.paths, now), cfg.plan(), now)[0]
    args = command(cfg, capture(cfg, p, cfg.qth), cfg.paths.outputs, now)
    assert {"airspy", "--general_gain", "1701300000", "metop_ahrpt", "6000000"} <= set(args)
    with pytest.raises(ValueError):
        capture(cfg, p, cfg.qth, "backup")


@pytest.mark.parametrize(
    ("name", "level"), [("radio test.cs16", "baseband"), ("test.s", "soft"), ("test.cadu", "cadu")]
)
def test_offline_arguments_and_changed_source(cfg, now, name, level):
    cfg.paths.recordings.mkdir()
    path = cfg.paths.recordings / name
    path.write_bytes(b"data")
    key = next(iter(recordings(cfg)))
    work = decode(cfg, Decode(recording=key, pipeline="meteor_m2-x_lrpt"))
    args = command(cfg, work, cfg.paths.outputs, now)
    assert args[1:4] == ["meteor_m2-x_lrpt", level, str(path)]
    assert ("--baseband_format" in args) == (level == "baseband")
    cfg.satdump.cli = "v2"
    assert command(cfg, work, cfg.paths.outputs, now)[1] == "pipeline"
    path.write_bytes(b"new recording")
    with pytest.raises(ValueError):
        command(cfg, work, cfg.paths.outputs, now)


def test_noaa_offline_only(cfg, now):
    cfg.paths.recordings.mkdir()
    (cfg.paths.recordings / "archive.wav").write_bytes(b"audio")
    key = next(iter(recordings(cfg)))
    with pytest.raises(ValueError):
        decode(cfg, Decode(recording=key, pipeline="noaa_apt"))
    work = decode(cfg, Decode(recording=key, pipeline="noaa_apt", noaa=18))
    args = command(cfg, work, cfg.paths.outputs, now)
    assert args[1:3] == ["noaa_apt", "audio_wav"]
    assert args[-2:] == ["--satellite_number", "18"]


def test_nested_and_empty_products(tmp_path):
    nested = tmp_path / "instrument"
    nested.mkdir()
    image = nested / "channel.png"
    image.touch()
    (tmp_path / "arbitrary.txt").write_text("local only")
    assert not inventory(tmp_path)
    assert classify(tmp_path, 0)[0] == "failed"
    (nested / "record.cadu").write_bytes(bytes(1024))
    assert classify(tmp_path, 0)[0] == "frames"
    image.write_bytes(b"image data")
    (nested / "dataset.json").write_text('{"timestamp":-1.0}')
    state, reason = classify(tmp_path, 0)
    assert state == "decoded" and "Projections" in reason
    assert classify(tmp_path, 1)[0] == "failed"


@pytest.mark.skipif(
    os.name == "nt", reason="Unprivileged symlinks depend on Windows Developer Mode"
)
def test_reject_symlink_escape(tmp_path):
    folder = tmp_path / "run"
    folder.mkdir()
    (tmp_path / "hidden.png").write_bytes(b"private")
    (folder / "product.png").symlink_to(tmp_path / "hidden.png")
    assert inventory(folder) == []


def test_exit_status_and_logs_from_real_child(cfg, passes, monkeypatch):
    # Use a deterministic subprocess, never an actual tuner in automation.
    cfg.satdump.path = sys.executable

    def fake(_cfg, _work, folder, _now):
        return [
            sys.executable,
            "-c",
            f"from pathlib import Path; Path({str(folder)!r},'frames.cadu').write_bytes(bytes.fromhex('1acffc1d')+bytes(1020)); print('done')",
        ]

    monkeypatch.setattr("meteor_auto.runner.command", fake)
    w = capture(cfg, passes[0], cfg.qth)
    monkeypatch.setattr("meteor_auto.runner.utc_now", lambda: w.start)
    assert execute(cfg, w, "sample", Event())[0] == "frames"
    folder = cfg.paths.outputs / "sample"
    assert "done" in (folder / "satdump.log").read_text()
    assert (folder / "result.json").is_file()
    assert (folder / "frames.json").is_file()
