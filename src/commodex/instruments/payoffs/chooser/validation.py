"""Validation for chooser payoffs (Section 16)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import ChooserPayoff

__all__ = (
    "ChooserValidationIssue",
    "ChooserValidationReport",
    "validate_chooser_payoff",
)


@dataclass(frozen=True, slots=True)
class ChooserValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class ChooserValidationReport:
    payoff_id: str
    issues: tuple[ChooserValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_chooser_payoff(
    payoff: ChooserPayoff,
    *,
    raise_on_error: bool = False,
) -> ChooserValidationReport:
    if not isinstance(payoff, ChooserPayoff):
        raise TypeError("payoff must be a ChooserPayoff")
    issues: list[ChooserValidationIssue] = []
    if len(payoff.branches) < 2:
        issues.append(ChooserValidationIssue("TOO_FEW_BRANCHES", "Chooser requires at least two branches"))
    report = ChooserValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Chooser payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
