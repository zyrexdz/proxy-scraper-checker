from __future__ import annotations

import math
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

FORMATS = ("txt", "txt-url", "json", "csv", "combined")


class ConfigError(ValueError):
    pass


def _parse_toml_minimal(text: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError("Invalid TOML syntax. Check the configuration file.") from exc


def validate_number(key: str, value: Any) -> None:
    minimum = 0 if key.endswith("retries") else 1
    if isinstance(value, int):
        if value < minimum:
            raise ConfigError(f"{key} must be at least {minimum}.")
    elif not math.isfinite(value) or value <= 0:
        raise ConfigError(f"{key} must be a finite positive number.")


def _environment(name: str, default: Any) -> Any:
    raw = os.environ[name].strip()
    if isinstance(default, bool):
        if raw.lower() in ("true", "1", "yes", "y"):
            return True
        if raw.lower() in ("false", "0", "no", "n"):
            return False
        raise ConfigError(f"{name} must be true or false.")
    if isinstance(default, list):
        return [v.strip() for v in raw.split(",") if v.strip()]
    try:
        return type(default)(raw)
    except ValueError as exc:
        raise ConfigError(f"Invalid value for {name}.") from exc


def _validated(key: str, value: Any, default: Any) -> Any:
    if isinstance(default, float) and type(value) is int:
        try:
            value = float(value)
        except OverflowError as exc:
            raise ConfigError(f"{key} is too large.") from exc
    if type(value) is not type(default):
        raise ConfigError(f"{key} must be a {type(default).__name__}.")
    if type(value) in (int, float):
        validate_number(key, value)
    if isinstance(value, str) and (not value.strip() or "\x00" in value):
        raise ConfigError(f"Invalid path in {key}.")
    if isinstance(value, list) and not all(isinstance(item, str) and item.strip() for item in value):
        raise ConfigError(f"{key} must contain nonempty strings.")
    if key == "output.formats" and (not value or not set(value).issubset(FORMATS)):
        raise ConfigError(f"Choose output formats from {', '.join(FORMATS)}.")
    return value


@dataclass
class ScraperConfig:
    timeout: float = 15.0
    concurrency: int = 150


@dataclass
class CheckerConfig:
    timeout: float = 8.0
    retries: int = 2
    concurrency: int = 300
    max_latency_ms: float = 5000.0


@dataclass
class OutputConfig:
    formats: list[str] = field(default_factory=lambda: ["txt"])
    out_dir: str = "output"


@dataclass
class FilterConfig:
    enabled: bool = False
    targets: list[str] = field(default_factory=list)
    timeout: float = 8.0


@dataclass
class EnrichmentConfig:
    anonymity: bool = False
    geo: bool = False


@dataclass
class SourcesConfig:
    providers: list[str] = field(default_factory=list)


@dataclass
class Config:
    scraper: ScraperConfig = field(default_factory=ScraperConfig)
    checker: CheckerConfig = field(default_factory=CheckerConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    filter: FilterConfig = field(default_factory=FilterConfig)
    enrichment: EnrichmentConfig = field(default_factory=EnrichmentConfig)
    sources: SourcesConfig = field(default_factory=SourcesConfig)
    explicit: set[str] = field(default_factory=set, repr=False)

    def has_explicit(self, section: str, key: str) -> bool:
        return f"{section}.{key}" in self.explicit

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        source = path if path is not None else Path("config.toml")
        try:
            data = _parse_toml_minimal(source.read_text(encoding="utf-8-sig"))
        except FileNotFoundError as exc:
            if path is not None:
                raise ConfigError("The requested configuration file does not exist.") from exc
            data = {}
        except (OSError, UnicodeError) as exc:
            raise ConfigError("Cannot read the configuration file as UTF-8.") from exc

        cfg = cls()
        sections = ("scraper", "checker", "output", "filter", "enrichment", "sources")
        if set(data).difference(sections):
            raise ConfigError(f"Unknown section. Expected one of: {', '.join(sections)}.")
        for section in sections:
            settings = getattr(cfg, section)
            values = data.get(section, {})
            if not isinstance(values, dict):
                raise ConfigError(f"{section} must be a TOML table.")
            unknown = set(values).difference(vars(settings))
            if unknown:
                raise ConfigError(f"Unknown key in {section}: {sorted(unknown)[0]!r}.")
            for name, default in vars(settings).items():
                key = f"{section}.{name}"
                env = f"ZPS_{section}_{name}".upper()
                if env in os.environ:
                    value = _environment(env, default)
                elif name in values:
                    value = values[name]
                else:
                    continue
                setattr(settings, name, _validated(key, value, default))
                cfg.explicit.add(key)
        return cfg
