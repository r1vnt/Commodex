"""Expiry-linked alternative settlement election recording."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, TemporalPoint
from .types import ExpirationOutcomeType, ExpiryRecord

__all__ = ("record_expiry_settlement_election",)


def record_expiry_settlement_election(
    record: ExpiryRecord,
    *,
    elected_method: str,
    permitted_methods: Iterable[str],
    elected_at: TemporalPoint | datetime,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> tuple[ExpiryRecord, LifecycleEvent]:
    """Record a valid contractual settlement election governing post-expiry discharge."""
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")
    method = _text(elected_method, "elected_method").lower()
    allowed = {m.strip().lower() for m in permitted_methods}
    if not allowed or method not in allowed:
        raise ValueError(f"Elected settlement method {method!r} not in permitted methods {sorted(allowed)}")
    src = _text(source_id, "source_id")

    updated = replace(
        record,
        outcome_type=ExpirationOutcomeType.SETTLEMENT_ELECTION,
        elected_settlement_method=method,
    )
    ev = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.AMENDMENT,
        occurred_at=elected_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"action": "expiry_settlement_election", "elected_method": method},
    ).to_lifecycle_event()
    return updated, ev
