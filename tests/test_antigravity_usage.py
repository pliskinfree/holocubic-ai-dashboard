import json
import unittest
from datetime import datetime

from holocubic_dashboard.usage.antigravity import (
    AntigravityUsageError,
    AntigravityUsageProvider,
    decode_grpc_web_json,
    encode_grpc_web_json,
)


SAMPLE_QUOTA = {
    "response": {
        "groups": [
            {
                "displayName": "Gemini Models",
                "description": "Models within this group: Gemini Flash, Gemini Pro",
                "buckets": [
                    {
                        "bucketId": "gemini-weekly",
                        "displayName": "Weekly Limit",
                        "window": "weekly",
                        "remainingFraction": 0.91,
                        "resetTime": "2026-06-25T14:25:00Z",
                    },
                    {
                        "bucketId": "gemini-5h",
                        "displayName": "Five Hour Limit",
                        "window": "5h",
                        "remainingFraction": 0.68,
                        "resetTime": "2026-06-18T19:25:00Z",
                    },
                ],
            },
            {
                "displayName": "Claude and GPT models",
                "buckets": [
                    {"bucketId": "3p-weekly", "displayName": "Weekly Limit", "remainingFraction": 1},
                ],
            },
        ],
    }
}


class AntigravityUsageProviderTests(unittest.TestCase):
    def test_fetch_parses_gemini_quota_group(self) -> None:
        report = AntigravityUsageProvider(request_json=lambda _force: SAMPLE_QUOTA).fetch()

        self.assertIsNone(report.error)
        self.assertEqual(report.provider, "gemini")
        self.assertEqual(report.identity_label, "Gemini Models")
        self.assertEqual([window.label for window in report.windows], ["5H", "7D"])
        self.assertEqual(report.windows[0].remaining_percent, 68)
        self.assertEqual(report.windows[0].used_percent, 32)
        self.assertEqual(report.windows[0].limit_window_seconds, 18_000)
        self.assertEqual(report.windows[1].remaining_percent, 91)
        self.assertEqual(report.windows[1].limit_window_seconds, 604_800)
        self.assertIsInstance(report.windows[0].resets_at, datetime)

    def test_missing_gemini_group_returns_error(self) -> None:
        report = AntigravityUsageProvider(request_json=lambda _force: {"response": {"groups": []}}).fetch()

        self.assertIn("Gemini Models", report.error or "")
        self.assertEqual(report.windows, ())

    def test_fetch_tries_next_available_port(self) -> None:
        provider = AntigravityUsageProvider()
        provider._locate_antigravity_ports = lambda: [1111, 2222]

        def fetch_quota(port: int):
            if port == 1111:
                raise AntigravityUsageError("stale port")
            return SAMPLE_QUOTA

        provider._fetch_quota_json = fetch_quota
        report = provider.fetch()

        self.assertIsNone(report.error)
        self.assertEqual([window.label for window in report.windows], ["5H", "7D"])

    def test_grpc_web_json_frame_round_trip(self) -> None:
        request = encode_grpc_web_json({"forceRefresh": True})

        self.assertEqual(request[0], 0)
        self.assertEqual(json.loads(request[5:].decode("utf-8")), {"forceRefresh": True})

        message = json.dumps(SAMPLE_QUOTA).encode("utf-8")
        trailer = b"grpc-status: 0\r\n"
        response = (
            b"\x00"
            + len(message).to_bytes(4, "big")
            + message
            + b"\x80"
            + len(trailer).to_bytes(4, "big")
            + trailer
        )

        self.assertEqual(decode_grpc_web_json(response), SAMPLE_QUOTA)


if __name__ == "__main__":
    unittest.main()
