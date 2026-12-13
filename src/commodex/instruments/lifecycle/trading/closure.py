"""Session trading closure and permanent TRADING_TERMINATION handling.

Permanent cessation of trading never automatically clears post-trading
obligations (physical delivery, option exercise, settlement, or payment).
"""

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

__all__ = (
    "close_trading",
    "terminate_trading",
)


def close_trading(
    record: TradingLifecycleRecord,
    *,
    closed_at: TemporalPoint | datetime,
    source_id: str,
    reason: str = "Trading session closed",
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> TradingTransitionResult:
    """Close trading (non-permanent session closure)."""
    if not isinstance(record, TradingLifecycleRecord):
        raise TypeError("record must be a TradingLifecycleRecord")
    if record.status is TradingLifecycleStatus.TERMINATED:
        raise ValueError("Trading is already permanently terminated")
    src = _text(source_id, "source_id")
    updated = replace(record, status=TradingLifecycleStatus.CLOSED)
    event = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.TRADING_CLOSE,
        occurred_at=closed_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"reason": reason},
    ).to_lifecycle_event()
    return TradingTransitionResult(record=updated, event=event)


def terminate_trading(
    record: TradingLifecycleRecord,
    *,
    terminated_at: TemporalPoint | datetime,
    source_id: str,
    has_outstanding_obligations: bool | None = None,
    reason: str = "Trading permanently ceased",
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> TradingTransitionResult:
    """Permanently cease trading while preserving any outstanding post-trading obligations."""
    if not isinstance(record, TradingLifecycleRecord):
        raise TypeError("record must be a TradingLifecycleRecord")
    src = _text(source_id, "source_id")
    cleaned_reason = _text(reason, "reason")
    outstanding = (
        record.has_outstanding_obligations
        if has_outstanding_obligations is None
        else bool(has_outstanding_obligations)
    )
    updated = replace(
        record,
        status=TradingLifecycleStatus.TERMINATED,
        terminated_at=terminated_at,  # type: ignore[arg-type]
        has_outstanding_obligations=outstanding,
    )
    event = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.TRADING_CLOSE,
        occurred_at=terminated_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={
            "trading_event": "TRADING_TERMINATION",
            "permanent": True,
            "has_outstanding_obligations": outstanding,
            "reason": cleaned_reason,
        },
    ).to_lifecycle_event()
    return TradingTransitionResult(record=updated, event=event)
