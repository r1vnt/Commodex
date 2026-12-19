"""Iron butterfly strategy composing short ATM straddle + long OTM strangle wings (Section 29)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..enums import ExerciseTreatment
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide, VanillaSettlementMethod
from .base import BaseStrategyPayoff, make_call_leg, make_put_leg

__all__ = ("IronButterflyPayoff",)


@dataclass(frozen=True, kw_only=True)
class IronButterflyPayoff(BaseStrategyPayoff):
    """Iron butterfly: long put(K_low) + short put(K_mid) + short call(K_mid) + long call(K_high)."""

    reference_price_key: str
    lower_strike: Decimal
    middle_strike: Decimal
    upper_strike: Decimal
    quantity: Decimal = Decimal("1")
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC

    def __post_init__(self) -> None:
        ref = _text(self.reference_price_key, "reference_price_key")
        kl = _exact_decimal(self.lower_strike, "lower_strike")
        km = _exact_decimal(self.middle_strike, "middle_strike")
        kh = _exact_decimal(self.upper_strike, "upper_strike")
        if not (kl < km < kh):
            raise ValueError(f"IronButterflyPayoff requires lower_strike ({kl}) < middle_strike ({km}) < upper_strike ({kh})")
        q = _exact_decimal(self.quantity, "quantity")
        if q <= Decimal("0"):
            raise ValueError("quantity must be > 0")
        object.__setattr__(self, "reference_price_key", ref)
        object.__setattr__(self, "lower_strike", kl)
        object.__setattr__(self, "middle_strike", km)
        object.__setattr__(self, "upper_strike", kh)
        object.__setattr__(self, "quantity", q)
        if not self.legs:
            legs = (
                make_put_leg(
                    payoff_id=self.payoff_id, leg_id="long_put_wing", role="long_put_wing", currency=self.currency,
                    reference_price_key=ref, strike_price=kl, quantity=q, position_side=OptionPositionSide.HOLDER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
                make_put_leg(
                    payoff_id=self.payoff_id, leg_id="short_put_body", role="short_put_body", currency=self.currency,
                    reference_price_key=ref, strike_price=km, quantity=q, position_side=OptionPositionSide.WRITER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
                make_call_leg(
                    payoff_id=self.payoff_id, leg_id="short_call_body", role="short_call_body", currency=self.currency,
                    reference_price_key=ref, strike_price=km, quantity=q, position_side=OptionPositionSide.WRITER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
                make_call_leg(
                    payoff_id=self.payoff_id, leg_id="long_call_wing", role="long_call_wing", currency=self.currency,
                    reference_price_key=ref, strike_price=kh, quantity=q, position_side=OptionPositionSide.HOLDER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
            )
            object.__setattr__(self, "legs", legs)
        super().__post_init__()
