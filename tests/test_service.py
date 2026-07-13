import json
import tempfile
import unittest
import urllib.request
from datetime import datetime
from pathlib import Path

from holocubic_dashboard.config import AppConfig, RemoteDisplayConfig, UsageConfig
from holocubic_dashboard.service import DashboardService, providers_from_config
from holocubic_dashboard.usage.base import UsageProvider, UsageReport, UsageWindow
from holocubic_dashboard.usage.manager import UsageManager


class StaticProvider(UsageProvider):
    name = "claude"

    def fetch(self) -> UsageReport:
        return UsageReport(
            provider=self.name,
            windows=(
                UsageWindow("5H", 72, 28, datetime(2026, 7, 12, 1, 30)),
                UsageWindow("7D", 51, 49, datetime(2026, 7, 16, 8, 0)),
            ),
            updated_at=datetime.now(),
            plan_type="max",
        )


class ServiceTests(unittest.TestCase):
    def test_provider_selection_has_no_hardware_dependency(self) -> None:
        config = AppConfig(usage=UsageConfig(claude_enabled=True, codex_enabled=False, gemini_enabled=False))
        self.assertEqual([provider.name for provider in providers_from_config(config)], ["claude"])

    def test_end_to_end_snapshot_and_http(self) -> None:
        config = AppConfig(server=RemoteDisplayConfig(host="127.0.0.1", port=0, access_token=""))
        manager = UsageManager(providers=[StaticProvider()], refresh_seconds=1800)
        with tempfile.TemporaryDirectory() as directory:
            service = DashboardService(config, Path(directory), usage_manager=manager)
            service.start()
            self.addCleanup(service.stop)
            service.refresh(force=True)
            with urllib.request.urlopen(f"http://127.0.0.1:{service.remote_server.port}/v1/status", timeout=5) as response:
                payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(payload["usage"]["claude"]["five_hour_percent"], 72)
            self.assertIn("2026-07-12T01:30", payload["usage"]["claude"]["five_hour_resets_at"])
            self.assertIn("2026-07-16T08:00", payload["usage"]["claude"]["weekly_resets_at"])
            self.assertEqual(payload["service"]["status"], "running")
            self.assertEqual(payload["schema_version"], 1)
            service.stop()
            local = json.loads(service.status_file.read_text(encoding="utf-8"))
            self.assertEqual(local["service"]["status"], "stopped")


if __name__ == "__main__":
    unittest.main()
