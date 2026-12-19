"""Point-in-time availability queries without look-ahead bias or timestamp fabrication (Section 36.2)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ..history.temporal import (
    KnowledgeTimeSource,
    MissingTimestampPolicy,
    TemporalEligibilityStatus,
)
from ..types import Observation
from .actual_availability import resolve_actual_availability
from .types import (
    AccessStatus,
    AvailabilityRecord,
    AvailabilityStatus,
    _req_utc,
    record_from_observation,
)

__all__ = (
    "PointInTimeAvailabilityResult",
    "evaluate_point_in_time_availability",
    "is_available_as_of",
    "get_available_observations",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PointInTimeAvailabilityResult:
    """Detailed point-in-time availability outcome as of an explicit UTC evaluation timestamp."""

    item_id: str
    as_of: datetime
    actual_available_at: datetime | None
    knowledge_source: KnowledgeTimeSource
    availability_status: AvailabilityStatus
    temporal_status: TemporalEligibilityStatus
    reason: str

    @property
    def is_available(self) -> bool:
        return self.temporal_status is TemporalEligibilityStatus.ELIGIBLE


def evaluate_point_in_time_availability(
    subject: AvailabilityRecord | Observation,
    *,
    as_of: datetime | UTCTimestamp,
    knowledge_source: KnowledgeTimeSource = KnowledgeTimeSource.AVAILABLE_AT,
    missing_timestamp_policy: MissingTimestampPolicy = MissingTimestampPolicy.UNCERTAIN,
) -> PointInTimeAvailabilityResult:
    """Evaluate point-in-time availability of ``subject`` as of ``as_of`` without fabricating timestamps."""
    eval_ts = _req_utc(as_of, "as_of")
    rec = record_from_observation(subject) if isinstance(subject, Observation) else subject
    if not isinstance(rec, AvailabilityRecord):
        raise TypeError("subject must be an AvailabilityRecord or Observation")

    actual = resolve_actual_availability(rec, knowledge_source=knowledge_source)

    if rec.access_status in (AccessStatus.WITHHELD, AccessStatus.RESTRICTED, AccessStatus.EMBARGOED):
        return PointInTimeAvailabilityResult(
            item_id=rec.item_id,
            as_of=eval_ts,
            actual_available_at=actual.actual_available_at,
            knowledge_source=knowledge_source,
            availability_status=AvailabilityStatus.WITHHELD,
            temporal_status=TemporalEligibilityStatus.INELIGIBLE,
            reason=rec.access_restriction_reason or f"Observation is {rec.access_status.value}",
        )

    if rec.access_status is AccessStatus.MISSING:
        return PointInTimeAvailabilityResult(
            item_id=rec.item_id,
            as_of=eval_ts,
            actual_available_at=None,
            knowledge_source=knowledge_source,
            availability_status=AvailabilityStatus.MISSING,
            temporal_status=TemporalEligibilityStatus.INELIGIBLE,
            reason="Observation is explicitly marked missing",
        )

    if actual.actual_available_at is None:
        if rec.expected_available_at is not None and eval_ts < rec.expected_available_at:
            return PointInTimeAvailabilityResult(
                item_id=rec.item_id,
                as_of=eval_ts,
                actual_available_at=None,
                knowledge_source=knowledge_source,
                availability_status=AvailabilityStatus.PENDING,
                temporal_status=TemporalEligibilityStatus.INELIGIBLE,
                reason="Observation is not yet expected to be published at as_of",
            )
        if missing_timestamp_policy is MissingTimestampPolicy.ERROR:
            raise ValueError(
                f"Cannot establish point-in-time availability for {rec.item_id!r}: "
                f"{knowledge_source.value} timestamp is missing"
            )
        if missing_timestamp_policy is MissingTimestampPolicy.EXCLUDE:
            return PointInTimeAvailabilityResult(
                item_id=rec.item_id,
                as_of=eval_ts,
                actual_available_at=None,
                knowledge_source=knowledge_source,
                availability_status=AvailabilityStatus.UNCERTAIN,
                temporal_status=TemporalEligibilityStatus.INELIGIBLE,
                reason=f"Excluded under MissingTimestampPolicy.EXCLUDE ({knowledge_source.value} missing)",
            )
        return PointInTimeAvailabilityResult(
            item_id=rec.item_id,
            as_of=eval_ts,
            actual_available_at=None,
            knowledge_source=knowledge_source,
            availability_status=AvailabilityStatus.UNCERTAIN,
            temporal_status=TemporalEligibilityStatus.UNCERTAIN,
            reason=f"Availability time cannot be established ({knowledge_source.value} missing)",
        )

    if actual.actual_available_at <= eval_ts:
        status = (
            AvailabilityStatus.DELAYED
            if (rec.expected_available_at is not None and actual.actual_available_at > rec.expected_available_at)
            else AvailabilityStatus.AVAILABLE
        )
        return PointInTimeAvailabilityResult(
            item_id=rec.item_id,
            as_of=eval_ts,
            actual_available_at=actual.actual_available_at,
            knowledge_source=knowledge_source,
            availability_status=status,
            temporal_status=TemporalEligibilityStatus.ELIGIBLE,
            reason="Observation was available on or before as_of",
        )

    return PointInTimeAvailabilityResult(
        item_id=rec.item_id,
        as_of=eval_ts,
        actual_available_at=actual.actual_available_at,
        knowledge_source=knowledge_source,
        availability_status=AvailabilityStatus.PENDING,
        temporal_status=TemporalEligibilityStatus.INELIGIBLE,
        reason="Observation became available strictly after as_of (preventing look-ahead bias)",
    )


def is_available_as_of(
    subject: AvailabilityRecord | Observation,
    *,
    as_of: datetime | UTCTimestamp,
    knowledge_source: KnowledgeTimeSource = KnowledgeTimeSource.AVAILABLE_AT,
    missing_timestamp_policy: MissingTimestampPolicy = MissingTimestampPolicy.EXCLUDE,
) -> bool:
    """Return True strictly when ``subject`` is confirmed available on or before ``as_of`` (Section 36.2)."""
    res = evaluate_point_in_time_availability(
        subject,
        as_of=as_of,
        knowledge_source=knowledge_source,
        missing_timestamp_policy=missing_timestamp_policy,
    )
    return res.is_available


def get_available_observations(
    subjects: Iterable[AvailabilityRecord | Observation],
    *,
    as_of: datetime | UTCTimestamp,
    knowledge_source: KnowledgeTimeSource = KnowledgeTimeSource.AVAILABLE_AT,
    missing_timestamp_policy: MissingTimestampPolicy = MissingTimestampPolicy.EXCLUDE,
) -> tuple[AvailabilityRecord | Observation, ...]:
    """Filter ``subjects`` to those confirmed available on or before ``as_of`` (Section 36.2)."""
    eval_ts = _req_utc(as_of, "as_of")
    out: list[AvailabilityRecord | Observation] = []
    for item in subjects:
        if is_available_as_of(
            item,
            as_of=eval_ts,
            knowledge_source=knowledge_source,
            missing_timestamp_policy=missing_timestamp_policy,
        ):
            out.append(item)
    return tuple(out)
