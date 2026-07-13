from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any, Mapping, Optional

from .oracle_cost import OracleCostSnapshot
from .usage.base import UsageReport, UsageWindow
from .weather import WeatherSnapshot, weather_condition


def write_status_snapshot(
    path: Path,
    *,
    service_status: str,
    usage_reports: Mapping[str, UsageReport],
    weather: Optional[WeatherSnapshot],
    oracle_cost: Optional[OracleCostSnapshot],
    updated_at: Optional[datetime] = None,
) -> None:
    payload = build_status_snapshot(
        service_status=service_status,
        usage_reports=usage_reports,
        weather=weather,
        oracle_cost=oracle_cost,
        updated_at=updated_at,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.tmp")
    temp_path.write_text(json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True), encoding="utf-8")
    temp_path.replace(path)


def build_status_snapshot(
    *,
    service_status: str,
    usage_reports: Mapping[str, UsageReport],
    weather: Optional[WeatherSnapshot],
    oracle_cost: Optional[OracleCostSnapshot],
    updated_at: Optional[datetime] = None,
) -> dict[str, Any]:
    now = updated_at or datetime.now().astimezone()
    return {
        "updated_at": _datetime_to_json(now),
        "service": {"status": service_status},
        "usage": {
            provider: _usage_report_payload(usage_reports.get(provider))
            for provider in ("claude", "codex", "gemini")
        },
        "oracle_cost": _oracle_cost_payload(oracle_cost),
        "weather": _weather_payload(weather),
    }


def _usage_report_payload(report: Optional[UsageReport]) -> dict[str, Any]:
    if report is None:
        return _empty_status()
    five_hour = _find_usage_window(report, ("5H", "5 HOUR", "FIVE"))
    weekly = _find_usage_window(report, ("7D", "7 DAY", "WEEK"))
    return {
        "status": _status_label(report.error, report.stale, bool(report.windows)),
        "five_hour_percent": _percent(five_hour.remaining_percent if five_hour else None),
        "weekly_percent": _percent(weekly.remaining_percent if weekly else None),
        "five_hour_resets_at": _datetime_to_json(five_hour.resets_at if five_hour else None),
        "weekly_resets_at": _datetime_to_json(weekly.resets_at if weekly else None),
        "updated_at": _datetime_to_json(report.updated_at),
        "stale": report.stale,
        "plan_type": _safe_plan(report.plan_type),
    }


def _oracle_cost_payload(snapshot: Optional[OracleCostSnapshot]) -> dict[str, Any]:
    if snapshot is None:
        return {
            "status": "waiting", "currency": None, "yesterday_amount": None,
            "month_to_date_amount": None, "updated_at": None, "stale": False,
        }
    return {
        "status": _status_label(snapshot.error, snapshot.stale, snapshot.amount is not None),
        "currency": snapshot.currency,
        "yesterday_amount": _money(snapshot.yesterday_amount),
        "month_to_date_amount": _money(snapshot.amount),
        "updated_at": _datetime_to_json(snapshot.updated_at),
        "stale": snapshot.stale,
    }


def _weather_payload(snapshot: Optional[WeatherSnapshot]) -> dict[str, Any]:
    if snapshot is None:
        return {
            "status": "waiting", "location": None, "temperature_c": None,
            "condition": None, "updated_at": None, "stale": False,
        }
    return {
        "status": _status_label(snapshot.error, snapshot.stale, snapshot.temperature_c is not None),
        "location": snapshot.location[:100],
        "temperature_c": None if snapshot.temperature_c is None else round(float(snapshot.temperature_c), 1),
        "condition": weather_condition(snapshot.weather_code),
        "updated_at": _datetime_to_json(snapshot.updated_at),
        "stale": snapshot.stale,
    }


def _empty_status() -> dict[str, Any]:
    return {
        "status": "waiting", "five_hour_percent": None, "weekly_percent": None,
        "five_hour_resets_at": None, "weekly_resets_at": None,
        "updated_at": None, "stale": False, "plan_type": None,
    }


def _find_usage_window(report: UsageReport, needles: tuple[str, ...]) -> Optional[UsageWindow]:
    for window in report.windows:
        label = window.label.upper()
        if any(needle in label for needle in needles):
            return window
    return None


def _status_label(error: Optional[str], stale: bool, has_value: bool) -> str:
    if stale:
        return "stale"
    if error and not has_value:
        return "error"
    return "ok" if has_value else "waiting"


def _datetime_to_json(value: Optional[datetime]) -> Optional[str]:
    if value is None or value == datetime.min:
        return None
    return value.astimezone().isoformat()


def _percent(value: Optional[float]) -> Optional[int]:
    return None if value is None else int(round(max(0.0, min(100.0, value))))


def _money(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(float(value), 2)


def _safe_plan(value: Optional[str]) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text[:40] if text else None
