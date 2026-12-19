"""Validation for observation paths, settlement eligibility, and barrier epistemology (Section 34)."""

from __future__ import annotations

from dataclasses import dataclass

from .barrier_monitoring import BarrierMonitoringResult
from .types import BarrierMonitoringOutcome, ObservationPath

__all__ = (
    "PathValidationIssue",
    "PathValidationResult",
    "validate_path_for_realised_settlement",
    "validate_barrier_result_for_settlement",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PathValidationIssue:
    """Structured diagnostic emitted during observation path validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class PathValidationResult:
    """Immutable validation report for observation paths."""

    is_valid: bool
    issues: tuple[PathValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_path_for_realised_settlement(
    path: ObservationPath,
    *,
    require_complete: bool = True,
    require_continuous_verified: bool = False,
) -> PathValidationResult:
    """Verify ``path`` contains only realised observations and meets completeness/continuity requirements."""
    if not isinstance(path, ObservationPath):
        raise TypeError("path must be an ObservationPath")
    issues: list[PathValidationIssue] = []

    if not path.is_realised_only:
        issues.append(
            PathValidationIssue(
                code="NON_REALISED_PATH",
                message=(
                    f"Path {path.path_id!r} (category={path.category.value!r}) contains forecast, scenario, "
                    "or simulated observations and cannot be used for realised contractual settlement"
                ),
                field_path="category",
            )
        )
    if require_complete and not path.is_complete:
        issues.append(
            PathValidationIssue(
                code="INCOMPLETE_PATH",
                message=f"Path {path.path_id!r} is incomplete (is_complete=False)",
                field_path="is_complete",
            )
        )
    if require_continuous_verified and not path.is_continuous_verified:
        issues.append(
            PathValidationIssue(
                code="CONTINUOUS_MONITORING_UNVERIFIED",
                message=(
                    f"Path {path.path_id!r} has density={path.sampling_density.value!r} and does not satisfy "
                    "verified continuous monitoring"
                ),
                field_path="sampling_density",
            )
        )

    return PathValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_barrier_result_for_settlement(result: BarrierMonitoringResult) -> PathValidationResult:
    """Verify a :class:`BarrierMonitoringResult` is conclusively confirmed for settlement."""
    if not isinstance(result, BarrierMonitoringResult):
        raise TypeError("result must be a BarrierMonitoringResult")
    issues: list[PathValidationIssue] = []

    if result.outcome not in (
        BarrierMonitoringOutcome.CONFIRMED_TRIGGERED,
        BarrierMonitoringOutcome.CONFIRMED_NOT_TRIGGERED,
    ) or not result.is_confirmed_realised:
        issues.append(
            PathValidationIssue(
                code="BARRIER_OUTCOME_NOT_CONFIRMED",
                message=(
                    f"Barrier outcome {result.outcome.value!r} (is_confirmed_realised={result.is_confirmed_realised}) "
                    "is not conclusive for contractual settlement"
                ),
                field_path="outcome",
            )
        )

    return PathValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
