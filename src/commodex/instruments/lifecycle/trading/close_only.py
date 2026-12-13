"""Close-only mode enforcement and broker-specific position close-out deadlines.

Broker-imposed close-out deadlines are tracked separately on
``broker_close_out_deadlines`` and never overwrite the official exchange
``last_trade_at`` or expiry milestone.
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
from .trading_status import (
    BrokerCloseOutDeadline,
    TradingLifecycleRecord,
    TradingLifecycleStatus,
)

__all__ = (
    "enter_close_only_mode",
    "add_broker_close_out_deadline",
)


def enter_close_only_mode(
    record: TradingLifecycleRecord,
    *,
    effective_at: TemporalPoint | datetime,
    reason: str,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> TradingTransitionResult:
    """Restrict trading to closing/reducing exposure only (no opening or increasing positions)."""
    if not isinstance(record, TradingLifecycleRecord):
        raise TypeError("record must be a TradingLifecycleRecord")
    if record.status is TradingLifecycleStatus.TERMINATED:
        raise ValueError("Cannot enter close-only mode after permanent trading termination")
    cleaned_reason = _text(reason, "reason")
    src = _text(source_id, "source_id")
    updated = replace(
        record,
        status=TradingLifecycleStatus.CLOSE_ONLY,
        close_only_from=effective_at,  # type: ignore[arg-type]
    )
    event = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.AMENDMENT,
        occurred_at=effective_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"trading_event": "CLOSE_ONLY", "reason": cleaned_reason},
    ).to_lifecycle_event()
    return TradingTransitionResult(record=updated, event=event)


def add_broker_close_out_deadline(
    record: TradingLifecycleRecord,
    *,
    broker_id: str,
    deadline_at: TemporalPoint | datetime,
    enforces_close_only_from: TemporalPoint | datetime | None = None,
    reason: str = "Broker pre-delivery close-out policy",
) -> TradingLifecycleRecord:
    """Register a broker-specific close-out cutoff without altering official exchange ``last_trade_at``."""
    if not isinstance(record, TradingLifecycleRecord):
        raise TypeError("record must be a TradingLifecycleRecord")
    dl = BrokerCloseOutDeadline(
        broker_id=broker_id,
        deadline_at=deadline_at,  # type: ignore[arg-type]
        enforces_close_only_from=enforces_close_only_from,  # type: ignore[arg-type]
        reason=reason,
    )
    kept = [b for b in record.broker_close_out_deadlines if b.broker_id != dl.broker_id]
    kept.append(dl)
    kept.sort(key=lambda b: b.broker_id)
    return replace(record, broker_close_out_deadlines=tuple(kept))
