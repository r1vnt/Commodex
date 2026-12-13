"""First trade date/time scheduling and commencement."""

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
    "schedule_first_trade_event",
    "apply_first_trade",
)


def schedule_first_trade_event(
    record: TradingLifecycleRecord,
    *,
    first_trade_at: TemporalPoint | datetime,
) -> tuple[TradingLifecycleRecord, LifecycleEvent]:
    """Attach scheduled FIRST_TRADE milestone without marking trading as already open."""
    updated = replace(record, first_trade_at=first_trade_at)  # type: ignore[arg-type]
    ev = create_scheduled_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.FIRST_TRADE,
        scheduled_at=first_trade_at,
        status=LifecycleEventStatus.SCHEDULED,
        calendar_id=record.calendar_id,
        specification_version=record.specification_version,
        metadata=record.metadata,
    ).to_lifecycle_event()
    return updated, ev


def apply_first_trade(
    record: TradingLifecycleRecord,
    *,
    occurred_at: TemporalPoint | datetime,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> TradingTransitionResult:
    """Confirm FIRST_TRADE occurrence and transition trading into OPEN."""
    if record.status is TradingLifecycleStatus.TERMINATED:
        raise ValueError("Cannot apply FIRST_TRADE after trading termination")
    src = _text(source_id, "source_id")
    updated = replace(
        record,
        status=TradingLifecycleStatus.OPEN,
        first_trade_at=occurred_at,  # type: ignore[arg-type]
    )
    ev = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.FIRST_TRADE,
        occurred_at=occurred_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
    ).to_lifecycle_event()
    return TradingTransitionResult(record=updated, event=ev)
