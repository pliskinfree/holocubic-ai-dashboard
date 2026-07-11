from __future__ import annotations

import logging
from pathlib import Path
import threading
from typing import Optional

from .config import AppConfig
from .oracle_cost import OracleCostManager
from .remote_display import RemoteDisplayServer
from .status import write_status_snapshot
from .usage.antigravity import AntigravityUsageProvider
from .usage.base import UsageProvider
from .usage.claude import ClaudeUsageProvider
from .usage.codex import CodexUsageProvider
from .usage.manager import UsageManager
from .weather import WeatherManager

LOGGER = logging.getLogger(__name__)


def providers_from_config(config: AppConfig) -> tuple[UsageProvider, ...]:
    providers: list[UsageProvider] = []
    if config.usage.claude_enabled:
        providers.append(ClaudeUsageProvider())
    if config.usage.codex_enabled:
        providers.append(CodexUsageProvider())
    if config.usage.gemini_enabled:
        providers.append(AntigravityUsageProvider())
    return tuple(providers)


class DashboardService:
    def __init__(
        self,
        config: AppConfig,
        runtime_dir: Path,
        *,
        usage_manager: Optional[UsageManager] = None,
        weather_manager: Optional[WeatherManager] = None,
        oracle_manager: Optional[OracleCostManager] = None,
        remote_server: Optional[RemoteDisplayServer] = None,
    ) -> None:
        self.config = config
        self.runtime_dir = Path(runtime_dir).expanduser().resolve()
        self.status_file = self.runtime_dir / "status.json"
        self.usage_manager = usage_manager or UsageManager(
            providers=providers_from_config(config),
            refresh_seconds=config.usage.refresh_seconds,
        )
        self.weather_manager = weather_manager
        if self.weather_manager is None and config.weather.enabled:
            self.weather_manager = WeatherManager(config.weather)
        self.oracle_manager = oracle_manager
        if self.oracle_manager is None and config.oracle_cost.enabled:
            self.oracle_manager = OracleCostManager(
                config.oracle_cost,
                self.runtime_dir / "oracle-cost-cache.json",
            )
        self.remote_server = remote_server or RemoteDisplayServer(config.server, self.status_file)
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self._write_status("starting")
        self.remote_server.start()
        self._started = True
        LOGGER.info("HTTP API listening on %s:%s", self.config.server.host, self.remote_server.port)

    def refresh(self, force: bool = False) -> bool:
        changed = self.usage_manager.refresh_if_due(force=force)
        if self.weather_manager is not None:
            changed = self.weather_manager.refresh_if_due(force=force) or changed
        if self.oracle_manager is not None:
            changed = self.oracle_manager.refresh_if_due(force=force) or changed
        if changed or force:
            self._write_status("running")
        return changed

    def serve_forever(self, stop_event: threading.Event) -> None:
        self.start()
        try:
            self.refresh(force=True)
            while not stop_event.wait(1.0):
                self.refresh(force=False)
        finally:
            self.stop()

    def stop(self) -> None:
        if not self._started:
            return
        self.remote_server.stop()
        self._started = False
        self._write_status("stopped")
        LOGGER.info("service stopped")

    def _write_status(self, service_status: str) -> None:
        write_status_snapshot(
            self.status_file,
            service_status=service_status,
            usage_reports=self.usage_manager.reports,
            weather=self.weather_manager.snapshot if self.weather_manager is not None else None,
            oracle_cost=self.oracle_manager.snapshot if self.oracle_manager is not None else None,
        )
