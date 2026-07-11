from __future__ import annotations

import base64
from datetime import datetime
import json
from pathlib import Path
import subprocess
from typing import Any, Callable, Mapping, Optional
import urllib.error
import urllib.request

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives.padding import PKCS7

from .base import UsageProvider, UsageReport, UsageWindow


CLAUDE_USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
SAFE_STORAGE_SERVICE = "Claude Safe Storage"
SAFE_STORAGE_ACCOUNT = "Claude"
TOKEN_CACHE_KEY = "oauth:tokenCacheV2"


class ClaudeUsageError(RuntimeError):
    pass


RequestJson = Callable[[str], Mapping[str, Any]]
PasswordReader = Callable[[], str]


class ClaudeUsageProvider(UsageProvider):
    name = "claude"

    def __init__(
        self,
        config_path: Optional[Path] = None,
        request_json: Optional[RequestJson] = None,
        password_reader: Optional[PasswordReader] = None,
        token_cache: Optional[Mapping[str, Any]] = None,
        timeout_seconds: float = 12.0,
    ) -> None:
        default_config = Path.home() / "Library" / "Application Support" / "Claude" / "config.json"
        self.config_path = Path(config_path).expanduser() if config_path is not None else default_config
        self._request_json = request_json
        self._password_reader = password_reader
        self._token_cache = token_cache
        self.timeout_seconds = timeout_seconds

    def fetch(self) -> UsageReport:
        updated_at = datetime.now()
        try:
            token_item = self._read_token_item()
            access_token = token_item.get("token")
            if not isinstance(access_token, str) or not access_token:
                raise ClaudeUsageError("Claude access token is missing")
            payload = self._request_json(access_token) if self._request_json else self._fetch_usage_json(access_token)
            return self._parse_usage(payload, token_item=token_item, updated_at=updated_at)
        except ClaudeUsageError as exc:
            return UsageReport(provider=self.name, updated_at=updated_at, error=str(exc))
        except Exception as exc:
            return UsageReport(
                provider=self.name,
                updated_at=updated_at,
                error=f"Claude usage failed: {exc.__class__.__name__}",
            )

    def _read_token_item(self) -> Mapping[str, Any]:
        cache = self._token_cache if self._token_cache is not None else self._read_token_cache()
        candidates = []
        for cache_key, raw_item in cache.items():
            if not isinstance(cache_key, str) or not isinstance(raw_item, Mapping):
                continue
            if "https://api.anthropic.com" not in cache_key:
                continue
            if "user:inference" not in cache_key:
                continue
            token = raw_item.get("token")
            if not isinstance(token, str) or not token:
                continue
            score = 0
            if "claude_code" in cache_key:
                score += 4
            if "user:sessions" in cache_key:
                score += 2
            if raw_item.get("subscriptionType") == "max":
                score += 1
            candidates.append((score, cache_key, raw_item))

        if not candidates:
            raise ClaudeUsageError("Claude Desktop OAuth token was not found")
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][2]

    def _read_token_cache(self) -> Mapping[str, Any]:
        try:
            raw = self.config_path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise ClaudeUsageError("Claude Desktop config was not found") from exc
        except OSError as exc:
            raise ClaudeUsageError(f"Claude Desktop config is not readable: {exc.__class__.__name__}") from exc

        try:
            config = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ClaudeUsageError("Claude Desktop config is not valid JSON") from exc
        if not isinstance(config, Mapping):
            raise ClaudeUsageError("Claude Desktop config is not an object")

        encrypted_cache = config.get(TOKEN_CACHE_KEY)
        if not isinstance(encrypted_cache, str) or not encrypted_cache:
            raise ClaudeUsageError("Claude Desktop OAuth cache was not found")

        password = self._password_reader() if self._password_reader else read_claude_safe_storage_key()
        plaintext = decrypt_chromium_safe_storage(encrypted_cache, password)
        try:
            cache = json.loads(plaintext)
        except json.JSONDecodeError as exc:
            raise ClaudeUsageError("Claude Desktop OAuth cache is not valid JSON") from exc
        if not isinstance(cache, Mapping):
            raise ClaudeUsageError("Claude Desktop OAuth cache is not an object")
        return cache

    def _fetch_usage_json(self, access_token: str) -> Mapping[str, Any]:
        request = urllib.request.Request(
            CLAUDE_USAGE_URL,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {access_token}",
                "anthropic-beta": "oauth-2025-04-20",
                "User-Agent": "holocubic-ai-dashboard/0.2",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 401 or exc.code == 403:
                raise ClaudeUsageError("Claude usage auth was rejected; refresh Claude login") from exc
            if exc.code == 429:
                raise ClaudeUsageError("Claude usage is rate limited; retry later") from exc
            raise ClaudeUsageError(f"Claude usage API returned HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise ClaudeUsageError("Claude usage request failed") from exc

        try:
            decoded = body.decode("utf-8")
            data = json.loads(decoded)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ClaudeUsageError("Claude usage response is not valid JSON") from exc

        if not isinstance(data, Mapping):
            raise ClaudeUsageError("Claude usage response is not an object")
        return data

    def _parse_usage(
        self,
        payload: Mapping[str, Any],
        token_item: Mapping[str, Any],
        updated_at: datetime,
    ) -> UsageReport:
        windows = []
        for key, label, seconds in (
            ("five_hour", "5H", 18_000),
            ("seven_day", "7D", 604_800),
        ):
            raw_window = payload.get(key)
            if isinstance(raw_window, Mapping):
                window = _parse_window(raw_window, label, seconds)
                if window is not None:
                    windows.append(window)

        if not windows:
            raise ClaudeUsageError("Claude usage response has no usable windows")

        plan_type = token_item.get("subscriptionType")
        return UsageReport(
            provider=self.name,
            windows=tuple(windows),
            updated_at=updated_at,
            plan_type=plan_type if isinstance(plan_type, str) else None,
        )


def read_claude_safe_storage_key() -> str:
    try:
        result = subprocess.run(
            [
                "security",
                "find-generic-password",
                "-s",
                SAFE_STORAGE_SERVICE,
                "-a",
                SAFE_STORAGE_ACCOUNT,
                "-w",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except FileNotFoundError as exc:
        raise ClaudeUsageError("macOS security command was not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise ClaudeUsageError("Claude Safe Storage key lookup timed out") from exc
    except subprocess.CalledProcessError as exc:
        raise ClaudeUsageError("Claude Safe Storage key was not readable") from exc

    password = result.stdout.rstrip("\n")
    if not password:
        raise ClaudeUsageError("Claude Safe Storage key was empty")
    return password


def decrypt_chromium_safe_storage(encrypted_value: str, password: str) -> str:
    try:
        encrypted = base64.b64decode(encrypted_value + "=" * (-len(encrypted_value) % 4))
    except ValueError as exc:
        raise ClaudeUsageError("Claude OAuth cache is not valid base64") from exc

    if not encrypted.startswith(b"v10"):
        raise ClaudeUsageError("Claude OAuth cache has an unknown encryption format")
    if not password:
        raise ClaudeUsageError("Claude Safe Storage key was empty")

    kdf = PBKDF2HMAC(
        algorithm=SHA1(),
        length=16,
        salt=b"saltysalt",
        iterations=1003,
    )
    key = kdf.derive(password.encode("utf-8"))
    cipher = Cipher(algorithms.AES(key), modes.CBC(b" " * 16))
    decryptor = cipher.decryptor()
    padded = decryptor.update(encrypted[3:]) + decryptor.finalize()
    unpadder = PKCS7(128).unpadder()
    try:
        plaintext = unpadder.update(padded) + unpadder.finalize()
    except ValueError as exc:
        raise ClaudeUsageError("Claude OAuth cache decryption failed") from exc

    try:
        return plaintext.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ClaudeUsageError("Claude OAuth cache plaintext is not UTF-8") from exc


def _parse_window(raw_window: Mapping[str, Any], label: str, seconds: int) -> Optional[UsageWindow]:
    used_percent = _bounded_percent(_to_float(raw_window.get("utilization")))
    remaining_percent = None if used_percent is None else _bounded_percent(100.0 - used_percent)
    reset_at = _parse_reset_at(raw_window.get("resets_at"))

    if used_percent is None and remaining_percent is None and reset_at is None:
        return None

    return UsageWindow(
        label=label,
        remaining_percent=remaining_percent,
        used_percent=used_percent,
        resets_at=reset_at,
        limit_window_seconds=seconds,
    )


def _parse_reset_at(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo is not None else parsed


def _to_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _bounded_percent(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    return max(0.0, min(100.0, value))
