"""Contractual maturity queries and maturity confirmation (Section 9.3)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, TemporalPoint, _temporal_point
from .types import ExpiryRecord

__all__ = (
    "get_maturity",
    "is_matured",
    "confirm_maturity",
)


def get_maturity(record: ExpiryRecord) -> TemporalPoint | None:
    """Return the contractual maturity point (distinct from trading expiry or prompt date)."""
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")
    return record.maturity_at


def is_matured(
    record: ExpiryRecord,
    *,
    as_of: date | datetime | UTCTimestamp | None = None,
) -> bool:
    """Return True if contractual maturity has been reached or confirmed."""
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")
    if record.is_matured_confirmed:
        return True
    if as_of is None or record.maturity_at is None:
        return False
    ref = _temporal_point(as_of, "as_of")
    assert ref is not None
    mat = record.maturity_at
    if type(mat) is date and type(ref) is date:
        return ref >= mat
    if isinstance(mat, UTCTimestamp) and isinstance(ref, UTCTimestamp):
        return ref >= mat
    ref_day = ref if type(ref) is date else ref.value.date()
    mat_day = mat if type(mat) is date else mat.value.date()
    return ref_day >= mat_day


def confirm_maturity(
    record: ExpiryRecord,
    *,
    occurred_at: TemporalPoint | datetime,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> tuple[ExpiryRecord, LifecycleEvent]:
    """Confirm contractual maturity without automatically marking post-maturity obligations settled."""
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")
    src = _text(source_id, "source_id")
    updated = replace(
        record,
        maturity_at=occurred_at if record.maturity_at is None else record.maturity_at,  # type: ignore[arg-type]
        is_matured_confirmed=True,
    )
    ev = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.MATURITY,
        occurred_at=occurred_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={"is_settled": updated.is_settled, "is_completed": updated.is_completed},
    ).to_lifecycle_event()
    return updated, ev
