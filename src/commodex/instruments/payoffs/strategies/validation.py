"""Validation utilities for strategy payoffs (Section 29)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .base import BaseStrategyPayoff

__all__ = (
    "StrategyValidationIssue",
    "StrategyValidationReport",
    "validate_strategy_payoff",
)


@dataclass(frozen=True, slots=True)
class StrategyValidationIssue:
    """Single validation diagnostic raised during strategy payoff inspection."""

    code: str
    message: str
    severity: str = "error"


@dataclass(frozen=True, slots=True)
class StrategyValidationReport:
    """Structured result of :func:`validate_strategy_payoff`."""

    payoff_id: str
    leg_count: int
    issues: tuple[StrategyValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not any(issue.severity == "error" for issue in self.issues)


def validate_strategy_payoff(payoff: Any) -> StrategyValidationReport:
    """Validate structural integrity, leg preservation, and currency consistency of a strategy."""
    issues: list[StrategyValidationIssue] = []

    if not isinstance(payoff, BaseStrategyPayoff):
        return StrategyValidationReport(
            payoff_id=getattr(payoff, "payoff_id", "<unknown>"),
            leg_count=0,
            issues=(
                StrategyValidationIssue(
                    code="not_a_strategy_payoff",
                    message=f"Expected BaseStrategyPayoff, got {type(payoff).__name__}",
                ),
            ),
        )

    legs = payoff.get_legs()
    if not legs:
        issues.append(
            StrategyValidationIssue(
                code="empty_strategy",
                message="Strategy preserves zero constituent legs",
            )
        )

    seen_leg_ids: set[str] = set()
    seen_payoff_ids: set[str] = set()
    for leg in legs:
        if leg.leg_id in seen_leg_ids:
            issues.append(
                StrategyValidationIssue(
                    code="duplicate_leg_id",
                    message=f"Duplicate leg_id {leg.leg_id!r}",
                )
            )
        seen_leg_ids.add(leg.leg_id)

        if leg.weight == Decimal("0"):
            issues.append(
                StrategyValidationIssue(
                    code="zero_weight_leg",
                    message=f"Leg {leg.leg_id!r} has zero weight",
                    severity="warning",
                )
            )

        pid = getattr(leg.payoff, "payoff_id", None)
        if pid is not None:
            if pid in seen_payoff_ids:
                issues.append(
                    StrategyValidationIssue(
                        code="duplicate_leg_payoff_id",
                        message=f"Duplicate constituent payoff_id {pid!r}",
                    )
                )
            seen_payoff_ids.add(pid)

        leg_ccy = getattr(leg.payoff, "currency", None)
        if leg_ccy is not None and leg_ccy != payoff.currency:
            issues.append(
                StrategyValidationIssue(
                    code="currency_mismatch",
                    message=f"Leg {leg.leg_id!r} currency ({leg_ccy}) differs from strategy currency ({payoff.currency})",
                )
            )

        if hasattr(leg.payoff, "validate"):
            try:
                leg.payoff.validate()
            except Exception as exc:  # pragma: no cover - defensive
                issues.append(
                    StrategyValidationIssue(
                        code="leg_validation_error",
                        message=f"Leg {leg.leg_id!r} failed validation: {exc}",
                    )
                )

    return StrategyValidationReport(
        payoff_id=payoff.payoff_id,
        leg_count=len(legs),
        issues=tuple(issues),
    )
