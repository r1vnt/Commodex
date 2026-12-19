"""Validation for rainbow payoffs and economic comparability invariants (Section 14.2)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseRainbowPayoff, RainbowComparisonBasis

__all__ = (
    "RainbowValidationIssue",
    "RainbowValidationReport",
    "validate_rainbow_payoff",
)


@dataclass(frozen=True, slots=True)
class RainbowValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class RainbowValidationReport:
    payoff_id: str
    issues: tuple[RainbowValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_rainbow_payoff(
    payoff: BaseRainbowPayoff,
    *,
    raise_on_error: bool = False,
) -> RainbowValidationReport:
    """Validate rainbow payoff comparability rules and asset configuration."""
    if not isinstance(payoff, BaseRainbowPayoff):
        raise TypeError("payoff must be a BaseRainbowPayoff instance")

    issues: list[RainbowValidationIssue] = []
    if len(payoff.assets) < 2:
        issues.append(RainbowValidationIssue("TOO_FEW_ASSETS", "Rainbow payoff requires at least two assets"))

    if payoff.comparison_basis in (
        RainbowComparisonBasis.NORMALISED_PERFORMANCE,
        RainbowComparisonBasis.RETURN,
    ):
        for a in payoff.assets:
            if a.initial_price is None and a.initial_price_key is None:
                issues.append(
                    RainbowValidationIssue(
                        "MISSING_INITIAL_PRICE",
                        f"Asset {a.asset_id!r} missing initial_price or initial_price_key",
                    )
                )
    elif payoff.comparison_basis is RainbowComparisonBasis.COMMON_UNIT_PRICE:
        units = {a.effective_unit for a in payoff.assets}
        if None in units or len(units) != 1:
            issues.append(
                RainbowValidationIssue(
                    "INCOMPATIBLE_UNITS",
                    f"COMMON_UNIT_PRICE assets do not share one explicit unit: {units}",
                )
            )

    report = RainbowValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Rainbow payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
