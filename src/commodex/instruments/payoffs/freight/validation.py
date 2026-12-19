"""Structural validation for freight payoffs (Section 23)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseFreightPayoff

__all__ = (
    "FreightValidationIssue",
    "FreightValidationReport",
    "validate_freight_payoff",
)


@dataclass(frozen=True, slots=True)
class FreightValidationIssue:
    code: str
    message: str
    severity: str = "error"


@dataclass(frozen=True, slots=True)
class FreightValidationReport:
    payoff_id: str
    issues: tuple[FreightValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)


def validate_freight_payoff(payoff: BaseFreightPayoff, *, raise_on_error: bool = False) -> FreightValidationReport:
    if not isinstance(payoff, BaseFreightPayoff):
        raise TypeError("validate_freight_payoff expects a BaseFreightPayoff instance")
    issues: list[FreightValidationIssue] = []
    try:
        payoff.validate()
    except Exception as exc:  # noqa: BLE001
        issues.append(FreightValidationIssue("VALIDATION_ERROR", str(exc)))
    report = FreightValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        raise ValueError("; ".join(i.message for i in report.issues if i.severity == "error"))
    return report
