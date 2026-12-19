"""Validation suite for lookback commodity option payoffs (Section 12)."""

from __future__ import annotations

from dataclasses import dataclass

from ..base import PayoffCapability
from .base import BaseLookbackPayoff
from .multi_window import MultiWindowLookbackPayoff

__all__ = (
    "LookbackValidationIssue",
    "LookbackValidationReport",
    "validate_lookback_payoff",
)


@dataclass(frozen=True, slots=True)
class LookbackValidationIssue:
    """Single validation finding on a lookback payoff."""

    code: str
    message: str


@dataclass(frozen=True, slots=True)
class LookbackValidationReport:
    """Immutable validation summary for a :class:`BaseLookbackPayoff`."""

    is_valid: bool
    payoff_id: str
    issues: tuple[LookbackValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid


def validate_lookback_payoff(
    payoff: BaseLookbackPayoff,
    *,
    raise_on_error: bool = False,
) -> LookbackValidationReport:
    """Validate lookback capabilities, window bounds, multiplier, and child windows."""
    if not isinstance(payoff, BaseLookbackPayoff):
        raise TypeError(f"Expected BaseLookbackPayoff (got {type(payoff).__name__})")

    issues: list[LookbackValidationIssue] = []

    try:
        payoff.validate()
    except Exception as exc:
        issues.append(LookbackValidationIssue(code="BASE_VALIDATION_ERROR", message=str(exc)))

    if PayoffCapability.PATH_DEPENDENT not in payoff.declared_capabilities():
        issues.append(
            LookbackValidationIssue(
                code="MISSING_PATH_DEPENDENT_CAPABILITY",
                message="Lookback payoff must declare PayoffCapability.PATH_DEPENDENT",
            )
        )

    if payoff.expected_observation_count is not None and payoff.expected_observation_count < 1:
        issues.append(
            LookbackValidationIssue(
                code="INVALID_EXPECTED_OBSERVATION_COUNT",
                message="expected_observation_count must be >= 1",
            )
        )

    if isinstance(payoff, MultiWindowLookbackPayoff):
        for child in payoff.windows:
            cr = validate_lookback_payoff(child, raise_on_error=False)
            for ci in cr.issues:
                issues.append(LookbackValidationIssue(code=f"CHILD_{ci.code}", message=f"{child.payoff_id}: {ci.message}"))

    report = LookbackValidationReport(
        is_valid=(len(issues) == 0),
        payoff_id=payoff.payoff_id,
        issues=tuple(issues),
    )
    if raise_on_error and not report.is_valid:
        raise ValueError(f"Lookback payoff {payoff.payoff_id!r} validation failed: {report.issues[0].message}")
    return report
