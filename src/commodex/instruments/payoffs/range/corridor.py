"""Corridor payoff — capped/floored range accrual or corridor coupon (Section 16.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..cliquet.base import clip_return
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .accrual import RangeAccrualPayoff

__all__ = ("CorridorPayoff",)


@dataclass(frozen=True, kw_only=True)
class CorridorPayoff(RangeAccrualPayoff):
    """Range accrual corridor with optional total accrual floor and cap."""

    corridor_floor: Decimal | None = None
    corridor_cap: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        cf = _exact_decimal(self.corridor_floor, "corridor_floor") if self.corridor_floor is not None else None
        cc = _exact_decimal(self.corridor_cap, "corridor_cap") if self.corridor_cap is not None else None
        if cf is not None and cc is not None and cf > cc:
            raise ValueError(f"corridor_floor ({cf}) cannot exceed corridor_cap ({cc})")
        object.__setattr__(self, "corridor_floor", cf)
        object.__setattr__(self, "corridor_cap", cc)

    def evaluate(self, context: Any) -> PayoffResult:
        base_res = super().evaluate(context)
        if base_res.status is not EvaluationStatus.COMPLETE or base_res.value is None:
            return base_res
        eval_mode = _extract_mode(context)
        # Apply floor/cap to unsigned holder magnitude, then re-apply position_side sign and rounding
        unsigned = base_res.value * self.position_side.sign
        clipped = clip_return(unsigned, floor=self.corridor_floor, cap=self.corridor_cap)
        signed = apply_rounding(clipped * self.position_side.sign, self.rounding, unit=self.currency)
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=base_res.quantity,
            currency=self.currency,
            unit=self.currency,
            component_results=base_res.component_results,
            diagnostics=(*base_res.diagnostics, "corridor_clipped=True"),
        )
