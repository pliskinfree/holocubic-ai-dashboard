import unittest
from datetime import datetime

from holocubic_dashboard.usage.base import UsageProvider, UsageReport
from holocubic_dashboard.usage.manager import UsageManager


class FakeProvider(UsageProvider):
    def __init__(self, name: str, report: UsageReport) -> None:
        self.name = name
        self.report = report
        self.fetch_count = 0

    def fetch(self) -> UsageReport:
        self.fetch_count += 1
        return self.report


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def ok_report(name: str) -> UsageReport:
    return UsageReport(provider=name, updated_at=datetime.now())


def error_report(name: str) -> UsageReport:
    return UsageReport(provider=name, updated_at=datetime.now(), error="temporary")


class UsageManagerSchedulingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()

    def _manager(self, *providers: FakeProvider) -> UsageManager:
        return UsageManager(providers=providers, refresh_seconds=900, now_fn=self.clock)

    def test_failing_provider_does_not_reschedule_healthy_ones(self) -> None:
        failing = FakeProvider("failing", error_report("failing"))
        healthy = FakeProvider("healthy", ok_report("healthy"))
        manager = self._manager(failing, healthy)

        manager.refresh_if_due(force=True)
        self.assertEqual((failing.fetch_count, healthy.fetch_count), (1, 1))

        # One minute later only the failing provider retries.
        self.clock.now = 61.0
        manager.refresh_if_due()
        self.assertEqual((failing.fetch_count, healthy.fetch_count), (2, 1))

        # The healthy provider stays on its normal cadence.
        self.clock.now = 899.0
        manager.refresh_if_due()
        self.assertEqual(healthy.fetch_count, 1)
        self.clock.now = 901.0
        manager.refresh_if_due()
        self.assertEqual(healthy.fetch_count, 2)

    def test_error_retries_back_off_exponentially_up_to_refresh_interval(self) -> None:
        failing = FakeProvider("failing", error_report("failing"))
        manager = self._manager(failing)

        manager.refresh_if_due(force=True)
        fetches = [0.0]
        # Walk time forward second by second and record when fetches happen.
        for second in range(1, 4000):
            self.clock.now = float(second)
            before = failing.fetch_count
            manager.refresh_if_due()
            if failing.fetch_count > before:
                fetches.append(self.clock.now)

        intervals = [b - a for a, b in zip(fetches, fetches[1:])]
        self.assertEqual(intervals[:5], [60.0, 120.0, 240.0, 480.0, 900.0])
        self.assertTrue(all(interval == 900.0 for interval in intervals[4:]))

    def test_success_resets_backoff_and_cadence(self) -> None:
        provider = FakeProvider("claude", error_report("claude"))
        manager = self._manager(provider)

        manager.refresh_if_due(force=True)
        self.clock.now = 60.0
        manager.refresh_if_due()
        self.assertEqual(provider.fetch_count, 2)

        provider.report = ok_report("claude")
        self.clock.now = 180.0  # 60 + 120 backoff elapsed
        manager.refresh_if_due()
        self.assertEqual(provider.fetch_count, 3)

        # After success the next fetch is a full refresh interval away...
        self.clock.now = 180.0 + 899.0
        manager.refresh_if_due()
        self.assertEqual(provider.fetch_count, 3)
        self.clock.now = 180.0 + 901.0
        manager.refresh_if_due()
        self.assertEqual(provider.fetch_count, 4)

        # ...and a new failure starts backoff from the beginning again.
        provider.report = error_report("claude")
        self.clock.now += 901.0
        manager.refresh_if_due()
        self.assertEqual(provider.fetch_count, 5)
        self.clock.now += 61.0
        manager.refresh_if_due()
        self.assertEqual(provider.fetch_count, 6)

    def test_stale_merge_keeps_last_good_windows(self) -> None:
        from holocubic_dashboard.usage.base import UsageWindow

        provider = FakeProvider(
            "claude",
            UsageReport(
                provider="claude",
                updated_at=datetime.now(),
                windows=(UsageWindow(label="5H", remaining_percent=80, used_percent=20, resets_at=None),),
            ),
        )
        manager = self._manager(provider)
        manager.refresh_if_due(force=True)

        provider.report = error_report("claude")
        self.clock.now = 901.0
        manager.refresh_if_due()

        report = manager.reports["claude"]
        self.assertTrue(report.stale)
        self.assertEqual(report.error, "temporary")
        self.assertEqual(report.windows[0].remaining_percent, 80)


if __name__ == "__main__":
    unittest.main()
