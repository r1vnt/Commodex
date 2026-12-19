"""Upward swing payoff conferring right to increase volume above baseline ``q_0`` (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .base import BaseSwingPayoff, SwingDirection

__all__ = ("UpwardSwingPayoff",)


@dataclass(frozen=True, kw_only=True)
class UpwardSwingPayoff(BaseSwingPayoff):
    """Upward-flexibility swing contract (``q_t in [q_0, q_max]``) with positive call-like payoff ``(S_t - K_t)``."""

    swing_direction: SwingDirection = SwingDirection.UPWARD
    payoff_sign: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        if self.swing_direction is not SwingDirection.UPWARD:
            raise ValueError("UpwardSwingPayoff requires swing_direction=UPWARD")
        super().__post_init__()
        if self.daily_constraint.baseline_quantity is not None:
            if self.daily_constraint.min_quantity < self.daily_constraint.baseline_quantity:
                raise ValueError(
                    "UpwardSwingPayoff daily min_quantity cannot be below baseline_quantity"
                )
