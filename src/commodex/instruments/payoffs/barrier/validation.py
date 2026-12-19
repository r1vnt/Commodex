"""Validation suite for barrier commodity payoffs (Section 11)."""

from __future__ import annotations

from dataclasses import dataclass

from ..base import PayoffCapability
from .base import BaseBarrierPayoff
from .double_barrier import DoubleBarrierPayoff
from .soft_barrier import SoftBarrierPayoff
from .step_barrier import StepBarrierPayoff

__all__ = (
    "BarrierValidationIssue",
    "BarrierValidationReport",
    "validate_barrier_payoff",
)


@dataclass(frozen=True, slots=True)
class BarrierValidationIssue:
    """Single validation finding on a barrier payoff."""

    code: str
    message: str


@dataclass(frozen=True, slots=True)
class BarrierValidationReport:
    """Immutable validation summary for a :class:`BaseBarrierPayoff`."""

    is_valid: bool
    payoff_id: str
    issues: tuple[BarrierValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid


def validate_barrier_payoff(
    payoff: BaseBarrierPayoff,
    *,
    raise_on_error: bool = False,
) -> BarrierValidationReport:
    """Validate barrier invariants, underlying payoff validity, rebate currency, and step/band ordering."""
    if not isinstance(payoff, BaseBarrierPayoff):
        raise TypeError(f"Expected BaseBarrierPayoff (got {type(payoff).__name__})")

    issues: list[BarrierValidationIssue] = []

    try:
        payoff.validate()
        payoff.underlying_payoff.validate()
    except Exception as exc:
        issues.append(BarrierValidationIssue(code="BASE_VALIDATION_ERROR", message=str(exc)))

    caps = payoff.declared_capabilities()
    if PayoffCapability.PATH_DEPENDENT not in caps:
        issues.append(
            BarrierValidationIssue(
                code="MISSING_PATH_DEPENDENT_CAPABILITY",
                message="Barrier payoff must declare PayoffCapability.PATH_DEPENDENT",
            )
        )

    if payoff.rebate is not None and payoff.rebate.currency != payoff.currency:
        issues.append(
            BarrierValidationIssue(
                code="REBATE_CURRENCY_MISMATCH",
                message=f"Rebate currency ({payoff.rebate.currency}) differs from barrier currency ({payoff.currency})",
            )
        )

    if isinstance(payoff, DoubleBarrierPayoff) and payoff.upper_barrier <= payoff.lower_barrier:
        issues.append(BarrierValidationIssue(code="INVALID_DOUBLE_BARRIER", message="upper_barrier <= lower_barrier"))

    if isinstance(payoff, SoftBarrierPayoff) and payoff.barrier_high <= payoff.barrier_low:
        issues.append(BarrierValidationIssue(code="INVALID_SOFT_BAND", message="barrier_high <= barrier_low"))

    if isinstance(payoff, StepBarrierPayoff) and not payoff.steps:
        issues.append(BarrierValidationIssue(code="EMPTY_STEP_SCHEDULE", message="StepBarrierPayoff requires steps"))

    report = BarrierValidationReport(
        is_valid=(len(issues) == 0),
        payoff_id=payoff.payoff_id,
        issues=tuple(issues),
    )
    if raise_on_error and not report.is_valid:
        raise ValueError(f"Barrier payoff {payoff.payoff_id!r} validation failed: {report.issues[0].message}")
    return report
