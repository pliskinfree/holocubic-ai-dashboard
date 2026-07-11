from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any, Callable, Mapping, Optional
import urllib.error
import urllib.request

from .base import UsageProvider, UsageReport, UsageWindow


CODEX_USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"


class CodexUsageError(RuntimeError):
    pass


RequestJson = Callable[[str], Mapping[str, Any]]


class CodexUsageProvider(UsageProvider):
    name = "codex"

    def __init__(
        self,
        auth_path: Optional[Path] = None,
        request_json: Optional[RequestJson] = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        self.auth_path = Path(auth_path).expanduser() if auth_path is not None else Path.home() / ".codex" / "auth.json"
        self._request_json = request_json
        self.timeout_seconds = timeout_seconds

    def fetch(self) -> UsageReport:
        updated_at = datetime.now()
        try:
            access_token = self._read_access_token()
            payload = self._request_json(access_token) if self._request_json else self._fetch_usage_json(access_token)
            return self._parse_usage(payload, updated_at=updated_at)
        except CodexUsageError as exc:
            return UsageReport(provider=self.name, updated_at=updated_at, error=str(exc))
        except Exception as exc:
            return UsageReport(
                provider=self.name,
                updated_at=updated_at,
                error=f"Codex usage failed: {exc.__class__.__name__}",
            )

    def _read_access_token(self) -> str:
        try:
            raw = self.auth_path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise CodexUsageError("Codex auth file not found; open Codex or run codex login first") from exc
        except OSError as exc:
            raise CodexUsageError(f"Codex auth file is not readable: {exc.__class__.__name__}") from exc

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CodexUsageError("Codex auth file is not valid JSON") from exc

        tokens = data.get("tokens")
        if not isinstance(tokens, Mapping):
            raise CodexUsageError("Codex auth tokens are missing")

        access_token = tokens.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise CodexUsageError("Codex access token is missing")
        return access_token

    def _fetch_usage_json(self, access_token: str) -> Mapping[str, Any]:
        request = urllib.request.Request(
            CODEX_USAGE_URL,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {access_token}",
                "User-Agent": "holocubic-ai-dashboard/0.2",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 401 or exc.code == 403:
                raise CodexUsageError("Codex usage auth was rejected; refresh Codex login") from exc
            if exc.code == 429:
                raise CodexUsageError("Codex usage is rate limited; retry later") from exc
            raise CodexUsageError(f"Codex usage API returned HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise CodexUsageError("Codex usage request failed") from exc

        try:
            decoded = body.decode("utf-8")
            data = json.loads(decoded)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CodexUsageError("Codex usage response is not valid JSON") from exc

        if not isinstance(data, Mapping):
            raise CodexUsageError("Codex usage response is not an object")
        return data

    def _parse_usage(self, payload: Mapping[str, Any], updated_at: datetime) -> UsageReport:
        rate_limit = payload.get("rate_limit")
        if not isinstance(rate_limit, Mapping):
            raise CodexUsageError("Codex usage response has no rate_limit object")

        windows = []
        for key, fallback_label in (("primary_window", "5H"), ("secondary_window", "7D")):
            raw_window = rate_limit.get(key)
            if isinstance(raw_window, Mapping):
                window = _parse_window(raw_window, fallback_label)
                if window is not None:
                    windows.append(window)

        if not windows:
            raise CodexUsageError("Codex usage response has no usable windows")

        plan_type = payload.get("plan_type")
        return UsageReport(
            provider=self.name,
            windows=tuple(windows),
            updated_at=updated_at,
            plan_type=plan_type if isinstance(plan_type, str) else None,
        )


def _parse_window(raw_window: Mapping[str, Any], fallback_label: str) -> Optional[UsageWindow]:
    used_percent = _bounded_percent(_to_float(raw_window.get("used_percent")))
    remaining_percent = None if used_percent is None else _bounded_percent(100.0 - used_percent)
    reset_at = _parse_reset_at(raw_window.get("reset_at"))
    limit_window_seconds = _to_int(raw_window.get("limit_window_seconds"))
    label = _window_label(limit_window_seconds, fallback_label)

    if used_percent is None and remaining_percent is None and reset_at is None:
        return None

    return UsageWindow(
        label=label,
        remaining_percent=remaining_percent,
        used_percent=used_percent,
        resets_at=reset_at,
        limit_window_seconds=limit_window_seconds,
    )


def _window_label(seconds: Optional[int], fallback_label: str) -> str:
    if seconds == 18_000:
        return "5H"
    if seconds == 604_800:
        return "7D"
    if seconds and seconds % 86_400 == 0:
        return f"{seconds // 86_400}D"
    if seconds and seconds % 3_600 == 0:
        return f"{seconds // 3_600}H"
    return fallback_label


def _parse_reset_at(value: Any) -> Optional[datetime]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value))
        except (OSError, OverflowError, ValueError):
            return None
    if isinstance(value, str) and value:
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError:
            return None
        return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo is not None else parsed
    return None


def _to_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> Optional[int]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _bounded_percent(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    return max(0.0, min(100.0, value))
