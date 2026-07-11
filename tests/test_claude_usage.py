import base64
import json
import unittest
from datetime import datetime

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives.padding import PKCS7

from holocubic_dashboard.usage.claude import ClaudeUsageProvider, decrypt_chromium_safe_storage


CLAUDE_CACHE_KEY = (
    "client-id:org-id:https://api.anthropic.com:"
    "user:inference user:profile user:sessions:claude_code"
)


class ClaudeUsageProviderTests(unittest.TestCase):
    def test_fetch_parses_claude_windows(self) -> None:
        token_cache = {
            CLAUDE_CACHE_KEY: {
                "token": "test-access-token",
                "refreshToken": "test-refresh-token",
                "subscriptionType": "max",
                "rateLimitTier": "default_claude_max_20x",
            }
        }

        def request_json(token: str):
            self.assertEqual(token, "test-access-token")
            return {
                "five_hour": {
                    "utilization": 30,
                    "resets_at": "2026-06-18T15:40:00.710488+00:00",
                },
                "seven_day": {
                    "utilization": 9,
                    "resets_at": "2026-06-25T03:00:00.710510+00:00",
                },
            }

        report = ClaudeUsageProvider(token_cache=token_cache, request_json=request_json).fetch()

        self.assertIsNone(report.error)
        self.assertEqual(report.provider, "claude")
        self.assertEqual(report.plan_type, "max")
        self.assertEqual([window.label for window in report.windows], ["5H", "7D"])
        self.assertEqual(report.windows[0].remaining_percent, 70)
        self.assertEqual(report.windows[1].remaining_percent, 91)
        self.assertEqual(report.windows[0].limit_window_seconds, 18000)
        self.assertEqual(report.windows[1].limit_window_seconds, 604800)

    def test_missing_token_returns_error(self) -> None:
        token_cache = {CLAUDE_CACHE_KEY: {"token": "", "subscriptionType": "max"}}

        report = ClaudeUsageProvider(token_cache=token_cache, request_json=lambda _token: {}).fetch()

        self.assertIn("OAuth token was not found", report.error or "")
        self.assertFalse(report.windows)

    def test_unexpected_request_error_does_not_leak_token(self) -> None:
        secret_token = "secret-token-value"
        token_cache = {CLAUDE_CACHE_KEY: {"token": secret_token, "subscriptionType": "max"}}

        def request_json(token: str):
            raise RuntimeError(f"boom {token}")

        report = ClaudeUsageProvider(token_cache=token_cache, request_json=request_json).fetch()

        self.assertIn("RuntimeError", report.error or "")
        self.assertNotIn(secret_token, report.error or "")

    def test_decrypt_chromium_safe_storage(self) -> None:
        password = "test-safe-storage-key"
        payload = json.dumps({"hello": "world", "created": datetime(2026, 6, 18).isoformat()})
        encrypted = _encrypt_chromium_safe_storage(payload, password)

        self.assertEqual(decrypt_chromium_safe_storage(encrypted, password), payload)


def _encrypt_chromium_safe_storage(plaintext: str, password: str) -> str:
    kdf = PBKDF2HMAC(
        algorithm=SHA1(),
        length=16,
        salt=b"saltysalt",
        iterations=1003,
    )
    key = kdf.derive(password.encode("utf-8"))
    padder = PKCS7(128).padder()
    padded = padder.update(plaintext.encode("utf-8")) + padder.finalize()
    cipher = Cipher(algorithms.AES(key), modes.CBC(b" " * 16))
    encryptor = cipher.encryptor()
    encrypted = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(b"v10" + encrypted).decode("ascii")


if __name__ == "__main__":
    unittest.main()
