"""Delayed and overdue observation detection (Section 36.1 & 36.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp
from ..history.temporal import KnowledgeTimeSource
from .actual_availability import resolve_actual_availability
from .expected_availability import get_expected_publication_time
from .publication_lag import PublicationLagSpec
from .types import (
    AccessStatus,
    AvailabilityRecord,
    _non_negative_timedelta,
    _req_utc,
    _timedelta_to_seconds_decimal,
)

__all__ = (
    "TimelinessStatus",
    "DelayAssessment",
    "assess_delay",
    "is_overdue",
)


class TimelinessStatus(StrEnum):
    """Timeliness classification relative to scheduled publication and grace period."""

    ON_TIME = "on_time"
    DELAYED = "delayed"
    PENDING = "pending"
    OVERDUE = "overdue"
    WITHHELD = "withheld"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True, slots=True, kw_only=True)
class DelayAssessment:
    """Structured timeliness assessment as of an explicit evaluation timestamp."""

    item_id: str
    as_of: datetime
    expected_publication_time: datetime | None
    actual_available_at: datetime | None
    grace_period: timedelta
    timeliness: TimelinessStatus
    delay_duration: timedelta | None
    delay_seconds: Decimal | None
    is_delayed: bool
    is_overdue: bool


def assess_delay(
    record: AvailabilityRecord,
    *,
    as_of: datetime | UTCTimestamp,
    lag: PublicationLagSpec | None = None,
    grace_period: timedelta | None = None,
    knowledge_source: KnowledgeTimeSource = KnowledgeTimeSource.AVAILABLE_AT,
) -> DelayAssessment:
    """Evaluate whether ``record`` is on time, delayed, pending, or overdue at ``as_of``."""
    if not isinstance(record, AvailabilityRecord):
        raise TypeError("record must be an AvailabilityRecord")
    eval_ts = _req_utc(as_of, "as_of")
    grace = _non_negative_timedelta(
        grace_period if grace_period is not None else (lag.grace_period if lag is not None else timedelta(0)),
        "grace_period",
    )

    expected_at = get_expected_publication_time(record, lag=lag)
    actual = resolve_actual_availability(record, knowledge_source=knowledge_source)

    if record.access_status in (AccessStatus.WITHHELD, AccessStatus.RESTRICTED, AccessStatus.EMBARGOED):
        return DelayAssessment(
            item_id=record.item_id,
            as_of=eval_ts,
            expected_publication_time=expected_at,
            actual_available_at=None,
            grace_period=grace,
            timeliness=TimelinessStatus.WITHHELD,
            delay_duration=None,
            delay_seconds=None,
            is_delayed=False,
            is_overdue=False,
        )

    actual_ts = actual.actual_available_at if (actual.is_accessible and actual.actual_available_at is not None and actual.actual_available_at <= eval_ts) else None

    if expected_at is None:
        return DelayAssessment(
            item_id=record.item_id,
            as_of=eval_ts,
            expected_publication_time=None,
            actual_available_at=actual_ts,
            grace_period=grace,
            timeliness=TimelinessStatus.UNCERTAIN,
            delay_duration=None,
            delay_seconds=None,
            is_delayed=False,
            is_overdue=False,
        )

    deadline = expected_at + grace

    if actual_ts is not None:
        if actual_ts > deadline:
            delay = actual_ts - expected_at
            return DelayAssessment(
                item_id=record.item_id,
                as_of=eval_ts,
                expected_publication_time=expected_at,
                actual_available_at=actual_ts,
                grace_period=grace,
                timeliness=TimelinessStatus.DELAYED,
                delay_duration=delay,
                delay_seconds=_timedelta_to_seconds_decimal(delay),
                is_delayed=True,
                is_overdue=False,
            )
        return DelayAssessment(
            item_id=record.item_id,
            as_of=eval_ts,
            expected_publication_time=expected_at,
            actual_available_at=actual_ts,
            grace_period=grace,
            timeliness=TimelinessStatus.ON_TIME,
            delay_duration=timedelta(0),
            delay_seconds=Decimal("0"),
            is_delayed=False,
            is_overdue=False,
        )

    # Not yet available as of eval_ts
    if eval_ts > deadline:
        overdue_by = eval_ts - expected_at
        return DelayAssessment(
            item_id=record.item_id,
            as_of=eval_ts,
            expected_publication_time=expected_at,
            actual_available_at=None,
            grace_period=grace,
            timeliness=TimelinessStatus.OVERDUE,
            delay_duration=overdue_by,
            delay_seconds=_timedelta_to_seconds_decimal(overdue_by),
            is_delayed=False,
            is_overdue=True,
        )

    return DelayAssessment(
        item_id=record.item_id,
        as_of=eval_ts,
        expected_publication_time=expected_at,
        actual_available_at=None,
        grace_period=grace,
        timeliness=TimelinessStatus.PENDING,
        delay_duration=None,
        delay_seconds=None,
        is_delayed=False,
        is_overdue=False,
    )


def is_overdue(
    record: AvailabilityRecord,
    *,
    as_of: datetime | UTCTimestamp,
    lag: PublicationLagSpec | None = None,
    grace_period: timedelta | None = None,
    knowledge_source: KnowledgeTimeSource = KnowledgeTimeSource.AVAILABLE_AT,
) -> bool:
    """Return True if ``record`` is unavailable at ``as_of`` past its expected publication + grace period (Section 36.2)."""
    return assess_delay(
        record,
        as_of=as_of,
        lag=lag,
        grace_period=grace_period,
        knowledge_source=knowledge_source,
    ).is_overdue
