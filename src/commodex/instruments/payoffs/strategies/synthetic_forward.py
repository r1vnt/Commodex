"""Synthetic forward strategy composing long call(K) + short put(K) = Q * (S - K) (Section 29)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..enums import ExerciseTreatment
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide, VanillaSettlementMethod
from .base import BaseStrategyPayoff, make_call_leg, make_put_leg

__all__ = ("SyntheticForwardPayoff",)


@dataclass(frozen=True, kw_only=True)
class SyntheticForwardPayoff(BaseStrategyPayoff):
    """Synthetic long forward composing long call(K) + short put(K) (use ``SHORT`` for synthetic short forward)."""

    reference_price_key: str
    strike: Decimal
    quantity: Decimal = Decimal("1")
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC

    def __post_init__(self) -> None:
        ref = _text(self.reference_price_key, "reference_price_key")
        k = _exact_decimal(self.strike, "strike")
        q = _exact_decimal(self.quantity, "quantity")
        if q <= Decimal("0"):
            raise ValueError("quantity must be > 0")
        object.__setattr__(self, "reference_price_key", ref)
        object.__setattr__(self, "strike", k)
        object.__setattr__(self, "quantity", q)
        if not self.legs:
            legs = (
                make_call_leg(
                    payoff_id=self.payoff_id, leg_id="long_call", role="synthetic_long_call", currency=self.currency,
                    reference_price_key=ref, strike_price=k, quantity=q, position_side=OptionPositionSide.HOLDER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
                make_put_leg(
                    payoff_id=self.payoff_id, leg_id="short_put", role="synthetic_short_put", currency=self.currency,
                    reference_price_key=ref, strike_price=k, quantity=q, position_side=OptionPositionSide.WRITER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
            )
            object.__setattr__(self, "legs", legs)
        super().__post_init__()
