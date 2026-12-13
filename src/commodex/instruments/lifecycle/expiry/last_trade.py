"""Separation between trading expiry (LAST_TRADE) and contractual expiry/maturity."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, TemporalPoint
from .types import ExpirationType, ExpiryRecord

__all__ = (
    "TradingVsContractualExpiry",
    "inspect_trading_vs_contractual_expiry",
    "confirm_trading_expiry",
)


@dataclass(frozen=True, slots=True)
class TradingVsContractualExpiry:
    """Explicit comparison of last trading time, contractual expiry, and maturity."""

    last_trade_at: TemporalPoint | None
    expiry_at: TemporalPoint | None
    maturity_at: TemporalPoint | None
    prompt_date: object | None

    @property
    def trading_ceases_before_maturity(self) -> bool:
        if self.last_trade_at is None or self.maturity_at is None:
            return False
        if type(self.last_trade_at) is type(self.maturity_at):
            return self.last_trade_at < self.maturity_at  # type: ignore[operator]
        return False


def inspect_trading_vs_contractual_expiry(record: ExpiryRecord) -> TradingVsContractualExpiry:
    return TradingVsContractualExpiry(
        last_trade_at=record.last_trade_at,
        expiry_at=record.expiry_at,
        maturity_at=record.maturity_at,
        prompt_date=record.prompt_date,
    )


def confirm_trading_expiry(
    record: ExpiryRecord,
    *,
    occurred_at: TemporalPoint | datetime,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> tuple[ExpiryRecord, LifecycleEvent]:
    """Confirm end of trading eligibility without prematurely marking contractual maturity or settlement complete."""
    src = _text(source_id, "source_id")
    updated = replace(record, last_trade_at=occurred_at)  # type: ignore[arg-type]
    ev = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.LAST_TRADE,
        occurred_at=occurred_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"expiration_type": ExpirationType.TRADING_EXPIRY.value},
    ).to_lifecycle_event()
    return updated, ev
