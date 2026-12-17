"""The server owns paths and radio settings. Clients can supply only observer geometry."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

Band = Literal["lrpt", "hrpt", "all"]
Pipeline = Literal["meteor_m2-x_lrpt", "meteor_m2-x_lrpt_80k"]


class Settings(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        validate_assignment=True,
        populate_by_name=True,
        str_strip_whitespace=True,
    )


class QTH(Settings):
    name: str = Field("Bogotá", min_length=1, max_length=40)
    lat: float = Field(
        4.711, ge=-90, le=90, validation_alias=AliasChoices("lat", "latitude", "latitude_deg")
    )
    lon: float = Field(
        -74.0721,
        ge=-180,
        le=180,
        validation_alias=AliasChoices("lon", "longitude", "longitude_deg"),
    )
    alt: float = Field(
        2640, ge=-500, le=10000, validation_alias=AliasChoices("alt", "altitude", "altitude_m")
    )


class Frequencies(Settings):
    primary: int = Field(137900000, ge=137000000, le=138000000)
    backup: int = Field(137100000, ge=137000000, le=138000000)


class Pipelines(Settings):
    primary: Pipeline = "meteor_m2-x_lrpt"
    fallback: Pipeline = "meteor_m2-x_lrpt_80k"


class Radio(Settings):
    path: str = Field("satdump", min_length=1)
    cli: Literal["v1", "v2"] = "v1"
    gain: float = Field(40, ge=0, le=50, validation_alias=AliasChoices("gain", "gain_db"))
    bias: bool = Field(False, validation_alias=AliasChoices("bias", "bias_tee"))
    samplerate: int = Field(
        1024000,
        ge=256000,
        le=3200000,
        validation_alias=AliasChoices("samplerate", "sample_rate_sps"),
    )
    agc: bool = Field(False, validation_alias=AliasChoices("agc", "enable_agc"))
    ppm: int = Field(0, ge=-200, le=200)
    http_bind: str | None = None
    airspy_gain: int = Field(18, ge=0, le=21)
    airspy_rate: int = Field(6000000, ge=3000000, le=20000000)
    pre_seconds: int = Field(120, ge=0, le=600)
    post_seconds: int = Field(60, ge=0, le=600)


class Paths(Settings):
    outputs: Path = Field(Path("outputs"), validation_alias=AliasChoices("outputs", "outputs_dir"))
    logs: Path = Field(Path("logs"), validation_alias=AliasChoices("logs", "logs_dir"))
    cache: Path = Field(Path(".cache"), validation_alias=AliasChoices("cache", "cache_dir"))
    recordings: Path = Path("recordings")
    elements: Path | None = None


class Plan(Settings):
    qth: QTH = Field(default_factory=QTH)
    lookahead: int = Field(24, ge=1, le=168)
    min_elev: float = Field(20, ge=0, le=90)
    horizon: float = Field(0, ge=0, le=45)
    band: Band = "lrpt"


class Config(Plan):
    frequencies: Frequencies = Field(default_factory=Frequencies)
    pipelines: Pipelines = Field(default_factory=Pipelines)
    satdump: Radio = Field(default_factory=Radio)
    paths: Paths = Field(default_factory=Paths)
    timezone: str = "UTC"

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown timezone") from exc
        return value

    def plan(self) -> Plan:
        return Plan.model_validate(self.model_dump(include=set(Plan.model_fields)))


_ENV = {
    "LAT": "qth.lat",
    "LON": "qth.lon",
    "ALT_M": "qth.alt",
    "STATION": "qth.name",
    "LOOKAHEAD_H": "lookahead",
    "MIN_ELEV_DEG": "min_elev",
    "HORIZON_DEG": "horizon",
    "GAIN_DB": "satdump.gain",
    "BIAS_TEE": "satdump.bias",
    "SATDUMP_PATH": "satdump.path",
    "SAMPLERATE_SPS": "satdump.samplerate",
    "FREQ_PRIMARY_HZ": "frequencies.primary",
    "FREQ_BACKUP_HZ": "frequencies.backup",
    "OUTPUTS_DIR": "paths.outputs",
    "LOGS_DIR": "paths.logs",
    "CACHE_DIR": "paths.cache",
    "RECORDINGS_DIR": "paths.recordings",
    "ELEMENTS": "paths.elements",
    "SATDUMP_CLI": "satdump.cli",
    "BAND": "band",
}


def load_config(path: str | Path | None = None, env: dict | None = None) -> Config:
    values = os.environ if env is None else env
    data = {}
    if path is not None:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8-sig").expandtabs(2))
        if not isinstance(data, dict):
            raise ValueError("Expected a station configuration mapping")
    for suffix, field in _ENV.items():
        key = "METEOR_AUTO_" + suffix
        if key in values:
            parent, sep, name = field.partition(".")
            if sep:
                if not isinstance(data.setdefault(parent, {}), dict):
                    raise ValueError(f"Expected a mapping for {parent}")
                # Resolve an older YAML alias before applying the canonical override.
                field_info = Config.model_fields[parent].annotation.model_fields[name]
                if isinstance(field_info.validation_alias, AliasChoices):
                    for alias in field_info.validation_alias.choices:
                        data[parent].pop(alias, None)
                data[parent][name] = values[key]
            else:
                data[parent] = values[key]
    return Config.model_validate(data)
