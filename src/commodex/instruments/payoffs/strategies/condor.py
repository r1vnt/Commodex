"""Condor spread strategy composing 4 strikes (long K1, short K2, short K3, long K4) (Section 29)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..enums import ExerciseTreatment, PayoffRight
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide, VanillaSettlementMethod
from .base import BaseStrategyPayoff, make_call_leg, make_put_leg

__all__ = ("CondorPayoff",)


@dataclass(frozen=True, kw_only=True)
class CondorPayoff(BaseStrategyPayoff):
    """Long condor composing long K1 + short K2 + short K3 + long K4 (calls or puts) with ``K1 < K2 < K3 < K4``."""

    reference_price_key: str
    strike_1: Decimal
    strike_2: Decimal
    strike_3: Decimal
    strike_4: Decimal
    right: PayoffRight = PayoffRight.CALL
    quantity: Decimal = Decimal("1")
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC

    def __post_init__(self) -> None:
        ref = _text(self.reference_price_key, "reference_price_key")
        k1 = _exact_decimal(self.strike_1, "strike_1")
        k2 = _exact_decimal(self.strike_2, "strike_2")
        k3 = _exact_decimal(self.strike_3, "strike_3")
        k4 = _exact_decimal(self.strike_4, "strike_4")
        if not (k1 < k2 < k3 < k4):
            raise ValueError(f"CondorPayoff requires strike_1 < strike_2 < strike_3 < strike_4 (got {k1}, {k2}, {k3}, {k4})")
        r = self.right if isinstance(self.right, PayoffRight) else PayoffRight(str(self.right))
        q = _exact_decimal(self.quantity, "quantity")
        if q <= Decimal("0"):
            raise ValueError("quantity must be > 0")
        object.__setattr__(self, "reference_price_key", ref)
        object.__setattr__(self, "strike_1", k1)
        object.__setattr__(self, "strike_2", k2)
        object.__setattr__(self, "strike_3", k3)
        object.__setattr__(self, "strike_4", k4)
        object.__setattr__(self, "right", r)
        object.__setattr__(self, "quantity", q)
        if not self.legs:
            maker = make_call_leg if r is PayoffRight.CALL else make_put_leg
            legs = (
                maker(
                    payoff_id=self.payoff_id, leg_id="wing_1", role="long_lower_wing", currency=self.currency,
                    reference_price_key=ref, strike_price=k1, quantity=q, position_side=OptionPositionSide.HOLDER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
                maker(
                    payoff_id=self.payoff_id, leg_id="body_2", role="short_lower_body", currency=self.currency,
                    reference_price_key=ref, strike_price=k2, quantity=q, position_side=OptionPositionSide.WRITER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
                maker(
                    payoff_id=self.payoff_id, leg_id="body_3", role="short_upper_body", currency=self.currency,
                    reference_price_key=ref, strike_price=k3, quantity=q, position_side=OptionPositionSide.WRITER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
                maker(
                    payoff_id=self.payoff_id, leg_id="wing_4", role="long_upper_wing", currency=self.currency,
                    reference_price_key=ref, strike_price=k4, quantity=q, position_side=OptionPositionSide.HOLDER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
            )
            object.__setattr__(self, "legs", legs)
        super().__post_init__()
