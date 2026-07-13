from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Mapping, Optional


@dataclass(frozen=True)
class UsageConfig:
    refresh_seconds: int = 1800
    claude_enabled: bool = True
    codex_enabled: bool = True
    gemini_enabled: bool = False


@dataclass(frozen=True)
class WeatherConfig:
    enabled: bool = False
    location: str = ""
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    refresh_seconds: int = 1800


@dataclass(frozen=True)
class OracleCostConfig:
    enabled: bool = False
    config_file: str = "~/.oci/config"
    profile: str = "DEFAULT"
    currency: str = "USD"
    refresh_hour: int = 0


@dataclass(frozen=True)
class RemoteDisplayConfig:
    host: str = "0.0.0.0"
    port: int = 8788
    access_token: str = ""


@dataclass(frozen=True)
class AppConfig:
    usage: UsageConfig = field(default_factory=UsageConfig)
    weather: WeatherConfig = field(default_factory=WeatherConfig)
    oracle_cost: OracleCostConfig = field(default_factory=OracleCostConfig)
    server: RemoteDisplayConfig = field(default_factory=RemoteDisplayConfig)


def load_config(path: Path) -> AppConfig:
    try:
        data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"config file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"config is not valid JSON: line {exc.lineno}, column {exc.colno}") from exc
    except OSError as exc:
        raise ValueError(f"config file is not readable: {exc.__class__.__name__}") from exc
    if not isinstance(data, dict):
        raise ValueError("config root must be an object")
    return parse_config(data)


def parse_config(data: Mapping[str, Any]) -> AppConfig:
    _reject_unknown(data, {"usage", "weather", "oracle_cost", "server"}, "config")
    usage_data = _object(data.get("usage"), "usage")
    weather_data = _object(data.get("weather"), "weather")
    oracle_data = _object(data.get("oracle_cost"), "oracle_cost")
    server_data = _object(data.get("server"), "server")

    _reject_unknown(
        usage_data,
        {"refresh_seconds", "claude_enabled", "codex_enabled", "gemini_enabled"},
        "usage",
    )
    usage = UsageConfig(
        refresh_seconds=_bounded_int(usage_data.get("refresh_seconds", 1800), "usage.refresh_seconds", 60, 86400),
        claude_enabled=_bool(usage_data.get("claude_enabled", True), "usage.claude_enabled"),
        codex_enabled=_bool(usage_data.get("codex_enabled", True), "usage.codex_enabled"),
        gemini_enabled=_bool(usage_data.get("gemini_enabled", False), "usage.gemini_enabled"),
    )

    _reject_unknown(
        weather_data,
        {"enabled", "location", "latitude", "longitude", "refresh_seconds"},
        "weather",
    )
    latitude = _optional_float(weather_data.get("latitude"), "weather.latitude", -90.0, 90.0)
    longitude = _optional_float(weather_data.get("longitude"), "weather.longitude", -180.0, 180.0)
    if (latitude is None) != (longitude is None):
        raise ValueError("weather.latitude and weather.longitude must be configured together")
    weather = WeatherConfig(
        enabled=_bool(weather_data.get("enabled", False), "weather.enabled"),
        location=_string(weather_data.get("location", ""), "weather.location").strip(),
        latitude=latitude,
        longitude=longitude,
        refresh_seconds=_bounded_int(
            weather_data.get("refresh_seconds", 1800), "weather.refresh_seconds", 300, 86400
        ),
    )
    if weather.enabled and not weather.location and weather.latitude is None:
        raise ValueError("weather.location or weather coordinates are required when weather is enabled")

    _reject_unknown(
        oracle_data,
        {"enabled", "config_file", "profile", "currency", "refresh_hour"},
        "oracle_cost",
    )
    oracle_cost = OracleCostConfig(
        enabled=_bool(oracle_data.get("enabled", False), "oracle_cost.enabled"),
        config_file=_string(oracle_data.get("config_file", "~/.oci/config"), "oracle_cost.config_file").strip()
        or "~/.oci/config",
        profile=_string(oracle_data.get("profile", "DEFAULT"), "oracle_cost.profile").strip() or "DEFAULT",
        currency=_string(oracle_data.get("currency", "USD"), "oracle_cost.currency").strip().upper() or "USD",
        refresh_hour=_bounded_int(oracle_data.get("refresh_hour", 0), "oracle_cost.refresh_hour", 0, 23),
    )

    _reject_unknown(server_data, {"host", "port", "access_token"}, "server")
    server = RemoteDisplayConfig(
        host=_string(server_data.get("host", "0.0.0.0"), "server.host").strip() or "0.0.0.0",
        port=_bounded_int(server_data.get("port", 8788), "server.port", 1, 65535),
        access_token=_string(server_data.get("access_token", ""), "server.access_token"),
    )
    return AppConfig(usage=usage, weather=weather, oracle_cost=oracle_cost, server=server)


def _object(value: Any, name: str) -> Mapping[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be an object")
    return value


def _reject_unknown(data: Mapping[str, Any], allowed: set[str], name: str) -> None:
    unknown = sorted(str(key) for key in data if key not in allowed)
    if unknown:
        raise ValueError(f"{name} contains unknown field(s): {', '.join(unknown)}")


def _string(value: Any, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    return value


def _bool(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    raise ValueError(f"{name} must be a boolean")


def _bounded_int(value: Any, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def _optional_float(value: Any, name: str, minimum: float, maximum: float) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    number = float(value)
    if not minimum <= number <= maximum:
        raise ValueError(f"{name} must be between {minimum:g} and {maximum:g}")
    return number
