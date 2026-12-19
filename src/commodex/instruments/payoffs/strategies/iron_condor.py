"""Iron condor strategy composing long put(K1), short put(K2), short call(K3), long call(K4) (Section 29)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..enums import ExerciseTreatment
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide, VanillaSettlementMethod
from .base import BaseStrategyPayoff, make_call_leg, make_put_leg

__all__ = ("IronCondorPayoff",)


@dataclass(frozen=True, kw_only=True)
class IronCondorPayoff(BaseStrategyPayoff):
    """Iron condor: long put(K1) + short put(K2) + short call(K3) + long call(K4) with ``K1 < K2 < K3 < K4``."""

    reference_price_key: str
    put_wing_strike: Decimal
    put_short_strike: Decimal
    call_short_strike: Decimal
    call_wing_strike: Decimal
    quantity: Decimal = Decimal("1")
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC

    def __post_init__(self) -> None:
        ref = _text(self.reference_price_key, "reference_price_key")
        k1 = _exact_decimal(self.put_wing_strike, "put_wing_strike")
        k2 = _exact_decimal(self.put_short_strike, "put_short_strike")
        k3 = _exact_decimal(self.call_short_strike, "call_short_strike")
        k4 = _exact_decimal(self.call_wing_strike, "call_wing_strike")
        if not (k1 < k2 < k3 < k4):
            raise ValueError(f"IronCondorPayoff requires K1 < K2 < K3 < K4 (got {k1}, {k2}, {k3}, {k4})")
        q = _exact_decimal(self.quantity, "quantity")
        if q <= Decimal("0"):
            raise ValueError("quantity must be > 0")
        object.__setattr__(self, "reference_price_key", ref)
        object.__setattr__(self, "put_wing_strike", k1)
        object.__setattr__(self, "put_short_strike", k2)
        object.__setattr__(self, "call_short_strike", k3)
        object.__setattr__(self, "call_wing_strike", k4)
        object.__setattr__(self, "quantity", q)
        if not self.legs:
            legs = (
                make_put_leg(
                    payoff_id=self.payoff_id, leg_id="long_put_wing", role="long_put_wing", currency=self.currency,
                    reference_price_key=ref, strike_price=k1, quantity=q, position_side=OptionPositionSide.HOLDER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
                make_put_leg(
                    payoff_id=self.payoff_id, leg_id="short_put_body", role="short_put_body", currency=self.currency,
                    reference_price_key=ref, strike_price=k2, quantity=q, position_side=OptionPositionSide.WRITER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
                make_call_leg(
                    payoff_id=self.payoff_id, leg_id="short_call_body", role="short_call_body", currency=self.currency,
                    reference_price_key=ref, strike_price=k3, quantity=q, position_side=OptionPositionSide.WRITER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
                make_call_leg(
                    payoff_id=self.payoff_id, leg_id="long_call_wing", role="long_call_wing", currency=self.currency,
                    reference_price_key=ref, strike_price=k4, quantity=q, position_side=OptionPositionSide.HOLDER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
            )
            object.__setattr__(self, "legs", legs)
        super().__post_init__()
