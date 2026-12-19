"""Validation for variance swap and variance-linked payoffs (Section 17)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseVariancePayoff

__all__ = (
    "VarianceValidationIssue",
    "VarianceValidationReport",
    "validate_variance_payoff",
)


@dataclass(frozen=True, slots=True)
class VarianceValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class VarianceValidationReport:
    payoff_id: str
    issues: tuple[VarianceValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_variance_payoff(
    payoff: BaseVariancePayoff,
    *,
    raise_on_error: bool = False,
) -> VarianceValidationReport:
    if not isinstance(payoff, BaseVariancePayoff):
        raise TypeError("payoff must be a BaseVariancePayoff")
    issues: list[VarianceValidationIssue] = []
    if not payoff.quote_basis.is_variance:
        issues.append(
            VarianceValidationIssue(
                "INVALID_VARIANCE_QUOTE_BASIS",
                f"Expected VARIANCE_UNIT or VARIANCE_POINT (got {payoff.quote_basis.value!r})",
            )
        )
    report = VarianceValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Variance payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
