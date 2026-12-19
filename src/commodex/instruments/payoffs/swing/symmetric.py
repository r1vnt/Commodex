"""Symmetric swing payoff with equal upward and downward flex ``q_0 * (1 +/- tau)`` (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .base import BaseSwingPayoff, SwingDirection
from .daily_constraints import DailySwingConstraint

__all__ = ("SymmetricSwingPayoff",)


@dataclass(frozen=True, kw_only=True)
class SymmetricSwingPayoff(BaseSwingPayoff):
    """Symmetric swing around baseline ``q_0`` where ``q_max - q_0 == q_0 - q_min``."""

    swing_direction: SwingDirection = SwingDirection.SYMMETRIC

    def __post_init__(self) -> None:
        if self.swing_direction is not SwingDirection.SYMMETRIC:
            raise ValueError("SymmetricSwingPayoff requires swing_direction=SYMMETRIC")
        super().__post_init__()
        dc = self.daily_constraint
        if dc.baseline_quantity is None:
            raise ValueError("SymmetricSwingPayoff requires daily_constraint.baseline_quantity")
        up = dc.max_quantity - dc.baseline_quantity
        down = dc.baseline_quantity - dc.min_quantity
        if up != down:
            raise ValueError(
                f"SymmetricSwingPayoff requires equal upward ({up}) and downward ({down}) flex around baseline"
            )

    @classmethod
    def from_tolerance(
        cls,
        *,
        baseline_quantity: Decimal,
        tolerance: Decimal,
        max_ramp_up: Decimal | None = None,
        max_ramp_down: Decimal | None = None,
        **kwargs,
    ) -> SymmetricSwingPayoff:
        q0 = _exact_decimal(baseline_quantity, "baseline_quantity")
        tau = _exact_decimal(tolerance, "tolerance")
        if tau < Decimal("0") or tau > Decimal("1"):
            raise ValueError("tolerance must lie in [0, 1]")
        dc = DailySwingConstraint(
            min_quantity=q0 * (Decimal("1") - tau),
            max_quantity=q0 * (Decimal("1") + tau),
            baseline_quantity=q0,
            max_ramp_up=max_ramp_up,
            max_ramp_down=max_ramp_down,
        )
        return cls(daily_constraint=dc, **kwargs)
