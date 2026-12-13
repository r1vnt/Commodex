"""Trading suspension transition and SUSPENSION event."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import TemporalPoint
from .opening import TradingTransitionResult
from .trading_status import TradingLifecycleRecord, TradingLifecycleStatus

__all__ = ("suspend_trading",)


def suspend_trading(
    record: TradingLifecycleRecord,
    *,
    suspended_at: TemporalPoint | datetime,
    reason: str,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> TradingTransitionResult:
    """Suspend trading for an active or close-only instrument."""
    if not isinstance(record, TradingLifecycleRecord):
        raise TypeError("record must be a TradingLifecycleRecord")
    if record.status is TradingLifecycleStatus.TERMINATED:
        raise ValueError("Cannot suspend trading after permanent termination")
    src = _text(source_id, "source_id")
    cleaned_reason = _text(reason, "reason")
    updated = replace(record, status=TradingLifecycleStatus.SUSPENDED)
    event = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.SUSPENSION,
        occurred_at=suspended_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"reason": cleaned_reason},
    ).to_lifecycle_event()
    return TradingTransitionResult(record=updated, event=event)
