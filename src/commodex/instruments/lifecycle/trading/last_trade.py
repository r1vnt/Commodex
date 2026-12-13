"""Official exchange LAST_TRADE milestone handling (separate from broker close-out deadlines)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event, create_scheduled_event
from ..types import LifecycleEvent, TemporalPoint
from .opening import TradingTransitionResult
from .trading_status import TradingLifecycleRecord, TradingLifecycleStatus

__all__ = (
    "schedule_last_trade_event",
    "apply_last_trade",
)


def schedule_last_trade_event(
    record: TradingLifecycleRecord,
    *,
    last_trade_at: TemporalPoint | datetime,
) -> tuple[TradingLifecycleRecord, LifecycleEvent]:
    """Attach the official exchange LAST_TRADE scheduled milestone."""
    updated = replace(record, last_trade_at=last_trade_at)  # type: ignore[arg-type]
    ev = create_scheduled_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.LAST_TRADE,
        scheduled_at=last_trade_at,
        status=LifecycleEventStatus.SCHEDULED,
        calendar_id=record.calendar_id,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"official_exchange_milestone": True},
    ).to_lifecycle_event()
    return updated, ev


def apply_last_trade(
    record: TradingLifecycleRecord,
    *,
    occurred_at: TemporalPoint | datetime,
    source_id: str,
    has_outstanding_obligations: bool = True,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> TradingTransitionResult:
    """Confirm official exchange LAST_TRADE reached and terminate trading while preserving post-trading obligations."""
    src = _text(source_id, "source_id")
    updated = replace(
        record,
        status=TradingLifecycleStatus.TERMINATED,
        last_trade_at=occurred_at,  # type: ignore[arg-type]
        terminated_at=occurred_at,  # type: ignore[arg-type]
        has_outstanding_obligations=bool(has_outstanding_obligations),
    )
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
        payload={
            "official_exchange_milestone": True,
            "has_outstanding_obligations": bool(has_outstanding_obligations),
        },
    ).to_lifecycle_event()
    return TradingTransitionResult(record=updated, event=ev)
