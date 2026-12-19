"""Structural validation for environmental payoffs (Section 25)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseEnvironmentalPayoff

__all__ = (
    "EnvironmentalValidationIssue",
    "EnvironmentalValidationReport",
    "validate_environmental_payoff",
)


@dataclass(frozen=True, slots=True)
class EnvironmentalValidationIssue:
    code: str
    message: str
    severity: str = "error"


@dataclass(frozen=True, slots=True)
class EnvironmentalValidationReport:
    payoff_id: str
    issues: tuple[EnvironmentalValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)


def validate_environmental_payoff(
    payoff: BaseEnvironmentalPayoff,
    *,
    raise_on_error: bool = False,
) -> EnvironmentalValidationReport:
    if not isinstance(payoff, BaseEnvironmentalPayoff):
        raise TypeError("validate_environmental_payoff expects a BaseEnvironmentalPayoff instance")
    issues: list[EnvironmentalValidationIssue] = []
    try:
        payoff.validate()
    except Exception as exc:  # noqa: BLE001
        issues.append(EnvironmentalValidationIssue("VALIDATION_ERROR", str(exc)))
    report = EnvironmentalValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        raise ValueError("; ".join(i.message for i in report.issues if i.severity == "error"))
    return report
