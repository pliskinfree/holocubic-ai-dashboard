from __future__ import annotations

from dataclasses import replace
import threading
import time
from typing import Callable, Dict, Iterable, Mapping, Optional

from .antigravity import AntigravityUsageProvider
from .base import UsageProvider, UsageReport
from .claude import ClaudeUsageProvider
from .codex import CodexUsageProvider


class UsageManager:
    RETRY_BACKOFF_START_SECONDS = 60.0

    def __init__(
        self,
        providers: Optional[Iterable[UsageProvider]] = None,
        refresh_seconds: int = 900,
        now_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.providers = (
            tuple(providers)
            if providers is not None
            else (ClaudeUsageProvider(), CodexUsageProvider(), AntigravityUsageProvider())
        )
        self.refresh_seconds = max(60, int(refresh_seconds))
        self._now = now_fn
        self._reports: Dict[str, UsageReport] = {}
        self._next_fetch_at: Dict[str, float] = {}
        self._retry_seconds: Dict[str, float] = {}
        self._lock = threading.Lock()

    @property
    def reports(self) -> Mapping[str, UsageReport]:
        with self._lock:
            return dict(self._reports)

    def refresh_if_due(self, force: bool = False) -> bool:
        changed = False
        for provider in self.providers:
            with self._lock:
                due_at = self._next_fetch_at.get(provider.name, 0.0)
            if not force and self._now() < due_at:
                continue

            fetched = provider.fetch()
            if not isinstance(fetched, UsageReport):
                continue
            report = self._merge_with_existing(fetched)

            with self._lock:
                self._reports[provider.name] = report
                if fetched.error:
                    # Per-provider exponential backoff. Scheduling providers
                    # as one group meant a single persistently failing
                    # provider (Antigravity closed, upstream 429) dragged
                    # every other provider into a 60-second retry loop, which
                    # itself triggered upstream rate limits.
                    retry = self._retry_seconds.get(provider.name, 0.0) * 2
                    retry = min(retry or self.RETRY_BACKOFF_START_SECONDS, float(self.refresh_seconds))
                    self._retry_seconds[provider.name] = retry
                    self._next_fetch_at[provider.name] = self._now() + retry
                else:
                    self._retry_seconds.pop(provider.name, None)
                    self._next_fetch_at[provider.name] = self._now() + self.refresh_seconds
            changed = True
        return changed

    def _merge_with_existing(self, report: UsageReport) -> UsageReport:
        if not report.error:
            return report

        with self._lock:
            previous = self._reports.get(report.provider)
        if previous is None or not previous.windows:
            return report
        return replace(previous, error=report.error, stale=True)
