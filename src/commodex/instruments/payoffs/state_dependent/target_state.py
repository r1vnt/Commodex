"""Target redemption (TARN) remaining payout target state and step transition (Section 31.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..linear.base import _normalize_ccy
from ..primitives.types import _exact_decimal

__all__ = (
    "TargetRedemptionState",
    "apply_target_step",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TargetRedemptionState:
    """Immutable running state of a target-redemption payout cap."""

    target_cap: Decimal
    cumulative_paid: Decimal = Decimal("0")
    currency: str
    is_knocked_out: bool = False
    truncate_final_coupon: bool = True

    def __post_init__(self) -> None:
        cap = _exact_decimal(self.target_cap, "target_cap")
        paid = _exact_decimal(self.cumulative_paid, "cumulative_paid")
        if cap <= Decimal("0"):
            raise ValueError("target_cap must be > 0")
        if paid < Decimal("0"):
            raise ValueError("cumulative_paid must be >= 0")
        object.__setattr__(self, "target_cap", cap)
        object.__setattr__(self, "cumulative_paid", paid)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))

    @property
    def remaining_target(self) -> Decimal:
        return max(Decimal("0"), self.target_cap - self.cumulative_paid)


def apply_target_step(
    state: TargetRedemptionState,
    raw_coupon: Decimal,
) -> tuple[TargetRedemptionState, Decimal]:
    """Apply a period coupon against ``state`` returning ``(next_state, payable_coupon)``."""
    cpn = _exact_decimal(raw_coupon, "raw_coupon")
    if state.is_knocked_out or cpn <= Decimal("0"):
        return state, Decimal("0")
    rem = state.remaining_target
    payable = min(cpn, rem) if state.truncate_final_coupon else cpn
    new_paid = state.cumulative_paid + payable
    knocked_out = new_paid >= state.target_cap
    next_state = TargetRedemptionState(
        target_cap=state.target_cap,
        cumulative_paid=new_paid,
        currency=state.currency,
        is_knocked_out=knocked_out,
        truncate_final_coupon=state.truncate_final_coupon,
    )
    return next_state, payable
