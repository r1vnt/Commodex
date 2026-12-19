"""Validation for forward-start / deferred-strike payoffs (Section 16.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import ForwardStartOptionPayoff

__all__ = (
    "ForwardStartValidationIssue",
    "ForwardStartValidationReport",
    "validate_forward_start_payoff",
)


@dataclass(frozen=True, slots=True)
class ForwardStartValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class ForwardStartValidationReport:
    payoff_id: str
    issues: tuple[ForwardStartValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_forward_start_payoff(
    payoff: ForwardStartOptionPayoff,
    *,
    raise_on_error: bool = False,
) -> ForwardStartValidationReport:
    if not isinstance(payoff, ForwardStartOptionPayoff):
        raise TypeError("payoff must be a ForwardStartOptionPayoff")
    issues: list[ForwardStartValidationIssue] = []
    if payoff.strike_fixing_key == payoff.settlement_price_key:
        issues.append(
            ForwardStartValidationIssue(
                "IDENTICAL_FIXING_AND_SETTLEMENT_KEYS",
                "strike_fixing_key and settlement_price_key are identical; strike determination should be distinct",
                severity="WARNING",
            )
        )
    report = ForwardStartValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Forward-start payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
