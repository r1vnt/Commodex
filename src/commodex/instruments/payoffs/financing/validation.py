"""Structural validation for financing payoffs (Section 26)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseFinancingPayoff

__all__ = (
    "FinancingValidationIssue",
    "FinancingValidationReport",
    "validate_financing_payoff",
)


@dataclass(frozen=True, slots=True)
class FinancingValidationIssue:
    code: str
    message: str
    severity: str = "error"


@dataclass(frozen=True, slots=True)
class FinancingValidationReport:
    payoff_id: str
    issues: tuple[FinancingValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)


def validate_financing_payoff(
    payoff: BaseFinancingPayoff,
    *,
    raise_on_error: bool = False,
) -> FinancingValidationReport:
    if not isinstance(payoff, BaseFinancingPayoff):
        raise TypeError("validate_financing_payoff expects a BaseFinancingPayoff instance")
    issues: list[FinancingValidationIssue] = []
    try:
        payoff.validate()
    except Exception as exc:  # noqa: BLE001
        issues.append(FinancingValidationIssue("VALIDATION_ERROR", str(exc)))
    report = FinancingValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        raise ValueError("; ".join(i.message for i in report.issues if i.severity == "error"))
    return report
