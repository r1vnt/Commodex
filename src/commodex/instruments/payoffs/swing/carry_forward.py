"""Carry-forward entitlement rules for swing contracts (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal

__all__ = (
    "SwingCarryForwardRule",
    "SwingCarryForwardApplication",
    "apply_swing_carry_forward",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SwingCarryForwardRule:
    """Contractual carry-forward rule banking excess takes above ``Q_min`` to offset future deficiency."""

    enabled: bool = True
    max_carry_forward_balance: Decimal | None = None
    carry_forward_fraction: Decimal = Decimal("1")  # Fraction of excess above Q_min banked

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise TypeError("enabled must be a bool")
        if self.max_carry_forward_balance is not None:
            mx = _exact_decimal(self.max_carry_forward_balance, "max_carry_forward_balance")
            if mx < Decimal("0"):
                raise ValueError("max_carry_forward_balance must be >= 0")
            object.__setattr__(self, "max_carry_forward_balance", mx)
        fr = _exact_decimal(self.carry_forward_fraction, "carry_forward_fraction")
        if fr < Decimal("0") or fr > Decimal("1"):
            raise ValueError("carry_forward_fraction must lie in [0, 1]")
        object.__setattr__(self, "carry_forward_fraction", fr)


@dataclass(frozen=True, slots=True, kw_only=True)
class SwingCarryForwardApplication:
    """Result of applying or banking carry-forward volume credits."""

    carry_forward_used: Decimal
    carry_forward_banked: Decimal
    new_carry_forward_balance: Decimal
    net_deficiency_quantity: Decimal


def apply_swing_carry_forward(
    cumulative_quantity: Decimal,
    min_cumulative: Decimal,
    prior_carry_forward_balance: Decimal,
    rule: SwingCarryForwardRule,
) -> SwingCarryForwardApplication:
    """Offset deficiency below ``min_cumulative`` with carry-forward credit or bank new excess above ``min_cumulative``."""
    cum = _exact_decimal(cumulative_quantity, "cumulative_quantity")
    q_min = _exact_decimal(min_cumulative, "min_cumulative")
    bal = _exact_decimal(prior_carry_forward_balance, "prior_carry_forward_balance")

    if not rule.enabled:
        return SwingCarryForwardApplication(
            carry_forward_used=Decimal("0"),
            carry_forward_banked=Decimal("0"),
            new_carry_forward_balance=bal,
            net_deficiency_quantity=max(q_min - cum, Decimal("0")),
        )

    if cum >= q_min:
        banked = (cum - q_min) * rule.carry_forward_fraction
        new_bal = bal + banked
        if rule.max_carry_forward_balance is not None:
            new_bal = min(new_bal, rule.max_carry_forward_balance)
        return SwingCarryForwardApplication(
            carry_forward_used=Decimal("0"),
            carry_forward_banked=new_bal - bal,
            new_carry_forward_balance=new_bal,
            net_deficiency_quantity=Decimal("0"),
        )

    raw_def = q_min - cum
    used = min(raw_def, bal)
    return SwingCarryForwardApplication(
        carry_forward_used=used,
        carry_forward_banked=Decimal("0"),
        new_carry_forward_balance=bal - used,
        net_deficiency_quantity=raw_def - used,
    )
