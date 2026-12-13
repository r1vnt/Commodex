"""Trading opening transition and TRADING_OPEN event generation."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, TemporalPoint
from .trading_status import TradingLifecycleRecord, TradingLifecycleStatus

__all__ = (
    "TradingTransitionResult",
    "open_trading",
)


@dataclass(frozen=True, slots=True)
class TradingTransitionResult:
    """Pair of updated :class:`TradingLifecycleRecord` and emitted :class:`LifecycleEvent`."""

    record: TradingLifecycleRecord
    event: LifecycleEvent


def open_trading(
    record: TradingLifecycleRecord,
    *,
    opened_at: TemporalPoint | datetime,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> TradingTransitionResult:
    """Open trading for an instrument in PRE_TRADING or CLOSED status."""
    if not isinstance(record, TradingLifecycleRecord):
        raise TypeError("record must be a TradingLifecycleRecord")
    if record.status is TradingLifecycleStatus.TERMINATED:
        raise ValueError("Cannot open trading after permanent trading termination")
    if record.status is TradingLifecycleStatus.SUSPENDED:
        raise ValueError("Use resume_trading() to restore a SUSPENDED instrument")
    src = _text(source_id, "source_id")
    updated = replace(
        record,
        status=TradingLifecycleStatus.OPEN,
        first_trade_at=record.first_trade_at if record.first_trade_at is not None else opened_at,  # type: ignore[arg-type]
    )
    event = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.TRADING_OPEN,
        occurred_at=opened_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
    ).to_lifecycle_event()
    return TradingTransitionResult(record=updated, event=event)
