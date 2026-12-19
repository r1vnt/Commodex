"""Structural, unit, currency, and denominator-policy validation for ratio payoffs (Section 15)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .base import BaseRatioPayoff

__all__ = (
    "RatioValidationIssue",
    "RatioValidationReport",
    "validate_ratio_payoff",
)


@dataclass(frozen=True, slots=True)
class RatioValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class RatioValidationReport:
    payoff_id: str
    issues: tuple[RatioValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_ratio_payoff(
    payoff: BaseRatioPayoff,
    *,
    raise_on_error: bool = False,
) -> RatioValidationReport:
    """Validate unit declarations, currency compatibility, multiplier, and leg distinctness."""
    if not isinstance(payoff, BaseRatioPayoff):
        raise TypeError("payoff must be a BaseRatioPayoff instance")

    issues: list[RatioValidationIssue] = []

    if payoff.numerator.observable_key == payoff.denominator.observable_key:
        issues.append(
            RatioValidationIssue(
                "IDENTICAL_OBSERVABLES",
                f"Numerator and denominator reference the same observable {payoff.numerator.observable_key!r}",
                severity="WARNING",
            )
        )

    n_ccy = payoff.numerator.effective_currency
    d_ccy = payoff.denominator.effective_currency
    if not payoff.allow_cross_currency_ratio and n_ccy is not None and d_ccy is not None and n_ccy != d_ccy:
        issues.append(
            RatioValidationIssue(
                "INCOMPATIBLE_LEG_CURRENCIES",
                f"Numerator currency {n_ccy!r} differs from denominator currency {d_ccy!r}",
            )
        )

    if payoff.monetary_multiplier is not None and payoff.monetary_multiplier == Decimal("0"):
        issues.append(
            RatioValidationIssue(
                "ZERO_MONETARY_MULTIPLIER",
                "monetary_multiplier is zero; payoff will always evaluate to zero",
                severity="WARNING",
            )
        )

    report = RatioValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Ratio payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
