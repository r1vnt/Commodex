"""Consistency validation for observation availability metadata (Section 36.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ..types import Observation
from .types import (
    AccessStatus,
    AvailabilityRecord,
    _opt_utc,
    record_from_observation,
)

__all__ = (
    "AvailabilityValidationIssue",
    "AvailabilityValidationReport",
    "validate_availability",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AvailabilityValidationIssue:
    """Single validation issue discovered in an availability record."""

    code: str
    message: str
    severity: str = "error"
    item_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class AvailabilityValidationReport:
    """Structured availability validation result."""

    is_valid: bool
    issues: tuple[AvailabilityValidationIssue, ...]

    @property
    def errors(self) -> tuple[AvailabilityValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "error")

    @property
    def warnings(self) -> tuple[AvailabilityValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "warning")


def validate_availability(
    subject: AvailabilityRecord | Observation,
    *,
    as_of: datetime | UTCTimestamp | None = None,
    require_known_availability_time: bool = False,
) -> AvailabilityValidationReport:
    """Validate temporal ordering and access-status consistency of ``subject`` (Section 36.2)."""
    rec = record_from_observation(subject) if isinstance(subject, Observation) else subject
    if not isinstance(rec, AvailabilityRecord):
        raise TypeError("subject must be an AvailabilityRecord or Observation")
    eval_ts = _opt_utc(as_of, "as_of")

    issues: list[AvailabilityValidationIssue] = []

    # Causal ordering: available_at / published_at / received_at / recorded_at relative to observed_at
    if not rec.is_forecast and rec.observed_at is not None:
        if rec.published_at is not None and rec.published_at < rec.observed_at:
            issues.append(
                AvailabilityValidationIssue(
                    code="PUBLISHED_BEFORE_OBSERVED",
                    message="published_at cannot precede observed_at for a non-forecast observation",
                    item_id=rec.item_id,
                )
            )
        if rec.available_at is not None and rec.available_at < rec.observed_at:
            issues.append(
                AvailabilityValidationIssue(
                    code="AVAILABLE_BEFORE_OBSERVED",
                    message="available_at cannot precede observed_at for a non-forecast observation",
                    item_id=rec.item_id,
                )
            )

    if rec.received_at is not None and rec.recorded_at is not None and rec.recorded_at < rec.received_at:
        issues.append(
            AvailabilityValidationIssue(
                code="RECORDED_BEFORE_RECEIVED",
                message="recorded_at cannot precede received_at",
                item_id=rec.item_id,
            )
        )

    # Access-status invariants
    if rec.access_status is AccessStatus.MISSING and rec.available_at is not None:
        issues.append(
            AvailabilityValidationIssue(
                code="MISSING_WITH_AVAILABLE_AT",
                message="Record marked MISSING cannot also specify an actual available_at timestamp",
                item_id=rec.item_id,
            )
        )

    if (
        rec.access_status in (AccessStatus.WITHHELD, AccessStatus.RESTRICTED, AccessStatus.EMBARGOED)
        and rec.access_restriction_reason is None
    ):
        issues.append(
            AvailabilityValidationIssue(
                code="WITHHELD_WITHOUT_REASON",
                message=f"Record marked {rec.access_status.value} should specify access_restriction_reason",
                severity="warning",
                item_id=rec.item_id,
            )
        )

    # Forecast invariants
    if rec.is_forecast and rec.forecast_issued_at is None:
        issues.append(
            AvailabilityValidationIssue(
                code="FORECAST_MISSING_ISSUED_AT",
                message="Forecast availability record must include forecast_issued_at for point-in-time accuracy",
                item_id=rec.item_id,
            )
        )

    # Strict availability-time check
    if require_known_availability_time and rec.access_status is AccessStatus.ACCESSIBLE and rec.available_at is None:
        issues.append(
            AvailabilityValidationIssue(
                code="UNCERTAIN_AVAILABILITY_TIME",
                message="Accessible record lacks available_at timestamp (availability time is uncertain)",
                item_id=rec.item_id,
            )
        )

    # Point-in-time look-ahead warning if as_of is supplied and available_at > as_of
    if eval_ts is not None and rec.available_at is not None and rec.available_at > eval_ts:
        issues.append(
            AvailabilityValidationIssue(
                code="AVAILABLE_AFTER_AS_OF",
                message="available_at lies strictly after the evaluation timestamp as_of (not yet available)",
                severity="warning",
                item_id=rec.item_id,
            )
        )

    return AvailabilityValidationReport(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
