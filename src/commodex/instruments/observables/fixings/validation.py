"""Validation for fixing requirements, resolved series, and settlement readiness (Section 30)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .final import is_final_fixing_available
from .fixing_progress import get_fixing_progress
from .fixing_requirement import FixingRequirement
from .fixing_series import FixingSeries
from .partial import PartialFixingScenario

__all__ = (
    "FixingValidationIssue",
    "FixingValidationResult",
    "validate_fixing_requirements",
    "validate_fixing_series_for_settlement",
    "validate_not_hypothetical_settlement",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingValidationIssue:
    """Structured diagnostic emitted during fixing validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingValidationResult:
    """Immutable validation report for fixing schedules and series."""

    is_valid: bool
    issues: tuple[FixingValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_fixing_requirements(requirements: Sequence[FixingRequirement]) -> FixingValidationResult:
    """Check uniqueness of requirement IDs and observation keys across a fixing schedule."""
    issues: list[FixingValidationIssue] = []
    if not requirements:
        issues.append(
            FixingValidationIssue(
                code="EMPTY_FIXING_REQUIREMENTS",
                message="Fixing requirements sequence cannot be empty",
                field_path="requirements",
            )
        )
        return FixingValidationResult(is_valid=False, issues=tuple(issues))

    seen_ids: set[str] = set()
    seen_keys: set[tuple[str, object]] = set()
    for req in requirements:
        if req.requirement_id in seen_ids:
            issues.append(
                FixingValidationIssue(
                    code="DUPLICATE_REQUIREMENT_ID",
                    message=f"Duplicate requirement_id {req.requirement_id!r}",
                    field_path="requirement_id",
                )
            )
        seen_ids.add(req.requirement_id)
        sig = (req.observable_reference, req.observation_key)
        if sig in seen_keys:
            issues.append(
                FixingValidationIssue(
                    code="DUPLICATE_OBSERVATION_KEY",
                    message=f"Duplicate fixing requirement for {req.observable_reference!r} at {req.observation_key}",
                    field_path="observation_key",
                )
            )
        seen_keys.add(sig)

    return FixingValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_fixing_series_for_settlement(
    series: FixingSeries,
    *,
    require_final: bool = True,
) -> FixingValidationResult:
    """Validate whether a resolved :class:`FixingSeries` is ready for contractual settlement."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    issues: list[FixingValidationIssue] = []
    progress = get_fixing_progress(series)

    if progress.missing_count > 0:
        issues.append(
            FixingValidationIssue(
                code="MISSING_FIXINGS",
                message=f"{progress.missing_count} required fixing(s) are missing",
                field_path="entries",
            )
        )
    if progress.rejected_count > 0:
        issues.append(
            FixingValidationIssue(
                code="REJECTED_FIXINGS",
                message=f"{progress.rejected_count} required fixing(s) were rejected without a valid replacement",
                field_path="entries",
            )
        )
    if progress.pending_count > 0:
        issues.append(
            FixingValidationIssue(
                code="PENDING_FIXINGS",
                message=f"{progress.pending_count} required fixing(s) are still pending",
                field_path="entries",
            )
        )
    if require_final and progress.accepted_count == progress.expected_count and not is_final_fixing_available(series):
        issues.append(
            FixingValidationIssue(
                code="PRELIMINARY_FIXINGS_UNFINALISED",
                message=f"{progress.preliminary_count} accepted fixing(s) are still preliminary",
                field_path="entries",
            )
        )

    return FixingValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_not_hypothetical_settlement(scenario: PartialFixingScenario) -> FixingValidationResult:
    """Block treating a partial-fixing hypothetical scenario average as a final settlement fixing."""
    if not isinstance(scenario, PartialFixingScenario):
        raise TypeError("scenario must be a PartialFixingScenario")
    issues: list[FixingValidationIssue] = []
    if scenario.is_hypothetical_scenario or not scenario.is_final_settlement:
        issues.append(
            FixingValidationIssue(
                code="HYPOTHETICAL_NOT_FINAL_SETTLEMENT",
                message=(
                    f"PartialFixingScenario for {scenario.series_id!r} contains hypothetical remaining "
                    "observations and cannot be used as a final settlement fixing"
                ),
                field_path="is_final_settlement",
            )
        )
    return FixingValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
