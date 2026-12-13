"""Immutable amendments to scheduled expiry or maturity dates (e.g., exchange holiday revisions)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, TemporalPoint
from .types import ExpirationType, ExpiryRecord

__all__ = ("amend_expiry",)


def amend_expiry(
    record: ExpiryRecord,
    *,
    new_expiry_at: TemporalPoint | datetime,
    reason: str,
    source_id: str,
    new_expiration_type: ExpirationType | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> tuple[ExpiryRecord, LifecycleEvent]:
    """Amend scheduled expiry date/time immutably while preserving audit provenance."""
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")
    if record.is_expired_confirmed:
        raise ValueError("Cannot amend expiry after expiration has already been confirmed")
    cleaned_reason = _text(reason, "reason")
    src = _text(source_id, "source_id")
    prev = record.expiry_at

    updated = replace(
        record,
        expiry_at=new_expiry_at,  # type: ignore[arg-type]
        expiration_type=new_expiration_type or record.expiration_type,
        published_at=published_at if published_at is not None else record.published_at,
        recorded_at=recorded_at if recorded_at is not None else record.recorded_at,
    )
    ev = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.AMENDMENT,
        occurred_at=new_expiry_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={
            "action": "expiry_amendment",
            "previous_expiry_at": prev.isoformat() if prev is not None else None,
            "new_expiry_at": updated.expiry_at.isoformat() if updated.expiry_at is not None else None,
            "reason": cleaned_reason,
        },
    ).to_lifecycle_event()
    return updated, ev
