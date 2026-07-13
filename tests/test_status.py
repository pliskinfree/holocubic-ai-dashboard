import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from holocubic_dashboard.oracle_cost import OracleCostSnapshot
from holocubic_dashboard.status import build_status_snapshot, write_status_snapshot
from holocubic_dashboard.usage.base import UsageReport, UsageWindow
from holocubic_dashboard.weather import WeatherSnapshot


class StatusTests(unittest.TestCase):
    def test_builds_holocubic_schema_without_sensitive_fields(self) -> None:
        report = UsageReport(
            provider="claude",
            windows=(
                UsageWindow("5H", 80.4, 19.6, datetime(2026, 7, 12, 1, 30)),
                UsageWindow("7D", 65.2, 34.8, datetime(2026, 7, 16, 8, 0)),
            ),
            updated_at=datetime(2026, 7, 11, 20, 0),
            identity_label="person@example.com",
            plan_type="max",
        )
        payload = build_status_snapshot(
            service_status="running",
            usage_reports={"claude": report},
            weather=WeatherSnapshot(location="Local", temperature_c=23.45, weather_code=2),
            oracle_cost=OracleCostSnapshot(amount=1.234, yesterday_amount=0.12, currency="USD"),
        )
        self.assertEqual(payload["usage"]["claude"]["five_hour_percent"], 80)
        self.assertEqual(payload["usage"]["claude"]["weekly_percent"], 65)
        self.assertIn("2026-07-12T01:30", payload["usage"]["claude"]["five_hour_resets_at"])
        self.assertIn("2026-07-16T08:00", payload["usage"]["claude"]["weekly_resets_at"])
        self.assertEqual(payload["oracle_cost"]["month_to_date_amount"], 1.23)
        self.assertEqual(payload["weather"]["temperature_c"], 23.4)
        text = json.dumps(payload)
        for forbidden in ("person@example.com", "identity_label", "last_error", "pid", "path"):
            self.assertNotIn(forbidden, text)

    def test_atomic_writer_replaces_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "status.json"
            write_status_snapshot(
                path,
                service_status="running",
                usage_reports={},
                weather=None,
                oracle_cost=None,
            )
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["service"]["status"], "running")
            self.assertFalse((path.parent / ".status.json.tmp").exists())


if __name__ == "__main__":
    unittest.main()
