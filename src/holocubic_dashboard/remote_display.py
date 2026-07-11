from __future__ import annotations

import hmac
import json
import threading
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
_USAGE_FIELDS = ("status", "five_hour_percent", "weekly_percent", "updated_at", "stale", "plan_type")
_ORACLE_FIELDS = ("status", "currency", "yesterday_amount", "month_to_date_amount", "updated_at", "stale")
_WEATHER_FIELDS = ("status", "location", "temperature_c", "condition", "updated_at", "stale")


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


class RemoteDisplayServer:
    def __init__(self, config: RemoteDisplayConfig, status_file: Path) -> None:
        self.config = config
        self.status_file = status_file
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def port(self) -> int:
        if self._httpd is None:
            return self.config.port
        return int(self._httpd.server_address[1])

    def start(self) -> None:
        handler = _build_handler(self.config.access_token, self.status_file)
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


def _build_handler(access_token: str, status_file: Path) -> type[BaseHTTPRequestHandler]:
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
