"""Actual externally established availability checks (Section 36.1 & 36.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ..history.temporal import KnowledgeTimeSource
from ..types import Observation
from .types import (
    AccessStatus,
    AvailabilityRecord,
    AvailabilityStatus,
    _req_utc,
    record_from_observation,
)

__all__ = (
    "ActualAvailability",
    "resolve_actual_availability",
    "is_available",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ActualAvailability:
    """Resolved externally established availability for a single observation."""

    item_id: str
    actual_available_at: datetime | None
    knowledge_source: KnowledgeTimeSource
    access_status: AccessStatus
    status: AvailabilityStatus
    is_accessible: bool


def resolve_actual_availability(
    subject: AvailabilityRecord | Observation,
    *,
    knowledge_source: KnowledgeTimeSource = KnowledgeTimeSource.AVAILABLE_AT,
) -> ActualAvailability:
    """Inspect externally established availability metadata without consulting system clock."""
    rec = record_from_observation(subject) if isinstance(subject, Observation) else subject
    if not isinstance(rec, AvailabilityRecord):
        raise TypeError("subject must be an AvailabilityRecord or Observation")

    ts = rec.knowledge_timestamp(knowledge_source)

    if rec.access_status in (AccessStatus.WITHHELD, AccessStatus.RESTRICTED, AccessStatus.EMBARGOED):
        return ActualAvailability(
            item_id=rec.item_id,
            actual_available_at=ts,
            knowledge_source=knowledge_source,
            access_status=rec.access_status,
            status=AvailabilityStatus.WITHHELD,
            is_accessible=False,
        )
    if rec.access_status is AccessStatus.MISSING:
        return ActualAvailability(
            item_id=rec.item_id,
            actual_available_at=None,
            knowledge_source=knowledge_source,
            access_status=rec.access_status,
            status=AvailabilityStatus.MISSING,
            is_accessible=False,
        )
    if rec.access_status is AccessStatus.PENDING:
        return ActualAvailability(
            item_id=rec.item_id,
            actual_available_at=None,
            knowledge_source=knowledge_source,
            access_status=rec.access_status,
            status=AvailabilityStatus.PENDING,
            is_accessible=False,
        )
    if rec.access_status is AccessStatus.UNCERTAIN or ts is None:
        return ActualAvailability(
            item_id=rec.item_id,
            actual_available_at=ts,
            knowledge_source=knowledge_source,
            access_status=rec.access_status,
            status=AvailabilityStatus.UNCERTAIN,
            is_accessible=False,
        )

    return ActualAvailability(
        item_id=rec.item_id,
        actual_available_at=ts,
        knowledge_source=knowledge_source,
        access_status=rec.access_status,
        status=AvailabilityStatus.AVAILABLE,
        is_accessible=True,
    )


def is_available(
    subject: AvailabilityRecord | Observation,
    *,
    as_of: datetime | UTCTimestamp | None = None,
    knowledge_source: KnowledgeTimeSource = KnowledgeTimeSource.AVAILABLE_AT,
) -> bool:
    """Return True if ``subject`` is accessible and available (and ``<= as_of`` when ``as_of`` is supplied) (Section 36.2).

    Never returns True for ``WITHHELD``, ``MISSING``, ``PENDING``, or ``UNCERTAIN``
    observations whose availability time cannot be established.
    """
    actual = resolve_actual_availability(subject, knowledge_source=knowledge_source)
    if not actual.is_accessible or actual.actual_available_at is None:
        return False
    if as_of is not None:
        eval_ts = _req_utc(as_of, "as_of")
        return actual.actual_available_at <= eval_ts
    return True
