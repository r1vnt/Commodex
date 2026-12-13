"""Trading resumption transition and RESUMPTION event."""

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

__all__ = ("resume_trading",)


def resume_trading(
    record: TradingLifecycleRecord,
    *,
    resumed_at: TemporalPoint | datetime,
    source_id: str,
    resume_as_close_only: bool = False,
    reason: str = "Trading resumed",
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> TradingTransitionResult:
    """Resume trading for a SUSPENDED instrument (into OPEN or CLOSE_ONLY mode)."""
    if not isinstance(record, TradingLifecycleRecord):
        raise TypeError("record must be a TradingLifecycleRecord")
    if record.status is not TradingLifecycleStatus.SUSPENDED:
        raise ValueError(f"Only SUSPENDED trading can be resumed (got {record.status.value!r})")
    src = _text(source_id, "source_id")
    target = TradingLifecycleStatus.CLOSE_ONLY if resume_as_close_only else TradingLifecycleStatus.OPEN
    updated = replace(record, status=target)
    event = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.RESUMPTION,
        occurred_at=resumed_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"resumed_status": target.value, "reason": reason},
    ).to_lifecycle_event()
    return TradingTransitionResult(record=updated, event=event)
