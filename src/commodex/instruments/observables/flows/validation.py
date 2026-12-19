"""Validation and interval-anomaly detection for commodity flow observables (Section 17.2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..types import ObservationWindow
from .types import (
    FlowMeasurementType,
    FlowObservation,
    GapTreatmentPolicy,
    IntervalAnomalyReport,
)

__all__ = (
    "FlowValidationIssue",
    "FlowValidationResult",
    "detect_interval_anomalies",
    "validate_flow_observation",
    "validate_flow_series",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FlowValidationIssue:
    """Structured diagnostic emitted during flow observation validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class FlowValidationResult:
    """Immutable validation report for flow observations and interval series."""

    is_valid: bool
    issues: tuple[FlowValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def detect_interval_anomalies(observations: Sequence[FlowObservation]) -> IntervalAnomalyReport:
    """Detect incomplete intervals, duplicates, overlapping windows, and measurement gaps across a flow series."""
    items = tuple(observations)
    incomplete: list[int] = []
    windows: list[ObservationWindow] = []
    seen: set[tuple[object, object]] = set()
    duplicates: list[ObservationWindow] = []

    for idx, obs in enumerate(items):
        if not obs.is_complete_interval:
            incomplete.append(idx)
        if obs.interval is not None:
            key = (obs.interval.start, obs.interval.end)
            if key in seen:
                duplicates.append(obs.interval)
            else:
                seen.add(key)
                windows.append(obs.interval)

    windows.sort(key=lambda w: (w.start, w.end))
    overlaps: list[tuple[ObservationWindow, ObservationWindow]] = []
    gaps: list[ObservationWindow] = []

    for i in range(len(windows) - 1):
        w0, w1 = windows[i], windows[i + 1]
        if w1.start < w0.end:
            overlaps.append((w0, w1))
        elif w1.start > w0.end:
            gaps.append(ObservationWindow(start=w0.end, end=w1.start))

    return IntervalAnomalyReport(
        incomplete_indices=tuple(incomplete),
        duplicate_intervals=tuple(duplicates),
        overlapping_pairs=tuple(overlaps),
        gaps=tuple(gaps),
    )


def validate_flow_observation(obs: FlowObservation) -> FlowValidationResult:
    """Validate dimensional and temporal metadata on a single :class:`FlowObservation`."""
    if not isinstance(obs, FlowObservation):
        raise TypeError("obs must be a FlowObservation")
    issues: list[FlowValidationIssue] = []

    if obs.measurement_type is FlowMeasurementType.INSTANTANEOUS_RATE and obs.observed_at is None:
        issues.append(
            FlowValidationIssue(
                code="INSTANTANEOUS_RATE_MISSING_TIMESTAMP",
                message=f"Instantaneous rate {obs.flow_id!r} requires observed_at timestamp",
                field_path="observed_at",
            )
        )
    if obs.measurement_type in {
        FlowMeasurementType.INTERVAL_AVERAGE_RATE,
        FlowMeasurementType.INTERVAL_QUANTITY,
    } and obs.interval is None:
        issues.append(
            FlowValidationIssue(
                code="INTERVAL_FLOW_MISSING_WINDOW",
                message=f"Flow {obs.flow_id!r} ({obs.measurement_type.value}) requires an ObservationWindow interval",
                field_path="interval",
            )
        )
    if not obs.is_complete_interval:
        issues.append(
            FlowValidationIssue(
                code="INCOMPLETE_FLOW_INTERVAL",
                message=f"Flow {obs.flow_id!r} is marked as an incomplete measurement interval",
                severity="warning",
                field_path="is_complete_interval",
            )
        )

    return FlowValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_flow_series(
    observations: Sequence[FlowObservation],
    *,
    gap_policy: GapTreatmentPolicy | str = GapTreatmentPolicy.PROHIBIT_ZERO_ASSUMPTION,
    allow_incomplete: bool = False,
) -> FlowValidationResult:
    """Validate an interval flow series for duplicates, overlaps, incomplete intervals, and measurement gaps."""
    items = tuple(observations)
    gpol = GapTreatmentPolicy(str(gap_policy).strip().lower())
    issues: list[FlowValidationIssue] = []

    for idx, obs in enumerate(items):
        res = validate_flow_observation(obs)
        for iss in res.issues:
            sev = "error" if (iss.code == "INCOMPLETE_FLOW_INTERVAL" and not allow_incomplete) else iss.severity
            issues.append(
                FlowValidationIssue(
                    code=iss.code,
                    message=f"[{idx}] {iss.message}",
                    severity=sev,
                    field_path=f"[{idx}].{iss.field_path}" if iss.field_path else f"[{idx}]",
                )
            )

    anomalies = detect_interval_anomalies(items)
    if anomalies.duplicate_intervals:
        issues.append(
            FlowValidationIssue(
                code="DUPLICATE_FLOW_INTERVALS",
                message=f"Found {len(anomalies.duplicate_intervals)} duplicate flow interval(s)",
                field_path="interval",
            )
        )
    if anomalies.overlapping_pairs:
        issues.append(
            FlowValidationIssue(
                code="OVERLAPPING_FLOW_INTERVALS",
                message=f"Found {len(anomalies.overlapping_pairs)} overlapping flow interval pair(s)",
                field_path="interval",
            )
        )
    if anomalies.gaps:
        if gpol is GapTreatmentPolicy.PROHIBIT_ZERO_ASSUMPTION:
            issues.append(
                FlowValidationIssue(
                    code="MEASUREMENT_GAPS_DETECTED",
                    message=(
                        f"Found {len(anomalies.gaps)} measurement gap(s); gaps cannot be assumed to be zero flow"
                    ),
                    severity="error",
                    field_path="interval",
                )
            )
        elif gpol is GapTreatmentPolicy.FLAG_GAP:
            issues.append(
                FlowValidationIssue(
                    code="MEASUREMENT_GAPS_DETECTED",
                    message=f"Found {len(anomalies.gaps)} measurement gap(s)",
                    severity="warning",
                    field_path="interval",
                )
            )

    return FlowValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
