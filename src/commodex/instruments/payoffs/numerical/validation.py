"""Validation utilities for numerical policies, inputs, and backend compatibility (Section 35)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from .non_finite import is_infinite_value, is_nan_value
from .policies import NumericalPolicy
from .types import ComparisonContext, NonFinitePolicy, NumericalBackendKind

__all__ = (
    "NumericalValidationIssue",
    "NumericalValidationReport",
    "validate_numerical_policy",
    "validate_numerical_sequence",
)


@dataclass(frozen=True, slots=True)
class NumericalValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class NumericalValidationReport:
    is_valid: bool
    issues: tuple[NumericalValidationIssue, ...] = ()


def validate_numerical_policy(policy: Any) -> NumericalValidationReport:
    """Inspect a :class:`NumericalPolicy` for contractual vs analytical consistency."""
    if not isinstance(policy, NumericalPolicy):
        return NumericalValidationReport(
            is_valid=False,
            issues=(
                NumericalValidationIssue("NOT_A_POLICY", f"Expected NumericalPolicy, got {type(policy).__name__}"),
            ),
        )
    issues: list[NumericalValidationIssue] = []
    if policy.comparison_context is ComparisonContext.CONTRACTUAL_EXACT and policy.backend is NumericalBackendKind.FLOAT64:
        issues.append(
            NumericalValidationIssue(
                "FLOAT64_IN_CONTRACTUAL_MODE",
                "Float64 backend used with CONTRACTUAL_EXACT; Decimal backend is recommended for contractual amounts",
                severity="WARNING",
            )
        )
    if policy.comparison_context is ComparisonContext.CONTRACTUAL_EXACT and policy.non_finite is not NonFinitePolicy.REJECT:
        issues.append(
            NumericalValidationIssue(
                "NON_FINITE_PERMITTED_IN_CONTRACTUAL_MODE",
                "CONTRACTUAL_EXACT requires NonFinitePolicy.REJECT",
            )
        )
    return NumericalValidationReport(
        is_valid=not any(i.severity == "ERROR" for i in issues),
        issues=tuple(issues),
    )


def validate_numerical_sequence(
    values: Sequence[Any],
    *,
    allow_infinity: bool = False,
) -> NumericalValidationReport:
    """Check every element in ``values`` for NaN, Infinity, or non-numeric types."""
    issues: list[NumericalValidationIssue] = []
    for idx, v in enumerate(values):
        if isinstance(v, bool) or not isinstance(v, (int, float)) and type(v).__name__ != "Decimal":
            issues.append(NumericalValidationIssue("NON_NUMERIC", f"Element [{idx}] has non-numeric type {type(v).__name__}"))
        elif is_nan_value(v):
            issues.append(NumericalValidationIssue("NAN_VALUE", f"Element [{idx}] is NaN"))
        elif is_infinite_value(v) and not allow_infinity:
            issues.append(NumericalValidationIssue("INFINITE_VALUE", f"Element [{idx}] is infinite ({v})"))
    return NumericalValidationReport(
        is_valid=not any(i.severity == "ERROR" for i in issues),
        issues=tuple(issues),
    )
