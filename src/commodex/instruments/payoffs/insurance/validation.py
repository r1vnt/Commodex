"""Structural validation for insurance and parametric payoffs (Section 27)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseInsurancePayoff

__all__ = (
    "InsuranceValidationIssue",
    "InsuranceValidationReport",
    "validate_insurance_payoff",
)


@dataclass(frozen=True, slots=True)
class InsuranceValidationIssue:
    code: str
    message: str
    severity: str = "error"


@dataclass(frozen=True, slots=True)
class InsuranceValidationReport:
    payoff_id: str
    issues: tuple[InsuranceValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)


def validate_insurance_payoff(
    payoff: BaseInsurancePayoff,
    *,
    raise_on_error: bool = False,
) -> InsuranceValidationReport:
    if not isinstance(payoff, BaseInsurancePayoff):
        raise TypeError("validate_insurance_payoff expects a BaseInsurancePayoff instance")
    issues: list[InsuranceValidationIssue] = []
    try:
        payoff.validate()
    except Exception as exc:  # noqa: BLE001
        issues.append(InsuranceValidationIssue("VALIDATION_ERROR", str(exc)))
    report = InsuranceValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        raise ValueError("; ".join(i.message for i in report.issues if i.severity == "error"))
    return report
