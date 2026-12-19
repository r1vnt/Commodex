"""Strangle strategy composing a lower-strike put and higher-strike call (Section 29)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..enums import ExerciseTreatment
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide, VanillaSettlementMethod
from .base import BaseStrategyPayoff, make_call_leg, make_put_leg

__all__ = ("StranglePayoff",)


@dataclass(frozen=True, kw_only=True)
class StranglePayoff(BaseStrategyPayoff):
    """Strangle composing long put(K_put) + long call(K_call) with ``K_put < K_call``."""

    reference_price_key: str
    put_strike: Decimal
    call_strike: Decimal
    quantity: Decimal = Decimal("1")
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC

    def __post_init__(self) -> None:
        ref = _text(self.reference_price_key, "reference_price_key")
        kp = _exact_decimal(self.put_strike, "put_strike")
        kc = _exact_decimal(self.call_strike, "call_strike")
        if kp >= kc:
            raise ValueError(f"StranglePayoff requires put_strike ({kp}) < call_strike ({kc})")
        q = _exact_decimal(self.quantity, "quantity")
        if q <= Decimal("0"):
            raise ValueError("quantity must be > 0")
        object.__setattr__(self, "reference_price_key", ref)
        object.__setattr__(self, "put_strike", kp)
        object.__setattr__(self, "call_strike", kc)
        object.__setattr__(self, "quantity", q)
        if not self.legs:
            legs = (
                make_put_leg(
                    payoff_id=self.payoff_id,
                    leg_id="put_leg",
                    role="strangle_put",
                    currency=self.currency,
                    reference_price_key=ref,
                    strike_price=kp,
                    quantity=q,
                    position_side=OptionPositionSide.HOLDER,
                    settlement_method=self.settlement_method,
                    exercise_treatment=self.exercise_treatment,
                ),
                make_call_leg(
                    payoff_id=self.payoff_id,
                    leg_id="call_leg",
                    role="strangle_call",
                    currency=self.currency,
                    reference_price_key=ref,
                    strike_price=kc,
                    quantity=q,
                    position_side=OptionPositionSide.HOLDER,
                    settlement_method=self.settlement_method,
                    exercise_treatment=self.exercise_treatment,
                ),
            )
            object.__setattr__(self, "legs", legs)
        super().__post_init__()
