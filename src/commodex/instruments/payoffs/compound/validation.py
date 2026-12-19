"""Validation for compound option payoffs (Section 16.2)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import CompoundOptionPayoff, CompoundSettlementMode

__all__ = (
    "CompoundValidationIssue",
    "CompoundValidationReport",
    "validate_compound_payoff",
)


@dataclass(frozen=True, slots=True)
class CompoundValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class CompoundValidationReport:
    payoff_id: str
    issues: tuple[CompoundValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_compound_payoff(
    payoff: CompoundOptionPayoff,
    *,
    raise_on_error: bool = False,
) -> CompoundValidationReport:
    if not isinstance(payoff, CompoundOptionPayoff):
        raise TypeError("payoff must be a CompoundOptionPayoff")
    issues: list[CompoundValidationIssue] = []
    if payoff.settlement_mode is CompoundSettlementMode.CASH_SETTLED and payoff.underlying_value_key is None:
        issues.append(
            CompoundValidationIssue(
                "MISSING_EXTERNAL_VALUATION_KEY",
                "CASH_SETTLED compound option must declare external underlying_value_key",
            )
        )
    report = CompoundValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Compound payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
