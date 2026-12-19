"""Validation for cliquet payoffs (Section 16.3)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import CliquetReturnDefinition
from .cliquet import CliquetPayoff

__all__ = (
    "CliquetValidationIssue",
    "CliquetValidationReport",
    "validate_cliquet_payoff",
)


@dataclass(frozen=True, slots=True)
class CliquetValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class CliquetValidationReport:
    payoff_id: str
    issues: tuple[CliquetValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_cliquet_payoff(
    payoff: CliquetPayoff,
    *,
    raise_on_error: bool = False,
) -> CliquetValidationReport:
    if not isinstance(payoff, CliquetPayoff):
        raise TypeError("payoff must be a CliquetPayoff")
    issues: list[CliquetValidationIssue] = []
    if (
        payoff.return_definition is CliquetReturnDefinition.NORMALISED_DIFFERENCE
        and payoff.reference_denominator is None
    ):
        issues.append(
            CliquetValidationIssue(
                "MISSING_REFERENCE_DENOMINATOR",
                "NORMALISED_DIFFERENCE requires a positive reference_denominator",
            )
        )
    report = CliquetValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Cliquet payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
