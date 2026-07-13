import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from holocubic_dashboard.config import RemoteDisplayConfig
from holocubic_dashboard.remote_display import (
    RemoteDisplayServer,
    build_remote_activity_payload,
    build_remote_status_payload,
    load_remote_activity_payload,
    load_remote_status_payload,
)


def sample_status() -> dict:
    return {
        "updated_at": "2026-07-11T18:24:21+08:00",
        "service": {"status": "running", "pid": 12345, "last_error": None},
        "hardware": {"status": "connected", "path": "DevSrvsID:1", "last_error": None},
        "usage": {
            "claude": {
                "status": "ok",
                "five_hour_percent": 79,
                "weekly_percent": 67,
                "five_hour_resets_at": "2026-07-12T01:30:00+08:00",
                "weekly_resets_at": "2026-07-16T08:00:00+08:00",
                "updated_at": "2026-07-11T18:22:16+08:00",
                "stale": False,
                "last_error": "secret detail",
                "identity_label": "user@example.com",
                "plan_type": "max",
            },
            "codex": {
                "status": "stale",
                "five_hour_percent": 96,
                "weekly_percent": 99,
                "updated_at": "2026-07-11T18:22:17+08:00",
                "stale": True,
                "last_error": "rate limited",
                "identity_label": None,
                "plan_type": "pro",
            },
            "gemini": {
                "status": "error",
                "five_hour_percent": None,
                "weekly_percent": None,
                "updated_at": None,
                "stale": False,
                "last_error": "Antigravity is not running; open /Applications/Antigravity.app",
                "identity_label": None,
                "plan_type": None,
            },
        },
        "oracle_cost": {
            "status": "ok",
            "currency": "USD",
            "yesterday_amount": 0.19,
            "month_to_date_amount": 0.69,
            "updated_at": "2026-07-11T00:00:00+08:00",
            "stale": False,
            "last_error": None,
        },
        "weather": {
            "status": "ok",
            "location": "Shanghai",
            "temperature_c": 29.1,
            "condition": "Cloudy",
            "updated_at": "2026-07-11T17:56:51+08:00",
            "stale": False,
            "last_error": None,
        },
    }


class BuildRemoteStatusPayloadTests(unittest.TestCase):
    def test_maps_all_sections(self) -> None:
        payload = build_remote_status_payload(sample_status())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["updated_at"], "2026-07-11T18:24:21+08:00")
        self.assertEqual(payload["service"], {"status": "running"})
        self.assertEqual(payload["usage"]["claude"]["five_hour_percent"], 79)
        self.assertEqual(payload["usage"]["claude"]["plan_type"], "max")
        self.assertEqual(payload["usage"]["claude"]["five_hour_resets_at"], "2026-07-12T01:30:00+08:00")
        self.assertEqual(payload["usage"]["claude"]["weekly_resets_at"], "2026-07-16T08:00:00+08:00")
        self.assertEqual(payload["usage"]["codex"]["status"], "stale")
        self.assertTrue(payload["usage"]["codex"]["stale"])
        self.assertIsNone(payload["usage"]["gemini"]["five_hour_percent"])
        self.assertEqual(payload["oracle_cost"]["month_to_date_amount"], 0.69)
        self.assertEqual(payload["weather"]["condition"], "Cloudy")

    def test_strips_sensitive_fields(self) -> None:
        text = json.dumps(build_remote_status_payload(sample_status()))
        for needle in (
            "pid",
            "hardware",
            "path",
            "last_error",
            "identity_label",
            "user@example.com",
            "Antigravity",
            "rate limited",
            "secret detail",
        ):
            self.assertNotIn(needle, text)

    def test_tolerates_missing_sections(self) -> None:
        payload = build_remote_status_payload({})
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["service"], {"status": "unknown"})
        self.assertEqual(payload["usage"]["claude"]["status"], "waiting")
        self.assertFalse(payload["usage"]["claude"]["stale"])
        self.assertEqual(payload["oracle_cost"]["status"], "waiting")
        self.assertEqual(payload["weather"]["status"], "waiting")


class LoadRemoteStatusPayloadTests(unittest.TestCase):
    def test_reads_valid_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            status_file = Path(temp_dir) / "status.json"
            status_file.write_text(json.dumps(sample_status()), encoding="utf-8")
            http_status, payload = load_remote_status_payload(status_file)
        self.assertEqual(http_status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["usage"]["codex"]["weekly_percent"], 99)

    def test_missing_empty_invalid_and_non_object_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            status_file = Path(temp_dir) / "status.json"
            for content in (None, "", "{not json", "[1, 2]"):
                if content is not None:
                    status_file.write_text(content, encoding="utf-8")
                with self.subTest(content=content):
                    http_status, payload = load_remote_status_payload(status_file)
                    self.assertEqual(http_status, 503)
                    self.assertFalse(payload["ok"])
                    self.assertEqual(payload["error"], "status_unavailable")
                    self.assertNotIn(str(status_file), json.dumps(payload))


class RemoteActivityPayloadTests(unittest.TestCase):
    def test_selects_highest_priority_live_session_and_strips_secrets(self) -> None:
        raw = {
            "revision": 7,
            "prompt": "top secret",
            "sessions": {
                "hash-a": {
                    "state": "thinking",
                    "source": "codex",
                    "event": "prompt",
                    "project": "safe-name",
                    "updated_at": "2026-07-13T01:00:00+08:00",
                    "updated_at_epoch": 90,
                    "expires_at_epoch": 200,
                    "tool_input": {"command": "rm private"},
                },
                "hash-b": {
                    "state": "working",
                    "source": "codex",
                    "event": "tool_start",
                    "tool_kind": "shell",
                    "project": "safe_name",
                    "updated_at": "2026-07-13T01:00:01+08:00",
                    "updated_at_epoch": 91,
                    "expires_at_epoch": 200,
                    "cwd": "/private/example/client",
                },
            },
        }
        payload = build_remote_activity_payload(raw, now_epoch=100)
        self.assertEqual(payload["state"], "working")
        self.assertEqual(payload["tool_kind"], "shell")
        self.assertEqual(payload["active_sessions"], 2)
        self.assertEqual(payload["sources"]["codex"]["state"], "working")
        self.assertEqual(payload["sources"]["claude"]["state"], "idle")
        text = json.dumps(payload)
        for secret in ("top secret", "rm private", "/private/example", "hash-a", "hash-b"):
            self.assertNotIn(secret, text)

    def test_missing_invalid_or_expired_activity_is_idle(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            activity_file = Path(temp_dir) / "activity.json"
            for content in (None, "not json", "[]"):
                if content is not None:
                    activity_file.write_text(content, encoding="utf-8")
                status, payload = load_remote_activity_payload(activity_file)
                self.assertEqual(status, 200)
                self.assertEqual(payload["state"], "idle")
                self.assertEqual(payload["active_sessions"], 0)
                self.assertEqual(payload["sources"]["claude"]["state"], "idle")
                self.assertEqual(payload["sources"]["codex"]["state"], "idle")

    def test_reports_claude_and_codex_independently(self) -> None:
        raw = {
            "revision": 9,
            "sessions": {
                "claude-hash": {
                    "state": "working",
                    "source": "claude",
                    "event": "tool_start",
                    "tool_kind": "edit",
                    "updated_at": "2026-07-13T02:00:00+08:00",
                    "updated_at_epoch": 101,
                    "expires_at_epoch": 200,
                },
                "codex-hash": {
                    "state": "thinking",
                    "source": "codex",
                    "event": "prompt",
                    "updated_at": "2026-07-13T01:59:59+08:00",
                    "updated_at_epoch": 100,
                    "expires_at_epoch": 200,
                },
            },
        }
        payload = build_remote_activity_payload(raw, now_epoch=110)
        self.assertEqual(payload["sources"]["claude"]["state"], "working")
        self.assertEqual(payload["sources"]["claude"]["tool_kind"], "edit")
        self.assertEqual(payload["sources"]["codex"]["state"], "thinking")
        self.assertEqual(payload["sources"]["claude"]["active_sessions"], 1)
        self.assertEqual(payload["sources"]["codex"]["active_sessions"], 1)


class RemoteDisplayServerTests(unittest.TestCase):
    def _start_server(self, token: str = "") -> tuple[RemoteDisplayServer, str, Path]:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        status_file = Path(temp_dir.name) / "status.json"
        status_file.write_text(json.dumps(sample_status()), encoding="utf-8")
        server = RemoteDisplayServer(
            RemoteDisplayConfig(host="127.0.0.1", port=0, access_token=token),
            status_file=status_file,
        )
        server.start()
        self.addCleanup(server.stop)
        return server, f"http://127.0.0.1:{server.port}", status_file

    def _get(self, url: str, token: Optional[str] = None) -> tuple[int, dict]:
        request = urllib.request.Request(url)
        if token is not None:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def test_health_endpoint(self) -> None:
        _, base_url, _ = self._start_server()
        status, payload = self._get(f"{base_url}/health")
        self.assertEqual(status, 200)
        self.assertEqual(
            payload,
            {"ok": True, "service": "holocubic-ai-dashboard", "schema_version": 1},
        )

    def test_status_endpoint_returns_sanitized_payload(self) -> None:
        _, base_url, _ = self._start_server()
        status, payload = self._get(f"{base_url}/v1/status")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["usage"]["claude"]["five_hour_percent"], 79)
        text = json.dumps(payload)
        for needle in ("pid", "path", "identity_label", "last_error"):
            self.assertNotIn(needle, text)

    def test_activity_endpoint_returns_sanitized_payload(self) -> None:
        _, base_url, status_file = self._start_server()
        status_file.with_name("activity.json").write_text(
            json.dumps(
                {
                    "revision": 3,
                    "sessions": {
                        "private-session": {
                            "state": "working",
                            "source": "codex",
                            "event": "tool_start",
                            "tool_kind": "edit",
                            "updated_at": "2026-07-13T01:00:00+08:00",
                            "updated_at_epoch": time.time(),
                            "expires_at_epoch": time.time() + 60,
                            "prompt": "secret prompt",
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        status, payload = self._get(f"{base_url}/v1/activity")
        self.assertEqual(status, 200)
        self.assertEqual(payload["state"], "working")
        self.assertEqual(payload["tool_kind"], "edit")
        self.assertNotIn("secret", json.dumps(payload))

    def test_unknown_path_returns_404(self) -> None:
        _, base_url, _ = self._start_server()
        status, payload = self._get(f"{base_url}/nope")
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])

    def test_non_get_methods_return_405(self) -> None:
        _, base_url, _ = self._start_server()
        for method in ("POST", "PUT", "DELETE"):
            with self.subTest(method=method):
                request = urllib.request.Request(f"{base_url}/v1/status", method=method)
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(request, timeout=5)
                self.assertEqual(ctx.exception.code, 405)

    def test_token_required_when_configured(self) -> None:
        _, base_url, _ = self._start_server(token="secret")
        status, _ = self._get(f"{base_url}/v1/status")
        self.assertEqual(status, 401)
        status, _ = self._get(f"{base_url}/v1/status", token="wrong")
        self.assertEqual(status, 401)
        status, payload = self._get(f"{base_url}/v1/status", token="secret")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        status, _ = self._get(f"{base_url}/v1/activity")
        self.assertEqual(status, 401)
        status, payload = self._get(f"{base_url}/v1/activity", token="secret")
        self.assertEqual(status, 200)
        self.assertEqual(payload["state"], "idle")
        status, _ = self._get(f"{base_url}/health")
        self.assertEqual(status, 200)

    def test_status_unavailable_when_file_missing(self) -> None:
        _, base_url, status_file = self._start_server()
        status_file.unlink()
        status, payload = self._get(f"{base_url}/v1/status")
        self.assertEqual(status, 503)
        self.assertEqual(payload["error"], "status_unavailable")

    def test_stop_leaves_no_threads(self) -> None:
        before = threading.active_count()
        server, base_url, _ = self._start_server()
        self._get(f"{base_url}/health")
        server.stop()
        deadline = time.monotonic() + 5
        while threading.active_count() > before and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertLessEqual(threading.active_count(), before)


if __name__ == "__main__":
    unittest.main()
