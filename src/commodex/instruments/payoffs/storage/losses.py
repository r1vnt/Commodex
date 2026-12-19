"""Standing storage losses (LNG boil-off, battery self-discharge, oil evaporation, agri shrinkage) (Section 21.1 & 21.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal

__all__ = (
    "StandingLossSpec",
    "compute_standing_loss",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class StandingLossSpec:
    """Per-period standing loss ``L_t = min(I_t, fixed_loss + proportional_loss_rate * I_t)``."""

    proportional_loss_rate: Decimal = Decimal("0")  # Fraction of standing inventory lost per period
    fixed_loss_per_period: Decimal = Decimal("0")
    loss_description: str = "standing_loss"

    def __post_init__(self) -> None:
        pr = _exact_decimal(self.proportional_loss_rate, "proportional_loss_rate")
        fl = _exact_decimal(self.fixed_loss_per_period, "fixed_loss_per_period")
        if pr < Decimal("0") or pr > Decimal("1"):
            raise ValueError(f"proportional_loss_rate must lie in [0, 1] (got {pr})")
        if fl < Decimal("0"):
            raise ValueError(f"fixed_loss_per_period must be >= 0 (got {fl})")
        object.__setattr__(self, "proportional_loss_rate", pr)
        object.__setattr__(self, "fixed_loss_per_period", fl)


def compute_standing_loss(
    inventory_level: Decimal,
    spec: StandingLossSpec | None,
) -> Decimal:
    """Compute standing loss ``L_t`` bounded by available ``inventory_level``."""
    if spec is None:
        return Decimal("0")
    inv = _exact_decimal(inventory_level, "inventory_level")
    if inv <= Decimal("0"):
        return Decimal("0")
    raw = spec.fixed_loss_per_period + inv * spec.proportional_loss_rate
    return min(inv, raw)
