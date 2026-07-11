import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from holocubic_dashboard.config import OracleCostConfig
from holocubic_dashboard.oracle_cost import (
    OracleCostManager,
    OracleCostSnapshot,
    _cost_totals,
    next_refresh_datetime,
    seconds_until_next_refresh,
)


class OracleCostTests(unittest.TestCase):
    def test_next_refresh_datetime_uses_configured_hour(self) -> None:
        now = datetime(2026, 6, 29, 16, 20, tzinfo=timezone.utc)

        next_refresh = next_refresh_datetime(now, 0)

        self.assertEqual(next_refresh.hour, 0)
        self.assertGreater(next_refresh, now.astimezone())

    def test_manager_refreshes_once_until_next_midnight(self) -> None:
        calls = []
        now = datetime(2026, 6, 29, 10, 0, tzinfo=timezone.utc)

        def clock():
            return now

        def fetcher(_config):
            calls.append(now)
            return OracleCostSnapshot(
                amount=3.82,
                yesterday_amount=0.05,
                currency="USD",
                period_start=datetime(2026, 6, 1, tzinfo=timezone.utc),
                period_end=now,
                yesterday_date=datetime(2026, 6, 28, tzinfo=timezone.utc),
                updated_at=now,
            )

        with tempfile.TemporaryDirectory() as temp_dir:
            manager = OracleCostManager(
                OracleCostConfig(enabled=True),
                cache_path=Path(temp_dir) / "oci-cost-cache.json",
                fetcher=fetcher,
                clock=clock,
            )

            self.assertTrue(manager.refresh_if_due(force=True))
            self.assertFalse(manager.refresh_if_due())
            self.assertEqual(len(calls), 1)

            now = next_refresh_datetime(now, 0) + timedelta(minutes=1)
            self.assertTrue(manager.refresh_if_due())
            self.assertEqual(len(calls), 2)

    def test_manager_keeps_cached_value_on_error(self) -> None:
        now = datetime(2026, 6, 29, 10, 0, tzinfo=timezone.utc)
        should_fail = False

        def clock():
            return now

        def fetcher(_config):
            if should_fail:
                raise RuntimeError("temporary OCI error")
            return OracleCostSnapshot(
                amount=3.82,
                yesterday_amount=0.05,
                currency="USD",
                period_start=datetime(2026, 6, 1, tzinfo=timezone.utc),
                period_end=now,
                yesterday_date=datetime(2026, 6, 28, tzinfo=timezone.utc),
                updated_at=now,
            )

        with tempfile.TemporaryDirectory() as temp_dir:
            manager = OracleCostManager(
                OracleCostConfig(enabled=True),
                cache_path=Path(temp_dir) / "oci-cost-cache.json",
                fetcher=fetcher,
                clock=clock,
            )
            manager.refresh_if_due(force=True)
            should_fail = True
            manager.refresh_if_due(force=True)

            self.assertEqual(manager.snapshot.amount, 3.82)
            self.assertEqual(manager.snapshot.yesterday_amount, 0.05)
            self.assertTrue(manager.snapshot.stale)
            self.assertIn("temporary OCI error", manager.snapshot.error)

    def test_cost_totals_include_yesterday_bucket(self) -> None:
        items = [
            SimpleNamespace(computed_amount=1.25, time_usage_started=datetime(2026, 6, 27, tzinfo=timezone.utc)),
            SimpleNamespace(computed_amount=0.18, time_usage_started=datetime(2026, 6, 28, tzinfo=timezone.utc)),
            SimpleNamespace(computed_amount=0.04, time_usage_started=datetime(2026, 6, 29, tzinfo=timezone.utc)),
        ]

        total, yesterday = _cost_totals(items, datetime(2026, 6, 28, tzinfo=timezone.utc))

        self.assertAlmostEqual(total, 1.47)
        self.assertAlmostEqual(yesterday, 0.18)

    def test_seconds_until_next_refresh_is_non_negative(self) -> None:
        now = datetime(2026, 6, 29, 23, 59, tzinfo=timezone.utc)

        self.assertGreaterEqual(seconds_until_next_refresh(now, 0), 0)


if __name__ == "__main__":
    unittest.main()
