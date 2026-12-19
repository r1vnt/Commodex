"""Validation for volatility swaps, options, and implied-volatility-linked payoffs (Section 17)."""

from __future__ import annotations

from dataclasses import dataclass

from .implied_volatility_linked import ImpliedVolatilityLinkedPayoff
from .volatility_swap import VolatilitySwapPayoff

__all__ = (
    "VolatilityValidationIssue",
    "VolatilityValidationReport",
    "validate_volatility_payoff",
)


@dataclass(frozen=True, slots=True)
class VolatilityValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class VolatilityValidationReport:
    payoff_id: str
    issues: tuple[VolatilityValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_volatility_payoff(
    payoff: VolatilitySwapPayoff | ImpliedVolatilityLinkedPayoff,
    *,
    raise_on_error: bool = False,
) -> VolatilityValidationReport:
    if not isinstance(payoff, (VolatilitySwapPayoff, ImpliedVolatilityLinkedPayoff)):
        raise TypeError("payoff must be a VolatilitySwapPayoff or ImpliedVolatilityLinkedPayoff")
    issues: list[VolatilityValidationIssue] = []
    if not payoff.quote_basis.is_volatility:
        issues.append(
            VolatilityValidationIssue(
                "INVALID_VOLATILITY_QUOTE_BASIS",
                f"Expected VOLATILITY_UNIT or VOLATILITY_POINT (got {payoff.quote_basis.value!r})",
            )
        )
    report = VolatilityValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Volatility payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
