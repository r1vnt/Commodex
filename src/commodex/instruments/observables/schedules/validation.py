"""Validation for observation schedules and continuous-vs-discrete monitoring integrity (Section 28)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..types import ObservationWindow
from .base import BaseObservationSchedule
from .delivery_matched import DeliveryMatchedObservationSchedule
from .publication_schedule import PublicationObservationSchedule
from .types import MonitoringMode

__all__ = (
    "ScheduleValidationIssue",
    "ScheduleValidationResult",
    "ensure_monitoring_mode_compatibility",
    "validate_observation_schedule",
    "validate_delivery_matched_alignment",
    "validate_publication_expectations",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ScheduleValidationIssue:
    """Structured diagnostic emitted during observation schedule validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class ScheduleValidationResult:
    """Immutable validation report for observation schedules."""

    is_valid: bool
    issues: tuple[ScheduleValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def ensure_monitoring_mode_compatibility(
    schedule: BaseObservationSchedule,
    *,
    required_mode: MonitoringMode,
) -> None:
    """Reject substituting a discrete/daily schedule where continuous monitoring is contractually required."""
    if not isinstance(schedule, BaseObservationSchedule):
        raise TypeError("schedule must be a BaseObservationSchedule")
    if required_mode is MonitoringMode.CONTINUOUS and not schedule.requires_continuous_monitoring:
        raise ValueError(
            f"Schedule {schedule.schedule_id!r} uses monitoring_mode={schedule.monitoring_mode.value!r}, "
            "which cannot satisfy a contractual CONTINUOUS monitoring requirement"
        )
    if required_mode is MonitoringMode.DISCRETE and schedule.requires_continuous_monitoring:
        raise ValueError(
            f"Continuous schedule {schedule.schedule_id!r} cannot be silently substituted for a DISCRETE schedule"
        )


def validate_observation_schedule(
    schedule: BaseObservationSchedule,
    *,
    required_monitoring_mode: MonitoringMode | None = None,
) -> ScheduleValidationResult:
    """Validate structural integrity and monitoring-mode compatibility of an observation schedule."""
    if not isinstance(schedule, BaseObservationSchedule):
        raise TypeError("schedule must be a BaseObservationSchedule")
    issues: list[ScheduleValidationIssue] = []

    if required_monitoring_mode is not None:
        if required_monitoring_mode is MonitoringMode.CONTINUOUS and not schedule.requires_continuous_monitoring:
            issues.append(
                ScheduleValidationIssue(
                    code="CONTINUOUS_MONITORING_REQUIRED",
                    message=(
                        f"Schedule {schedule.schedule_id!r} ({schedule.monitoring_mode.value}) cannot satisfy "
                        "continuous monitoring; do not equate discrete/daily sampling with continuous monitoring"
                    ),
                    field_path="monitoring_mode",
                )
            )
        elif required_monitoring_mode is MonitoringMode.DISCRETE and schedule.requires_continuous_monitoring:
            issues.append(
                ScheduleValidationIssue(
                    code="DISCRETE_SCHEDULE_REQUIRED",
                    message=f"Continuous schedule {schedule.schedule_id!r} cannot satisfy discrete sampling",
                    field_path="monitoring_mode",
                )
            )

    return ScheduleValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_delivery_matched_alignment(
    schedule: DeliveryMatchedObservationSchedule,
    expected_delivery_intervals: Sequence[ObservationWindow],
) -> ScheduleValidationResult:
    """Verify 1:1 exact alignment between a delivery-matched schedule and expected delivery intervals."""
    if not isinstance(schedule, DeliveryMatchedObservationSchedule):
        raise TypeError("schedule must be a DeliveryMatchedObservationSchedule")
    issues: list[ScheduleValidationIssue] = []

    expected = tuple(expected_delivery_intervals)
    if schedule.delivery_intervals != expected:
        issues.append(
            ScheduleValidationIssue(
                code="DELIVERY_INTERVAL_ALIGNMENT_MISMATCH",
                message=(
                    f"Schedule has {len(schedule.delivery_intervals)} interval(s) vs "
                    f"{len(expected)} expected delivery interval(s), or interval boundaries differ"
                ),
                field_path="delivery_intervals",
            )
        )

    return ScheduleValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_publication_expectations(schedule: PublicationObservationSchedule) -> ScheduleValidationResult:
    """Verify expected publication timestamps do not precede their corresponding observation instants/window starts."""
    if not isinstance(schedule, PublicationObservationSchedule):
        raise TypeError("schedule must be a PublicationObservationSchedule")
    issues: list[ScheduleValidationIssue] = []

    for exp in schedule.expectations:
        key = exp.observation_key
        if key.instant is not None and exp.expected_published_at < key.instant:
            issues.append(
                ScheduleValidationIssue(
                    code="PUBLICATION_BEFORE_OBSERVATION",
                    message="expected_published_at precedes observation instant",
                    field_path="expectations",
                )
            )
        elif key.window is not None and exp.expected_published_at < key.window.end:
            issues.append(
                ScheduleValidationIssue(
                    code="PUBLICATION_BEFORE_WINDOW_END",
                    message="expected_published_at precedes observation window end",
                    field_path="expectations",
                )
            )

    return ScheduleValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
