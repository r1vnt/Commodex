"""Validation for range accrual, occupation, and corridor payoffs (Section 16.4)."""

from __future__ import annotations

from dataclasses import dataclass

from .accrual import RangeAccrualPayoff

__all__ = (
    "RangeValidationIssue",
    "RangeValidationReport",
    "validate_range_payoff",
)


@dataclass(frozen=True, slots=True)
class RangeValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class RangeValidationReport:
    payoff_id: str
    issues: tuple[RangeValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_range_payoff(
    payoff: RangeAccrualPayoff,
    *,
    raise_on_error: bool = False,
) -> RangeValidationReport:
    if not isinstance(payoff, RangeAccrualPayoff):
        raise TypeError("payoff must be a RangeAccrualPayoff")
    issues: list[RangeValidationIssue] = []
    if not payoff.windows:
        issues.append(RangeValidationIssue("EMPTY_WINDOWS", "Range payoff has no observation windows"))
    report = RangeValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Range payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
