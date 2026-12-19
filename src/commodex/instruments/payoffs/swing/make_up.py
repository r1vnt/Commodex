"""Make-up entitlement application for swing contracts (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal

__all__ = (
    "SwingMakeUpRule",
    "SwingMakeUpApplication",
    "apply_swing_make_up",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SwingMakeUpRule:
    """Contractual make-up rule allowing prior paid deficiency volume to be lifted above ``Q_min``."""

    enabled: bool = True
    make_up_price_differential: Decimal = Decimal("0")  # Incremental cost vs zero (or credit vs K)
    max_make_up_per_cycle: Decimal | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise TypeError("enabled must be a bool")
        object.__setattr__(
            self, "make_up_price_differential", _exact_decimal(self.make_up_price_differential, "make_up_price_differential")
        )
        if self.max_make_up_per_cycle is not None:
            mx = _exact_decimal(self.max_make_up_per_cycle, "max_make_up_per_cycle")
            if mx < Decimal("0"):
                raise ValueError("max_make_up_per_cycle must be >= 0")
            object.__setattr__(self, "max_make_up_per_cycle", mx)


@dataclass(frozen=True, slots=True, kw_only=True)
class SwingMakeUpApplication:
    """Result of applying make-up entitlement to cumulative lifted volume above ``Q_min``."""

    make_up_used: Decimal
    new_make_up_balance: Decimal
    make_up_credit_value: Decimal  # Additional payoff value from lifting prepaid make-up volume


def apply_swing_make_up(
    cumulative_quantity: Decimal,
    min_cumulative: Decimal,
    available_make_up_balance: Decimal,
    strike: Decimal,
    rule: SwingMakeUpRule,
) -> SwingMakeUpApplication:
    """Apply make-up balance on volumes lifted above ``min_cumulative``."""
    cum = _exact_decimal(cumulative_quantity, "cumulative_quantity")
    q_min = _exact_decimal(min_cumulative, "min_cumulative")
    bal = _exact_decimal(available_make_up_balance, "available_make_up_balance")
    k = _exact_decimal(strike, "strike")

    if not rule.enabled or bal <= Decimal("0"):
        return SwingMakeUpApplication(
            make_up_used=Decimal("0"),
            new_make_up_balance=bal,
            make_up_credit_value=Decimal("0"),
        )

    above_min = max(cum - q_min, Decimal("0"))
    used = min(above_min, bal)
    if rule.max_make_up_per_cycle is not None:
        used = min(used, rule.max_make_up_per_cycle)

    # Buyer avoids paying full strike K on prepaid make-up units, paying only make_up_price_differential
    credit = used * (k - rule.make_up_price_differential)
    return SwingMakeUpApplication(
        make_up_used=used,
        new_make_up_balance=bal - used,
        make_up_credit_value=credit,
    )
