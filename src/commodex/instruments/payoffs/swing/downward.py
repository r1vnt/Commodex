"""Downward swing (turn-down) payoff conferring right to reduce volume below baseline ``q_0`` (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .base import BaseSwingPayoff, SwingDirection

__all__ = ("DownwardSwingPayoff",)


@dataclass(frozen=True, kw_only=True)
class DownwardSwingPayoff(BaseSwingPayoff):
    """Downward-flexibility swing contract (``q_t in [q_min, q_0]``) with put-like turn-down value ``(K_t - S_t)``."""

    swing_direction: SwingDirection = SwingDirection.DOWNWARD
    payoff_sign: Decimal = Decimal("-1")
    baseline_reference: bool = True

    def __post_init__(self) -> None:
        if self.swing_direction is not SwingDirection.DOWNWARD:
            raise ValueError("DownwardSwingPayoff requires swing_direction=DOWNWARD")
        super().__post_init__()
        if self.daily_constraint.baseline_quantity is None:
            raise ValueError("DownwardSwingPayoff requires daily_constraint.baseline_quantity")
        if self.daily_constraint.max_quantity > self.daily_constraint.baseline_quantity:
            raise ValueError(
                "DownwardSwingPayoff daily max_quantity cannot exceed baseline_quantity"
            )
