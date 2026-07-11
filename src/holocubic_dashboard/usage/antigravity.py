from __future__ import annotations

import json
from datetime import datetime
import re
import ssl
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence
import urllib.error
import urllib.request

from .base import UsageProvider, UsageReport, UsageWindow


ANTIGRAVITY_QUOTA_PATH = "/exa.language_server_pb.LanguageServerService/RetrieveUserQuotaSummary"


class AntigravityUsageError(RuntimeError):
    pass


RequestJson = Callable[[bool], Mapping[str, Any]]
PortLocator = Callable[[], int]


class AntigravityUsageProvider(UsageProvider):
    name = "gemini"

    def __init__(
        self,
        user_data_dir: Optional[Path] = None,
        logs_dir: Optional[Path] = None,
        request_json: Optional[RequestJson] = None,
        port_locator: Optional[PortLocator] = None,
        timeout_seconds: float = 8.0,
    ) -> None:
        self.user_data_dir = (
            Path(user_data_dir).expanduser()
            if user_data_dir is not None
            else Path.home() / "Library" / "Application Support" / "Antigravity"
        )
        self.logs_dir = (
            Path(logs_dir).expanduser() if logs_dir is not None else Path.home() / "Library" / "Logs" / "Antigravity"
        )
        self._request_json = request_json
        self._port_locator = port_locator
        self.timeout_seconds = timeout_seconds

    def fetch(self) -> UsageReport:
        updated_at = datetime.now()
        try:
            payload = self._request_json(True) if self._request_json else self._fetch_first_available_quota_json()
            return self._parse_usage(payload, updated_at=updated_at)
        except AntigravityUsageError as exc:
            return UsageReport(provider=self.name, updated_at=updated_at, error=str(exc))
        except Exception as exc:
            return UsageReport(
                provider=self.name,
                updated_at=updated_at,
                error=f"Antigravity usage failed: {exc.__class__.__name__}",
            )

    def _locate_antigravity_port(self) -> int:
        ports = self._locate_antigravity_ports()
        if ports:
            return ports[0]
        raise AntigravityUsageError("Antigravity is not running; open /Applications/Antigravity.app")

    def _locate_antigravity_ports(self) -> list[int]:
        if self._port_locator:
            return [self._port_locator()]

        ports = []
        for finder in (self._port_from_devtools_target, self._port_from_main_log, self._port_from_language_server_log):
            port = finder()
            if port is not None and port not in ports:
                ports.append(port)
        return ports

    def _fetch_first_available_quota_json(self) -> Mapping[str, Any]:
        errors = []
        for port in self._locate_antigravity_ports():
            try:
                return self._fetch_quota_json(port)
            except AntigravityUsageError as exc:
                errors.append(str(exc))
        if errors:
            raise AntigravityUsageError(errors[-1])
        raise AntigravityUsageError("Antigravity is not running; open /Applications/Antigravity.app")

    def _port_from_devtools_target(self) -> Optional[int]:
        active_port_path = self.user_data_dir / "DevToolsActivePort"
        try:
            raw_port = active_port_path.read_text(encoding="utf-8").splitlines()[0].strip()
            devtools_port = int(raw_port)
        except (FileNotFoundError, IndexError, OSError, ValueError):
            return None

        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{devtools_port}/json/list",
                timeout=self.timeout_seconds,
            ) as response:
                body = response.read()
        except (OSError, urllib.error.URLError):
            return None

        try:
            targets = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(targets, list):
            return None

        for target in targets:
            if not isinstance(target, Mapping) or target.get("type") != "page":
                continue
            url = target.get("url")
            if not isinstance(url, str):
                continue
            port = _parse_local_antigravity_port(url)
            if port is not None:
                return port
        return None

    def _port_from_main_log(self) -> Optional[int]:
        return _last_port_in_file(self.logs_dir / "main.log", r"Local:\s+https://127\.0\.0\.1:(\d+)/")

    def _port_from_language_server_log(self) -> Optional[int]:
        return _last_port_in_file(
            self.logs_dir / "language_server.log",
            r"listening on .* port at (\d+) for HTTPS",
        )

    def _fetch_quota_json(self, port: int) -> Mapping[str, Any]:
        csrf_token = self._read_csrf_token(port)
        body = encode_grpc_web_json({"forceRefresh": True})
        request = urllib.request.Request(
            f"https://127.0.0.1:{port}{ANTIGRAVITY_QUOTA_PATH}",
            data=body,
            method="POST",
            headers={
                "Accept": "application/grpc-web+json",
                "Content-Type": "application/grpc-web+json",
                "User-Agent": "holocubic-ai-dashboard/0.2",
                "x-codeium-csrf-token": csrf_token,
                "X-Grpc-Web": "1",
            },
        )
        context = ssl._create_unverified_context()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds, context=context) as response:
                response_body = response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 401 or exc.code == 403:
                raise AntigravityUsageError("Antigravity quota auth was rejected; refresh Antigravity login") from exc
            if exc.code == 429:
                raise AntigravityUsageError("Antigravity quota is rate limited; retry later") from exc
            raise AntigravityUsageError(f"Antigravity quota API returned HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise AntigravityUsageError("Antigravity local quota request failed") from exc

        return decode_grpc_web_json(response_body)

    def _read_csrf_token(self, port: int) -> str:
        request = urllib.request.Request(
            f"https://127.0.0.1:{port}/",
            headers={"User-Agent": "holocubic-ai-dashboard/0.2"},
        )
        context = ssl._create_unverified_context()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds, context=context) as response:
                html = response.read().decode("utf-8", errors="replace")
        except urllib.error.URLError as exc:
            raise AntigravityUsageError("Antigravity local app config request failed") from exc

        match = re.search(r'"csrfToken":"([^"]+)"', html)
        if not match:
            raise AntigravityUsageError("Antigravity local CSRF token was not found")
        return match.group(1)

    def _parse_usage(self, payload: Mapping[str, Any], updated_at: datetime) -> UsageReport:
        response = payload.get("response")
        if not isinstance(response, Mapping):
            raise AntigravityUsageError("Antigravity quota response has no response object")

        groups = response.get("groups")
        if not isinstance(groups, Sequence) or isinstance(groups, (str, bytes)):
            raise AntigravityUsageError("Antigravity quota response has no groups")

        group = _find_group(groups, "Gemini Models")
        if group is None:
            raise AntigravityUsageError("Antigravity quota response has no Gemini Models group")

        buckets = group.get("buckets")
        if not isinstance(buckets, Sequence) or isinstance(buckets, (str, bytes)):
            raise AntigravityUsageError("Antigravity Gemini quota group has no buckets")

        windows = []
        for bucket in buckets:
            if not isinstance(bucket, Mapping):
                continue
            window = _parse_bucket(bucket)
            if window is not None:
                windows.append(window)

        windows.sort(key=_window_sort_key)
        if not windows:
            raise AntigravityUsageError("Antigravity Gemini quota group has no usable buckets")

        return UsageReport(
            provider=self.name,
            windows=tuple(windows),
            updated_at=updated_at,
            identity_label="Gemini Models",
        )


def encode_grpc_web_json(payload: Mapping[str, Any]) -> bytes:
    message = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return b"\x00" + len(message).to_bytes(4, "big") + message


def decode_grpc_web_json(body: bytes) -> Mapping[str, Any]:
    messages = []
    offset = 0
    while offset + 5 <= len(body):
        flags = body[offset]
        length = int.from_bytes(body[offset + 1 : offset + 5], "big")
        payload_start = offset + 5
        payload_end = payload_start + length
        if payload_end > len(body):
            break
        payload = body[payload_start:payload_end]
        offset = payload_end
        if flags & 0x80:
            continue
        messages.append(payload)

    if messages:
        raw_json = messages[0]
    else:
        raw_json = body.strip()

    try:
        data = json.loads(raw_json.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AntigravityUsageError("Antigravity quota response is not valid JSON") from exc

    if not isinstance(data, Mapping):
        raise AntigravityUsageError("Antigravity quota response is not an object")
    return data


def _find_group(groups: Sequence[Any], display_name: str) -> Optional[Mapping[str, Any]]:
    target = display_name.lower()
    for group in groups:
        if not isinstance(group, Mapping):
            continue
        name = group.get("displayName")
        if isinstance(name, str) and name.lower() == target:
            return group
    for group in groups:
        if not isinstance(group, Mapping):
            continue
        name = group.get("displayName")
        if isinstance(name, str) and "gemini" in name.lower():
            return group
    return None


def _parse_bucket(bucket: Mapping[str, Any]) -> Optional[UsageWindow]:
    remaining_fraction = _to_float(bucket.get("remainingFraction"))
    remaining_percent = None if remaining_fraction is None else _bounded_percent(remaining_fraction * 100.0)
    used_percent = None if remaining_percent is None else _bounded_percent(100.0 - remaining_percent)
    reset_at = _parse_reset_at(bucket.get("resetTime"))
    label, seconds = _bucket_label_and_seconds(bucket)

    if remaining_percent is None and used_percent is None and reset_at is None:
        return None

    return UsageWindow(
        label=label,
        remaining_percent=remaining_percent,
        used_percent=used_percent,
        resets_at=reset_at,
        limit_window_seconds=seconds,
    )


def _bucket_label_and_seconds(bucket: Mapping[str, Any]) -> tuple[str, Optional[int]]:
    raw_window = bucket.get("window")
    bucket_id = bucket.get("bucketId")
    display_name = bucket.get("displayName")
    text = " ".join(str(value).lower() for value in (raw_window, bucket_id, display_name) if value)
    if "5h" in text or "five hour" in text:
        return "5H", 18_000
    if "weekly" in text or "week" in text:
        return "7D", 604_800
    if isinstance(display_name, str) and display_name:
        return display_name, None
    return "Quota", None


def _window_sort_key(window: UsageWindow) -> int:
    if window.label.upper() == "5H":
        return 0
    if window.label.upper() == "7D":
        return 1
    return 2


def _parse_local_antigravity_port(url: str) -> Optional[int]:
    match = re.search(r"^https://127\.0\.0\.1:(\d+)(?:/|$)", url)
    if not match:
        return None
    return _to_int(match.group(1))


def _last_port_in_file(path: Path, pattern: str) -> Optional[int]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    matches = re.findall(pattern, text)
    if not matches:
        return None
    return _to_int(matches[-1])


def _parse_reset_at(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo is not None else parsed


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
