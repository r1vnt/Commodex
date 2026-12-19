"""Structural validation for structured payoffs (Section 28)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseStructuredPayoff

__all__ = (
    "StructuredValidationIssue",
    "StructuredValidationReport",
    "validate_structured_payoff",
)


@dataclass(frozen=True, slots=True)
class StructuredValidationIssue:
    code: str
    message: str
    severity: str = "error"


@dataclass(frozen=True, slots=True)
class StructuredValidationReport:
    payoff_id: str
    issues: tuple[StructuredValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)


def validate_structured_payoff(
    payoff: BaseStructuredPayoff,
    *,
    raise_on_error: bool = False,
) -> StructuredValidationReport:
    if not isinstance(payoff, BaseStructuredPayoff):
        raise TypeError("validate_structured_payoff expects a BaseStructuredPayoff instance")
    issues: list[StructuredValidationIssue] = []
    try:
        payoff.validate()
    except Exception as exc:  # noqa: BLE001
        issues.append(StructuredValidationIssue("VALIDATION_ERROR", str(exc)))
    report = StructuredValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        raise ValueError("; ".join(i.message for i in report.issues if i.severity == "error"))
    return report
