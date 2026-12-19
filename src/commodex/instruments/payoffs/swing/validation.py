"""Structural feasibility validation for swing payoff definitions (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .base import BaseSwingPayoff

__all__ = (
    "SwingValidationIssue",
    "SwingValidationReport",
    "validate_swing_payoff",
)


@dataclass(frozen=True, slots=True)
class SwingValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class SwingValidationReport:
    payoff_id: str
    issues: tuple[SwingValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_swing_payoff(
    payoff: BaseSwingPayoff,
    *,
    raise_on_error: bool = False,
) -> SwingValidationReport:
    """Validate that global cumulative bounds and exercise limits are attainable under per-period constraints."""
    if not isinstance(payoff, BaseSwingPayoff):
        raise TypeError("payoff must be a BaseSwingPayoff")

    issues: list[SwingValidationIssue] = []
    sum_min = Decimal("0")
    sum_max = Decimal("0")
    for p in payoff.periods:
        dc = p.daily_constraint or payoff.daily_constraint
        sum_min += dc.min_quantity
        sum_max += dc.max_quantity

    gc = payoff.global_constraint
    if sum_max < gc.min_cumulative and not gc.allow_deficiency_with_penalty:
        issues.append(
            SwingValidationIssue(
                "UNATTAINABLE_GLOBAL_MIN",
                f"Sum of period max quantities ({sum_max}) is below global min_cumulative ({gc.min_cumulative})",
            )
        )
    if gc.max_cumulative is not None and sum_min > gc.max_cumulative and not gc.allow_excess_with_penalty:
        issues.append(
            SwingValidationIssue(
                "UNATTAINABLE_GLOBAL_MAX",
                f"Sum of period min quantities ({sum_min}) exceeds global max_cumulative ({gc.max_cumulative})",
            )
        )
    if gc.min_exercises > len(payoff.periods):
        issues.append(
            SwingValidationIssue(
                "UNATTAINABLE_MIN_EXERCISES",
                f"min_exercises ({gc.min_exercises}) exceeds number of periods ({len(payoff.periods)})",
            )
        )

    report = SwingValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Swing payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
