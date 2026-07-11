from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
import json
import time
from typing import Any, Callable, Optional
from urllib.parse import urlencode
from urllib.request import urlopen

from holocubic_dashboard.config import WeatherConfig


JsonOpener = Callable[[str, float], Any]


@dataclass(frozen=True)
class WeatherSnapshot:
    location: str
    temperature_c: Optional[float] = None
    apparent_temperature_c: Optional[float] = None
    weather_code: Optional[int] = None
    wind_speed_kmh: Optional[float] = None
    updated_at: datetime = datetime.min
    error: Optional[str] = None
    stale: bool = False


class WeatherManager:
    def __init__(
        self,
        config: WeatherConfig,
        opener: JsonOpener = None,
        timeout_seconds: float = 6.0,
    ) -> None:
        self.config = config
        self.opener = opener or _fetch_json
        self.timeout_seconds = timeout_seconds
        self.refresh_seconds = max(300, int(config.refresh_seconds))
        self._snapshot: Optional[WeatherSnapshot] = None
        self._next_refresh_at = 0.0

    @property
    def snapshot(self) -> Optional[WeatherSnapshot]:
        return self._snapshot

    def refresh_if_due(self, force: bool = False) -> bool:
        now = time.monotonic()
        if not force and now < self._next_refresh_at:
            return False

        self._snapshot = self._merge_with_existing(self.fetch())
        self._next_refresh_at = time.monotonic() + self.refresh_seconds
        return True

    def fetch(self) -> WeatherSnapshot:
        try:
            latitude, longitude, label = self._resolve_location()
            params = urlencode(
                {
                    "latitude": latitude,
                    "longitude": longitude,
                    "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
                    "timezone": "auto",
                }
            )
            payload = self.opener(f"https://api.open-meteo.com/v1/forecast?{params}", self.timeout_seconds)
            current = payload.get("current", {})
            return WeatherSnapshot(
                location=label,
                temperature_c=_optional_number(current.get("temperature_2m")),
                apparent_temperature_c=_optional_number(current.get("apparent_temperature")),
                weather_code=_optional_int(current.get("weather_code")),
                wind_speed_kmh=_optional_number(current.get("wind_speed_10m")),
                updated_at=datetime.now(),
            )
        except Exception as exc:
            return WeatherSnapshot(
                location=self.config.location or "Weather",
                updated_at=datetime.now(),
                error=str(exc),
            )

    def _resolve_location(self) -> tuple[float, float, str]:
        if self.config.latitude is not None and self.config.longitude is not None:
            return self.config.latitude, self.config.longitude, self.config.location or "Local"

        location = self.config.location.strip()
        if not location:
            raise ValueError("weather location is not configured")
        params = urlencode({"name": location, "count": 1, "language": "en", "format": "json"})
        payload = self.opener(f"https://geocoding-api.open-meteo.com/v1/search?{params}", self.timeout_seconds)
        results = payload.get("results") or []
        if not results:
            raise ValueError(f"weather location not found: {location}")

        first = results[0]
        label_parts = [str(first.get("name") or location)]
        admin = first.get("admin1")
        country = first.get("country_code") or first.get("country")
        if admin:
            label_parts.append(str(admin))
        if country:
            label_parts.append(str(country))
        return float(first["latitude"]), float(first["longitude"]), ", ".join(label_parts)

    def _merge_with_existing(self, snapshot: WeatherSnapshot) -> WeatherSnapshot:
        if not snapshot.error:
            return snapshot
        if self._snapshot is None or self._snapshot.temperature_c is None:
            return snapshot
        return replace(self._snapshot, error=snapshot.error, stale=True)


def weather_condition(code: Optional[int]) -> str:
    if code is None:
        return "Weather"
    if code == 0:
        return "Clear"
    if code in {1, 2}:
        return "Partly cloudy"
    if code == 3:
        return "Cloudy"
    if code in {45, 48}:
        return "Fog"
    if code in {51, 53, 55, 56, 57}:
        return "Drizzle"
    if code in {61, 63, 65, 66, 67, 80, 81, 82}:
        return "Rain"
    if code in {71, 73, 75, 77, 85, 86}:
        return "Snow"
    if code in {95, 96, 99}:
        return "Storm"
    return "Weather"


def _fetch_json(url: str, timeout_seconds: float) -> Any:
    with urlopen(url, timeout=timeout_seconds) as response:
        return json.loads(response.read().decode("utf-8"))


def _optional_number(value: Any) -> Optional[float]:
    if value is None:
        return None
    return float(value)


def _optional_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    return int(value)
