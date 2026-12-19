"""Validation for quantity payoffs and optionality (Section 19)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseQuantityPayoff
from .tiered import TieredQuantityPayoff

__all__ = (
    "QuantityValidationIssue",
    "QuantityValidationReport",
    "validate_quantity_payoff",
)


@dataclass(frozen=True, slots=True)
class QuantityValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class QuantityValidationReport:
    payoff_id: str
    issues: tuple[QuantityValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_quantity_payoff(
    payoff: BaseQuantityPayoff,
    *,
    raise_on_error: bool = False,
) -> QuantityValidationReport:
    if not isinstance(payoff, BaseQuantityPayoff):
        raise TypeError("payoff must be a BaseQuantityPayoff")
    issues: list[QuantityValidationIssue] = []

    if isinstance(payoff, TieredQuantityPayoff):
        prev_upper = None
        for tier in payoff.tiers:
            if prev_upper is not None and tier.lower_bound < prev_upper:
                issues.append(
                    QuantityValidationIssue(
                        "OVERLAPPING_TIER_BANDS",
                        f"Tier {tier.tier_id!r} lower_bound ({tier.lower_bound}) overlaps prior upper_bound ({prev_upper})",
                    )
                )
            prev_upper = tier.upper_bound

    report = QuantityValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Quantity payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
