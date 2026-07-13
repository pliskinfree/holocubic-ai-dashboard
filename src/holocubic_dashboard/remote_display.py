from __future__ import annotations

import hmac
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping, Optional

from holocubic_dashboard.config import RemoteDisplayConfig

SCHEMA_VERSION = 1
SERVICE_NAME = "holocubic-ai-dashboard"

# Field whitelists for the LAN-facing API. status.json additionally carries
# pid, hardware paths, raw provider errors, and identity labels; those must
# never leave the machine, so payloads are built by picking known-safe fields
# rather than deleting known-bad ones.
_USAGE_FIELDS = (
    "status",
    "five_hour_percent",
    "weekly_percent",
    "five_hour_resets_at",
    "weekly_resets_at",
    "updated_at",
    "stale",
    "plan_type",
)
_ORACLE_FIELDS = ("status", "currency", "yesterday_amount", "month_to_date_amount", "updated_at", "stale")
_WEATHER_FIELDS = ("status", "location", "temperature_c", "condition", "updated_at", "stale")
_ACTIVITY_STATES = {"idle", "thinking", "working", "waiting", "complete", "error"}
_ACTIVITY_EVENTS = {
    "idle",
    "prompt",
    "tool_start",
    "tool_done",
    "permission",
    "notification",
    "stop",
    "failure",
}
_ACTIVITY_TOOLS = {"shell", "edit", "tool", "other"}
_ACTIVITY_PRIORITY = {
    "error": 5,
    "waiting": 4,
    "working": 3,
    "thinking": 2,
    "complete": 1,
    "idle": 0,
}


def build_remote_status_payload(raw: Mapping[str, Any]) -> dict[str, Any]:
    service = _section(raw, "service")
    usage = _section(raw, "usage")
    return {
        "ok": True,
        "schema_version": SCHEMA_VERSION,
        "updated_at": raw.get("updated_at"),
        "service": {"status": str(service.get("status") or "unknown")},
        "usage": {
            provider: _pick(usage.get(provider), _USAGE_FIELDS)
            for provider in ("claude", "codex", "gemini")
        },
        "oracle_cost": _pick(raw.get("oracle_cost"), _ORACLE_FIELDS),
        "weather": _pick(raw.get("weather"), _WEATHER_FIELDS),
    }


def load_remote_status_payload(status_file: Path) -> tuple[int, dict[str, Any]]:
    try:
        raw = json.loads(status_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 503, _status_unavailable()
    if not isinstance(raw, dict):
        return 503, _status_unavailable()
    return 200, build_remote_status_payload(raw)


def build_remote_activity_payload(
    raw: Mapping[str, Any], *, now_epoch: Optional[float] = None
) -> dict[str, Any]:
    now = time.time() if now_epoch is None else now_epoch
    sessions = raw.get("sessions")
    candidates: list[Mapping[str, Any]] = []
    if isinstance(sessions, Mapping):
        for value in sessions.values():
            if not isinstance(value, Mapping):
                continue
            state = value.get("state")
            if state not in _ACTIVITY_STATES:
                continue
            try:
                expires_at = float(value.get("expires_at_epoch") or 0)
            except (TypeError, ValueError):
                continue
            if expires_at > now:
                candidates.append(value)

    revision = raw.get("revision")
    revision = (
        revision
        if isinstance(revision, int) and not isinstance(revision, bool) and revision >= 0
        else 0
    )
    selected = max(candidates, key=_activity_sort_key, default=None)
    aggregate = _activity_session_payload(
        selected,
        source=str(selected.get("source")) if selected is not None else "codex",
        active_sessions=len(candidates),
    )
    return {
        "ok": True,
        "schema_version": SCHEMA_VERSION,
        "revision": revision,
        **aggregate,
        "sources": {
            source: _activity_session_payload(
                max(
                    (item for item in candidates if item.get("source") == source),
                    key=_activity_sort_key,
                    default=None,
                ),
                source=source,
                active_sessions=sum(1 for item in candidates if item.get("source") == source),
            )
            for source in ("claude", "codex")
        },
    }


def load_remote_activity_payload(activity_file: Path) -> tuple[int, dict[str, Any]]:
    try:
        raw = json.loads(activity_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, Mapping):
        raw = {}
    return 200, build_remote_activity_payload(raw)


def _status_unavailable() -> dict[str, Any]:
    return {"ok": False, "schema_version": SCHEMA_VERSION, "error": "status_unavailable"}


def _section(raw: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    value = raw.get(name)
    return value if isinstance(value, Mapping) else {}


def _pick(section: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    data = section if isinstance(section, Mapping) else {}
    picked = {name: data.get(name) for name in fields}
    if not picked.get("status"):
        picked["status"] = "waiting"
    picked["stale"] = bool(picked.get("stale"))
    return picked


def _safe_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _activity_sort_key(item: Mapping[str, Any]) -> tuple[int, float]:
    return (
        _ACTIVITY_PRIORITY.get(str(item.get("state")), 0),
        _safe_float(item.get("updated_at_epoch")),
    )


def _activity_session_payload(
    session: Optional[Mapping[str, Any]], *, source: str, active_sessions: int
) -> dict[str, Any]:
    safe_source = source if source in {"claude", "codex"} else "codex"
    if session is None:
        return {
            "state": "idle",
            "source": safe_source,
            "event": "idle",
            "tool_kind": None,
            "project": None,
            "updated_at": None,
            "active_sessions": active_sessions,
        }
    event = session.get("event")
    tool_kind = session.get("tool_kind")
    updated_at = session.get("updated_at")
    return {
        "state": str(session.get("state")),
        "source": safe_source,
        "event": event if event in _ACTIVITY_EVENTS else "idle",
        "tool_kind": tool_kind if tool_kind in _ACTIVITY_TOOLS else None,
        "project": _safe_project(session.get("project")),
        "updated_at": updated_at if isinstance(updated_at, str) and len(updated_at) <= 64 else None,
        "active_sessions": active_sessions,
    }


def _safe_project(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    cleaned = "".join(character for character in value if character.isalnum() or character in "_-")[:24]
    return cleaned or None


class RemoteDisplayServer:
    def __init__(
        self,
        config: RemoteDisplayConfig,
        status_file: Path,
        activity_file: Optional[Path] = None,
    ) -> None:
        self.config = config
        self.status_file = status_file
        self.activity_file = activity_file or status_file.with_name("activity.json")
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def port(self) -> int:
        if self._httpd is None:
            return self.config.port
        return int(self._httpd.server_address[1])

    def start(self) -> None:
        handler = _build_handler(self.config.access_token, self.status_file, self.activity_file)
        httpd = ThreadingHTTPServer((self.config.host, self.config.port), handler)
        httpd.daemon_threads = True
        thread = threading.Thread(target=httpd.serve_forever, name="remote-display-http", daemon=True)
        self._httpd = httpd
        self._thread = thread
        thread.start()

    def stop(self) -> None:
        if self._httpd is None:
            return
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._httpd = None
        self._thread = None


def _build_handler(
    access_token: str, status_file: Path, activity_file: Path
) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (stdlib naming)
            path = self.path.split("?", 1)[0].rstrip("/") or "/"
            if path == "/health":
                _send_json(self, 200, {"ok": True, "service": SERVICE_NAME, "schema_version": SCHEMA_VERSION})
                return
            if path == "/v1/status":
                if not self._authorized():
                    _send_json(self, 401, {"ok": False, "error": "unauthorized"})
                    return
                status, payload = load_remote_status_payload(status_file)
                _send_json(self, status, payload)
                return
            if path == "/v1/activity":
                if not self._authorized():
                    _send_json(self, 401, {"ok": False, "error": "unauthorized"})
                    return
                status, payload = load_remote_activity_payload(activity_file)
                _send_json(self, status, payload)
                return
            _send_json(self, 404, {"ok": False, "error": "not_found"})

        def _authorized(self) -> bool:
            if not access_token:
                return True
            header = self.headers.get("Authorization", "")
            expected = f"Bearer {access_token}"
            return hmac.compare_digest(header.encode("utf-8"), expected.encode("utf-8"))

        def log_message(self, format: str, *args: Any) -> None:
            # Devices poll every few seconds; per-request stderr logging would
            # flood the service log. Failures surface in responses instead.
            return

    for method in ("POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"):
        setattr(Handler, f"do_{method}", _method_not_allowed)
    return Handler


def _method_not_allowed(handler: BaseHTTPRequestHandler) -> None:
    _send_json(handler, 405, {"ok": False, "error": "method_not_allowed"})


def _send_json(handler: BaseHTTPRequestHandler, status: int, payload: Mapping[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=True).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)
