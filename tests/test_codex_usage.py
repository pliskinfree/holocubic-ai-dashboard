import json
import tempfile
import unittest
from pathlib import Path

from holocubic_dashboard.usage.codex import CodexUsageProvider


class CodexUsageProviderTests(unittest.TestCase):
    def test_fetch_parses_codex_windows(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            auth_path = Path(temp_dir) / "auth.json"
            auth_path.write_text(json.dumps({"tokens": {"access_token": "test-access-token"}}), encoding="utf-8")

            def request_json(token: str):
                self.assertEqual(token, "test-access-token")
                return {
                    "plan_type": "plus",
                    "rate_limit": {
                        "primary_window": {
                            "limit_window_seconds": 18000,
                            "used_percent": 4,
                            "reset_at": 1781811600,
                        },
                        "secondary_window": {
                            "limit_window_seconds": 604800,
                            "used_percent": 25.4,
                            "reset_at": 1782416400,
                        },
                    },
                }

            report = CodexUsageProvider(auth_path=auth_path, request_json=request_json).fetch()

        self.assertIsNone(report.error)
        self.assertEqual(report.provider, "codex")
        self.assertEqual(report.plan_type, "plus")
        self.assertEqual([window.label for window in report.windows], ["5H", "7D"])
        self.assertEqual(report.windows[0].remaining_percent, 96)
        self.assertAlmostEqual(report.windows[1].remaining_percent or 0, 74.6)

    def test_missing_auth_returns_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            report = CodexUsageProvider(auth_path=Path(temp_dir) / "missing.json").fetch()

        self.assertEqual(report.provider, "codex")
        self.assertIn("auth file not found", report.error or "")
        self.assertFalse(report.windows)

    def test_unexpected_request_error_does_not_leak_token(self) -> None:
        secret_token = "secret-token-value"
        with tempfile.TemporaryDirectory() as temp_dir:
            auth_path = Path(temp_dir) / "auth.json"
            auth_path.write_text(json.dumps({"tokens": {"access_token": secret_token}}), encoding="utf-8")

            def request_json(token: str):
                raise RuntimeError(f"boom {token}")

            report = CodexUsageProvider(auth_path=auth_path, request_json=request_json).fetch()

        self.assertIn("RuntimeError", report.error or "")
        self.assertNotIn(secret_token, report.error or "")


if __name__ == "__main__":
    unittest.main()
