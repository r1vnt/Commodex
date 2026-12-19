"""Conditional and volume-breach penalties for swing payoffs (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..conditional.conditions import AnyCondition
from ..primitives.types import _exact_decimal

__all__ = (
    "SwingPenaltyRule",
    "SwingPenaltyOutcome",
    "evaluate_swing_penalties",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SwingPenaltyRule:
    """Conditional or unconditional penalties for under-take, over-take, or ramp-rate breaches."""

    under_take_rate: Decimal = Decimal("0")
    over_take_rate: Decimal = Decimal("0")
    ramp_breach_rate: Decimal = Decimal("0")
    penalty_cap: Decimal | None = None
    condition: AnyCondition | None = None  # Optional conditional penalty gate (e.g. system stress event)

    def __post_init__(self) -> None:
        for attr in ("under_take_rate", "over_take_rate", "ramp_breach_rate"):
            val = _exact_decimal(getattr(self, attr), attr)
            if val < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0 (got {val})")
            object.__setattr__(self, attr, val)
        if self.penalty_cap is not None:
            pc = _exact_decimal(self.penalty_cap, "penalty_cap")
            if pc < Decimal("0"):
                raise ValueError("penalty_cap must be >= 0")
            object.__setattr__(self, "penalty_cap", pc)


@dataclass(frozen=True, slots=True, kw_only=True)
class SwingPenaltyOutcome:
    """Evaluated swing penalties with explicit unconfirmed-condition tracking."""

    is_complete: bool
    total_penalty: Decimal = Decimal("0")  # Non-negative penalty magnitude deducted from holder payoff
    under_take_penalty: Decimal = Decimal("0")
    over_take_penalty: Decimal = Decimal("0")
    ramp_penalty: Decimal = Decimal("0")
    unresolved: tuple[str, ...] = ()


def evaluate_swing_penalties(
    *,
    under_take_qty: Decimal = Decimal("0"),
    over_take_qty: Decimal = Decimal("0"),
    ramp_breach_qty: Decimal = Decimal("0"),
    rule: SwingPenaltyRule | None,
    context: Any,
) -> SwingPenaltyOutcome:
    """Evaluate swing breach penalties, respecting any optional 3-valued ``rule.condition``."""
    if rule is None:
        return SwingPenaltyOutcome(is_complete=True)

    ut = _exact_decimal(under_take_qty, "under_take_qty")
    ot = _exact_decimal(over_take_qty, "over_take_qty")
    rb = _exact_decimal(ramp_breach_qty, "ramp_breach_qty")
    if ut == Decimal("0") and ot == Decimal("0") and rb == Decimal("0"):
        return SwingPenaltyOutcome(is_complete=True)

    if rule.condition is not None:
        ce = rule.condition.evaluate_condition(context)
        if ce.is_unconfirmed:
            return SwingPenaltyOutcome(is_complete=False, unresolved=ce.unresolved_keys)
        if not ce.is_triggered:
            return SwingPenaltyOutcome(is_complete=True)

    p_ut = ut * rule.under_take_rate
    p_ot = ot * rule.over_take_rate
    p_rb = rb * rule.ramp_breach_rate
    total = p_ut + p_ot + p_rb
    if rule.penalty_cap is not None and total > rule.penalty_cap:
        total = rule.penalty_cap

    return SwingPenaltyOutcome(
        is_complete=True,
        total_penalty=total,
        under_take_penalty=p_ut,
        over_take_penalty=p_ot,
        ramp_penalty=p_rb,
    )
