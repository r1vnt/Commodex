"""Aggregate availability coverage reporting across observation collections (Section 36)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ..history.temporal import KnowledgeTimeSource
from .access_status import classify_access_status
from .delayed import assess_delay
from .publication_lag import PublicationLagSpec
from .stale import StalenessPolicy, assess_staleness
from .types import AvailabilityRecord, _req_utc

__all__ = (
    "AvailabilityCoverageReport",
    "compute_availability_coverage",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class AvailabilityCoverageReport:
    """Aggregate breakdown of availability, delay, staleness, and access coverage as of ``as_of``."""

    as_of: datetime
    total_count: int
    available_count: int
    on_time_count: int
    delayed_count: int
    pending_count: int
    missing_count: int
    overdue_count: int
    withheld_count: int
    uncertain_count: int
    stale_count: int
    fresh_available_count: int
    availability_ratio: Decimal
    fresh_availability_ratio: Decimal


def compute_availability_coverage(
    records: Sequence[AvailabilityRecord],
    *,
    as_of: datetime | UTCTimestamp,
    staleness_policy: StalenessPolicy | None = None,
    lag: PublicationLagSpec | None = None,
    grace_period: timedelta | None = None,
    knowledge_source: KnowledgeTimeSource = KnowledgeTimeSource.AVAILABLE_AT,
) -> AvailabilityCoverageReport:
    """Compute availability coverage counts and exact ``Decimal`` ratios across ``records``."""
    eval_ts = _req_utc(as_of, "as_of")
    seq = tuple(records)
    for r in seq:
        if not isinstance(r, AvailabilityRecord):
            raise TypeError("All records must be AvailabilityRecord instances")

    avail = on_time = delayed = pending = missing = overdue = withheld = uncertain = stale = fresh_avail = 0

    for rec in seq:
        acc = classify_access_status(
            rec,
            as_of=eval_ts,
            lag=lag,
            grace_period=grace_period,
            knowledge_source=knowledge_source,
        )
        del_ass = assess_delay(
            rec,
            as_of=eval_ts,
            lag=lag,
            grace_period=grace_period,
            knowledge_source=knowledge_source,
        )
        if del_ass.is_overdue:
            overdue += 1

        if acc.is_accessible:
            avail += 1
            if acc.is_delayed:
                delayed += 1
            else:
                on_time += 1
            if staleness_policy is not None:
                st_ass = assess_staleness(rec, as_of=eval_ts, policy=staleness_policy)
                if st_ass.is_stale:
                    stale += 1
                else:
                    fresh_avail += 1
            else:
                fresh_avail += 1
        elif acc.is_withheld:
            withheld += 1
        elif acc.is_missing:
            missing += 1
        elif acc.is_pending:
            pending += 1
        else:
            uncertain += 1

    total = len(seq)
    avail_ratio = (Decimal(avail) / Decimal(total)) if total > 0 else _ZERO
    fresh_ratio = (Decimal(fresh_avail) / Decimal(total)) if total > 0 else _ZERO

    return AvailabilityCoverageReport(
        as_of=eval_ts,
        total_count=total,
        available_count=avail,
        on_time_count=on_time,
        delayed_count=delayed,
        pending_count=pending,
        missing_count=missing,
        overdue_count=overdue,
        withheld_count=withheld,
        uncertain_count=uncertain,
        stale_count=stale,
        fresh_available_count=fresh_avail,
        availability_ratio=avail_ratio,
        fresh_availability_ratio=fresh_ratio,
    )
