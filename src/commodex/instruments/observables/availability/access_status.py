"""Access status classification distinguishing withheld, missing, pending, delayed, and uncertain observations (Section 36.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from ....core.calendar.types import UTCTimestamp
from ..history.temporal import KnowledgeTimeSource
from .actual_availability import resolve_actual_availability
from .delayed import TimelinessStatus, assess_delay
from .publication_lag import PublicationLagSpec
from .types import AccessStatus, AvailabilityRecord, AvailabilityStatus, _req_utc

__all__ = (
    "AccessStatusAssessment",
    "classify_access_status",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AccessStatusAssessment:
    """Complete Section 36.1 availability and access classification as of ``as_of``."""

    item_id: str
    as_of: datetime
    access_status: AccessStatus
    availability_status: AvailabilityStatus
    is_accessible: bool
    is_withheld: bool
    is_missing: bool
    is_pending: bool
    is_delayed: bool
    is_uncertain: bool
    reason: str


def classify_access_status(
    record: AvailabilityRecord,
    *,
    as_of: datetime | UTCTimestamp,
    lag: PublicationLagSpec | None = None,
    grace_period: timedelta | None = None,
    knowledge_source: KnowledgeTimeSource = KnowledgeTimeSource.AVAILABLE_AT,
) -> AccessStatusAssessment:
    """Classify ``record`` at explicit ``as_of`` across all Section 36.1 availability concepts."""
    if not isinstance(record, AvailabilityRecord):
        raise TypeError("record must be an AvailabilityRecord")
    eval_ts = _req_utc(as_of, "as_of")
    actual = resolve_actual_availability(record, knowledge_source=knowledge_source)

    if record.access_status in (AccessStatus.WITHHELD, AccessStatus.RESTRICTED, AccessStatus.EMBARGOED):
        return AccessStatusAssessment(
            item_id=record.item_id,
            as_of=eval_ts,
            access_status=record.access_status,
            availability_status=AvailabilityStatus.WITHHELD,
            is_accessible=False,
            is_withheld=True,
            is_missing=False,
            is_pending=False,
            is_delayed=False,
            is_uncertain=False,
            reason=record.access_restriction_reason or f"Observation is {record.access_status.value}",
        )

    if record.access_status is AccessStatus.MISSING:
        return AccessStatusAssessment(
            item_id=record.item_id,
            as_of=eval_ts,
            access_status=AccessStatus.MISSING,
            availability_status=AvailabilityStatus.MISSING,
            is_accessible=False,
            is_withheld=False,
            is_missing=True,
            is_pending=False,
            is_delayed=False,
            is_uncertain=False,
            reason="Observation is explicitly marked missing",
        )

    delay = assess_delay(
        record,
        as_of=eval_ts,
        lag=lag,
        grace_period=grace_period,
        knowledge_source=knowledge_source,
    )

    if actual.is_accessible and actual.actual_available_at is not None and actual.actual_available_at <= eval_ts:
        is_del = delay.timeliness is TimelinessStatus.DELAYED
        return AccessStatusAssessment(
            item_id=record.item_id,
            as_of=eval_ts,
            access_status=AccessStatus.ACCESSIBLE,
            availability_status=AvailabilityStatus.DELAYED if is_del else AvailabilityStatus.AVAILABLE,
            is_accessible=True,
            is_withheld=False,
            is_missing=False,
            is_pending=False,
            is_delayed=is_del,
            is_uncertain=False,
            reason="Available after expected publication time" if is_del else "Available and accessible",
        )

    if delay.timeliness is TimelinessStatus.OVERDUE:
        return AccessStatusAssessment(
            item_id=record.item_id,
            as_of=eval_ts,
            access_status=AccessStatus.MISSING,
            availability_status=AvailabilityStatus.MISSING,
            is_accessible=False,
            is_withheld=False,
            is_missing=True,
            is_pending=False,
            is_delayed=False,
            is_uncertain=False,
            reason="Expected publication deadline passed and observation is unavailable",
        )

    if delay.timeliness is TimelinessStatus.PENDING or (
        actual.actual_available_at is not None and actual.actual_available_at > eval_ts
    ):
        return AccessStatusAssessment(
            item_id=record.item_id,
            as_of=eval_ts,
            access_status=AccessStatus.PENDING,
            availability_status=AvailabilityStatus.PENDING,
            is_accessible=False,
            is_withheld=False,
            is_missing=False,
            is_pending=True,
            is_delayed=False,
            is_uncertain=False,
            reason="Observation is not yet available at as_of",
        )

    return AccessStatusAssessment(
        item_id=record.item_id,
        as_of=eval_ts,
        access_status=AccessStatus.UNCERTAIN,
        availability_status=AvailabilityStatus.UNCERTAIN,
        is_accessible=False,
        is_withheld=False,
        is_missing=False,
        is_pending=False,
        is_delayed=False,
        is_uncertain=True,
        reason="Availability time cannot be established",
    )
