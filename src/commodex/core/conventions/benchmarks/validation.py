"""Cross-rule validation for benchmark conventions."""

from __future__ import annotations

from .enums import CessationAction
from .types import BenchmarkConvention

__all__ = [
    "BenchmarkValidationError",
    "ensure_valid_benchmark_convention",
    "validate_benchmark_convention",
]


class BenchmarkValidationError(ValueError):
    """Raised when a :class:`BenchmarkConvention` fails cross-field validation."""

    def __init__(self, issues: tuple[str, ...]) -> None:
        self.issues = issues
        super().__init__("; ".join(issues))


def validate_benchmark_convention(convention: BenchmarkConvention) -> tuple[str, ...]:
    """Validate internal consistency of a :class:`BenchmarkConvention`."""
    if not isinstance(convention, BenchmarkConvention):
        raise TypeError("convention must be a BenchmarkConvention")

    issues: list[str] = []

    if (
        convention.methodology is not None
        and convention.methodology.methodology_id != convention.methodology_id
    ):
        issues.append(
            f"methodology.methodology_id ({convention.methodology.methodology_id}) "
            f"does not match methodology_id ({convention.methodology_id})"
        )

    if convention.publication is not None:
        if convention.publication.assessment_calendar_id != convention.assessment_calendar_id:
            issues.append(
                "publication.assessment_calendar_id does not match assessment_calendar_id"
            )
        if convention.publication.publication_calendar_id != convention.publication_calendar_id:
            issues.append(
                "publication.publication_calendar_id does not match publication_calendar_id"
            )

    if convention.identifiers is not None:
        if convention.identifiers.benchmark_id != convention.benchmark_id:
            issues.append("identifiers.benchmark_id does not match benchmark_id")
        if convention.identifiers.provider_id != convention.provider_id:
            issues.append("identifiers.provider_id does not match provider_id")

    for step in convention.fallback_policy.steps:
        if step.substitute_benchmark_id == convention.benchmark_id:
            issues.append(
                f"fallback step priority={step.priority} cannot reference benchmark_id itself"
            )

    cess = convention.cessation_policy
    if cess.action is CessationAction.SUCCESSOR_BENCHMARK and cess.successor_benchmark_id is None:
        issues.append("SUCCESSOR_BENCHMARK cessation action requires successor_benchmark_id")
    if cess.successor_benchmark_id == convention.benchmark_id:
        issues.append("cessation_policy.successor_benchmark_id cannot reference benchmark_id itself")

    for sub in convention.substitutions:
        if sub.original_benchmark_id != convention.benchmark_id:
            issues.append(
                f"substitution rule original_benchmark_id ({sub.original_benchmark_id}) "
                f"does not match benchmark_id ({convention.benchmark_id})"
            )

    return tuple(issues)


def ensure_valid_benchmark_convention(convention: BenchmarkConvention) -> BenchmarkConvention:
    """Validate ``convention`` and raise :class:`BenchmarkValidationError` on issues."""
    issues = validate_benchmark_convention(convention)
    if issues:
        raise BenchmarkValidationError(issues)
    return convention
