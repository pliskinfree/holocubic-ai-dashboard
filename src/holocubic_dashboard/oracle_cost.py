from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import datetime, time as datetime_time, timedelta, timezone
import json
from pathlib import Path
from typing import Any, Callable, Optional

from holocubic_dashboard.config import OracleCostConfig


@dataclass(frozen=True)
class OracleCostSnapshot:
    amount: Optional[float] = None
    yesterday_amount: Optional[float] = None
    currency: str = "USD"
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None
    yesterday_date: Optional[datetime] = None
    updated_at: datetime = datetime.min
    error: Optional[str] = None
    stale: bool = False


OracleCostFetcher = Callable[[OracleCostConfig], OracleCostSnapshot]
Clock = Callable[[], datetime]


class OracleCostManager:
    def __init__(
        self,
        config: OracleCostConfig,
        cache_path: Path,
        fetcher: Optional[OracleCostFetcher] = None,
        clock: Optional[Clock] = None,
    ) -> None:
        self.config = config
        self.cache_path = Path(cache_path)
        self.fetcher = fetcher or fetch_oracle_month_to_date_cost
        self.clock = clock or (lambda: datetime.now().astimezone())
        self._snapshot: Optional[OracleCostSnapshot] = self._load_cache()
        self._next_refresh_at = self.clock()

    @property
    def snapshot(self) -> Optional[OracleCostSnapshot]:
        return self._snapshot

    def refresh_if_due(self, force: bool = False) -> bool:
        now = self.clock()
        if not force and now < self._next_refresh_at:
            return False

        fetched = self.fetch()
        self._snapshot = self._merge_with_existing(fetched)
        if self._snapshot and not self._snapshot.error:
            self._write_cache(self._snapshot)
        self._next_refresh_at = next_refresh_datetime(now, self.config.refresh_hour)
        return True

    def fetch(self) -> OracleCostSnapshot:
        if not self.config.enabled:
            return OracleCostSnapshot(
                currency=self.config.currency,
                updated_at=self.clock(),
                error="OCI cost disabled",
            )
        try:
            return self.fetcher(self.config)
        except Exception as exc:
            return OracleCostSnapshot(
                currency=self.config.currency,
                updated_at=self.clock(),
                error=str(exc),
            )

    def _merge_with_existing(self, snapshot: OracleCostSnapshot) -> OracleCostSnapshot:
        if not snapshot.error:
            return snapshot
        if self._snapshot is None or self._snapshot.amount is None:
            return snapshot
        return replace(self._snapshot, updated_at=snapshot.updated_at, error=snapshot.error, stale=True)

    def _load_cache(self) -> Optional[OracleCostSnapshot]:
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return None

        try:
            return OracleCostSnapshot(
                amount=_optional_float(payload.get("amount")),
                yesterday_amount=_optional_float(payload.get("yesterday_amount")),
                currency=str(payload.get("currency") or self.config.currency),
                period_start=_optional_datetime(payload.get("period_start")),
                period_end=_optional_datetime(payload.get("period_end")),
                yesterday_date=_optional_datetime(payload.get("yesterday_date")),
                updated_at=_optional_datetime(payload.get("updated_at")) or datetime.min,
                error=None,
                stale=True,
            )
        except (TypeError, ValueError):
            return None

    def _write_cache(self, snapshot: OracleCostSnapshot) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = asdict(snapshot)
        payload["period_start"] = _datetime_to_json(snapshot.period_start)
        payload["period_end"] = _datetime_to_json(snapshot.period_end)
        payload["yesterday_date"] = _datetime_to_json(snapshot.yesterday_date)
        payload["updated_at"] = _datetime_to_json(snapshot.updated_at)
        payload["error"] = None
        payload["stale"] = False
        self.cache_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


def fetch_oracle_month_to_date_cost(config: OracleCostConfig) -> OracleCostSnapshot:
    try:
        import oci
        from oci.usage_api.models import RequestSummarizedUsagesDetails
    except ImportError as exc:
        raise RuntimeError("OCI SDK not installed; run python -m pip install -e .") from exc

    config_file = Path(config.config_file).expanduser()
    if not config_file.exists():
        raise FileNotFoundError(f"OCI config not found: {config_file}")

    oci_config = oci.config.from_file(str(config_file), config.profile)
    tenancy = oci_config.get("tenancy")
    if not tenancy:
        raise ValueError(f"OCI profile {config.profile} has no tenancy OCID")

    now_utc = datetime.now(timezone.utc)
    period_start = now_utc.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    period_end = (now_utc + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    today_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday_start = today_start - timedelta(days=1)

    client = oci.usage_api.UsageapiClient(oci_config)
    details = RequestSummarizedUsagesDetails(
        tenant_id=tenancy,
        time_usage_started=period_start,
        time_usage_ended=period_end,
        granularity="DAILY",
        is_aggregate_by_time=False,
        query_type="COST",
    )
    response = client.request_summarized_usages(details)
    items = list(getattr(response.data, "items", None) or [])
    amount, yesterday_amount = _cost_totals(items, yesterday_start)
    currency = _first_currency(items) or config.currency
    return OracleCostSnapshot(
        amount=amount,
        yesterday_amount=yesterday_amount,
        currency=currency,
        period_start=period_start,
        period_end=period_end,
        yesterday_date=yesterday_start,
        updated_at=datetime.now().astimezone(),
    )


def next_refresh_datetime(now: datetime, refresh_hour: int) -> datetime:
    local_now = now.astimezone()
    target_time = datetime_time(hour=max(0, min(23, int(refresh_hour))))
    candidate = datetime.combine(local_now.date(), target_time, tzinfo=local_now.tzinfo)
    if candidate <= local_now:
        candidate += timedelta(days=1)
    return candidate


def seconds_until_next_refresh(now: datetime, refresh_hour: int) -> float:
    return max(0.0, (next_refresh_datetime(now, refresh_hour) - now.astimezone()).total_seconds())


def _summary_cost(item: Any) -> float:
    for attr in ("computed_amount", "attributed_cost"):
        value = getattr(item, attr, None)
        if value is None:
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return 0.0


def _cost_totals(items: list[Any], yesterday_start: datetime) -> tuple[float, float]:
    total = sum(_summary_cost(item) for item in items)
    yesterday = sum(
        _summary_cost(item) for item in items if _summary_utc_day(item) == yesterday_start.date()
    )
    return total, yesterday


def _first_currency(items: list[Any]) -> Optional[str]:
    for item in items:
        currency = getattr(item, "currency", None)
        if currency:
            return str(currency)
    return None


def _summary_utc_day(item: Any) -> Optional[object]:
    value = getattr(item, "time_usage_started", None)
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).date()


def _optional_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    return float(value)


def _optional_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _datetime_to_json(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat()
