"""Combined availability eligibility evaluation across PIT, access, delay, staleness, and forecast policies (Section 36)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from ....core.calendar.types import UTCTimestamp
from ..history.temporal import (
    KnowledgeTimeSource,
    MissingTimestampPolicy,
    TemporalEligibilityStatus,
)
from .access_status import AccessStatusAssessment, classify_access_status
from .delayed import DelayAssessment, assess_delay
from .point_in_time import PointInTimeAvailabilityResult, evaluate_point_in_time_availability
from .publication_lag import PublicationLagSpec
from .stale import StalenessAssessment, StalenessPolicy, assess_staleness
from .types import AvailabilityRecord, _req_utc

__all__ = (
    "AvailabilityEligibilityResult",
    "evaluate_availability_eligibility",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AvailabilityEligibilityResult:
    """Comprehensive availability eligibility verdict as of an explicit evaluation timestamp."""

    item_id: str
    as_of: datetime
    status: TemporalEligibilityStatus
    pit_result: PointInTimeAvailabilityResult
    access_assessment: AccessStatusAssessment
    delay_assessment: DelayAssessment
    staleness_assessment: StalenessAssessment | None
    reasons: tuple[str, ...]

    @property
    def is_eligible(self) -> bool:
        return self.status is TemporalEligibilityStatus.ELIGIBLE


def evaluate_availability_eligibility(
    record: AvailabilityRecord,
    *,
    as_of: datetime | UTCTimestamp,
    staleness_policy: StalenessPolicy | None = None,
    lag: PublicationLagSpec | None = None,
    grace_period: timedelta | None = None,
    knowledge_source: KnowledgeTimeSource = KnowledgeTimeSource.AVAILABLE_AT,
    missing_timestamp_policy: MissingTimestampPolicy = MissingTimestampPolicy.UNCERTAIN,
    allow_delayed: bool = True,
    allow_forecast: bool = False,
) -> AvailabilityEligibilityResult:
    """Determine whether ``record`` is eligible for use at explicit ``as_of``."""
    if not isinstance(record, AvailabilityRecord):
        raise TypeError("record must be an AvailabilityRecord")
    eval_ts = _req_utc(as_of, "as_of")

    pit = evaluate_point_in_time_availability(
        record,
        as_of=eval_ts,
        knowledge_source=knowledge_source,
        missing_timestamp_policy=missing_timestamp_policy,
    )
    access = classify_access_status(
        record,
        as_of=eval_ts,
        lag=lag,
        grace_period=grace_period,
        knowledge_source=knowledge_source,
    )
    delay = assess_delay(
        record,
        as_of=eval_ts,
        lag=lag,
        grace_period=grace_period,
        knowledge_source=knowledge_source,
    )
    stale = (
        assess_staleness(record, as_of=eval_ts, policy=staleness_policy)
        if staleness_policy is not None
        else None
    )

    reasons: list[str] = []
    ineligible = False
    uncertain = False

    if record.is_forecast and not allow_forecast:
        ineligible = True
        reasons.append("Forecast observation is not permitted when allow_forecast=False")

    if pit.temporal_status is TemporalEligibilityStatus.INELIGIBLE:
        ineligible = True
        reasons.append(pit.reason)
    elif pit.temporal_status is TemporalEligibilityStatus.UNCERTAIN:
        uncertain = True
        reasons.append(pit.reason)

    if not allow_delayed and delay.is_delayed:
        ineligible = True
        reasons.append("Delayed publication is not permitted when allow_delayed=False")

    if stale is not None and stale.is_stale:
        ineligible = True
        reasons.append(stale.reason)
    elif stale is not None and stale.is_uncertain and not ineligible:
        uncertain = True
        reasons.append(stale.reason)

    if ineligible:
        status = TemporalEligibilityStatus.INELIGIBLE
    elif uncertain:
        status = TemporalEligibilityStatus.UNCERTAIN
    else:
        status = TemporalEligibilityStatus.ELIGIBLE

    return AvailabilityEligibilityResult(
        item_id=record.item_id,
        as_of=eval_ts,
        status=status,
        pit_result=pit,
        access_assessment=access,
        delay_assessment=delay,
        staleness_assessment=stale,
        reasons=tuple(reasons),
    )
