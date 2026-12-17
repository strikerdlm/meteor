import pytest
from pydantic import ValidationError

from meteor_auto.config import Config, load_config


def test_env_and_file(tmp_path):
    file = tmp_path / "station.yaml"
    file.write_text(
        "qth: {lat: 10, lon: -70, alt: 100}\nlookahead: 6\nmin_elev: 15\nsatdump: {agc: 'false'}"
    )
    c = load_config(
        file,
        {"METEOR_AUTO_LAT": "35", "METEOR_AUTO_BIAS_TEE": "false", "METEOR_AUTO_LOOKAHEAD_H": "12"},
    )
    assert (c.qth.lat, c.qth.lon, c.qth.alt, c.lookahead, c.min_elev) == (35, -70, 100, 12, 15)
    assert not c.satdump.bias and not c.satdump.agc


def test_default_example():
    assert load_config("configs/config.example.yaml", {}) == Config()


def test_env_replaces_legacy_alias(tmp_path):
    file = tmp_path / "legacy.yaml"
    file.write_text("qth: {latitude: 10}\nsatdump: {gain_db: 10}")
    cfg = load_config(file, {"METEOR_AUTO_LAT": "61", "METEOR_AUTO_GAIN_DB": "24"})
    assert (cfg.qth.lat, cfg.satdump.gain) == (61, 24)


@pytest.mark.parametrize(
    "values",
    [
        {"qth": {"lat": 92}},
        {"qth": {"lon": "nan"}},
        {"lookahead": 169},
        {"min_elev": -1},
        {"satdump": {"samplerate": 1}},
        {"satdump": {"bias": "maybe"}},
        {"timezone": "bogus"},
        {"typo": 1},
    ],
)
def test_reject_invalid_settings(values):
    with pytest.raises(ValidationError):
        Config.model_validate(values)


def test_explicit_config_cannot_silently_fall_back(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "missing.yml")
