"""Asymmetric swing payoff with distinct downward and upward flex bounds around baseline ``q_0`` (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .base import BaseSwingPayoff, SwingDirection
from .daily_constraints import DailySwingConstraint

__all__ = ("AsymmetricSwingPayoff",)


@dataclass(frozen=True, kw_only=True)
class AsymmetricSwingPayoff(BaseSwingPayoff):
    """Asymmetric swing where downward tolerance and upward tolerance around ``q_0`` are independently specified."""

    swing_direction: SwingDirection = SwingDirection.ASYMMETRIC

    def __post_init__(self) -> None:
        if self.swing_direction is not SwingDirection.ASYMMETRIC:
            raise ValueError("AsymmetricSwingPayoff requires swing_direction=ASYMMETRIC")
        super().__post_init__()
        if self.daily_constraint.baseline_quantity is None:
            raise ValueError("AsymmetricSwingPayoff requires daily_constraint.baseline_quantity")

    @classmethod
    def from_tolerances(
        cls,
        *,
        baseline_quantity: Decimal,
        downward_tolerance: Decimal,
        upward_tolerance: Decimal,
        max_ramp_up: Decimal | None = None,
        max_ramp_down: Decimal | None = None,
        **kwargs,
    ) -> AsymmetricSwingPayoff:
        q0 = _exact_decimal(baseline_quantity, "baseline_quantity")
        td = _exact_decimal(downward_tolerance, "downward_tolerance")
        tu = _exact_decimal(upward_tolerance, "upward_tolerance")
        if td < Decimal("0") or td > Decimal("1") or tu < Decimal("0"):
            raise ValueError("Invalid asymmetric tolerances")
        dc = DailySwingConstraint(
            min_quantity=q0 * (Decimal("1") - td),
            max_quantity=q0 * (Decimal("1") + tu),
            baseline_quantity=q0,
            max_ramp_up=max_ramp_up,
            max_ramp_down=max_ramp_down,
        )
        return cls(daily_constraint=dc, **kwargs)
