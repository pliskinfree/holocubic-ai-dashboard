from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Tuple


@dataclass(frozen=True)
class UsageSnapshot:
    provider: str
    label: str
    remaining_percent: Optional[float]
    used_percent: Optional[float]
    resets_at: Optional[datetime]
    error: Optional[str] = None


@dataclass(frozen=True)
class UsageWindow:
    label: str
    remaining_percent: Optional[float]
    used_percent: Optional[float]
    resets_at: Optional[datetime]
    limit_window_seconds: Optional[int] = None


@dataclass(frozen=True)
class UsageReport:
    provider: str
    windows: Tuple[UsageWindow, ...] = field(default_factory=tuple)
    updated_at: datetime = field(default_factory=datetime.now)
    error: Optional[str] = None
    stale: bool = False
    identity_label: Optional[str] = None
    plan_type: Optional[str] = None


class UsageProvider:
    name: str

    def fetch(self) -> UsageSnapshot | UsageReport:
        raise NotImplementedError
