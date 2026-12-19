"""Ratio spread / backspread strategy composing unequal long and short vanilla option quantities (Section 29)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..enums import ExerciseTreatment, PayoffRight
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide, VanillaSettlementMethod
from .base import BaseStrategyPayoff, make_call_leg, make_put_leg

__all__ = ("RatioSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class RatioSpreadPayoff(BaseStrategyPayoff):
    """Ratio option spread: long ``long_ratio * Q`` at ``long_strike`` + short ``short_ratio * Q`` at ``short_strike``."""

    right: PayoffRight
    reference_price_key: str
    long_strike: Decimal
    short_strike: Decimal
    long_ratio: Decimal = Decimal("1")
    short_ratio: Decimal = Decimal("2")
    quantity: Decimal = Decimal("1")
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC

    def __post_init__(self) -> None:
        r = self.right if isinstance(self.right, PayoffRight) else PayoffRight(str(self.right))
        ref = _text(self.reference_price_key, "reference_price_key")
        kl = _exact_decimal(self.long_strike, "long_strike")
        ks = _exact_decimal(self.short_strike, "short_strike")
        lr = _exact_decimal(self.long_ratio, "long_ratio")
        sr = _exact_decimal(self.short_ratio, "short_ratio")
        q = _exact_decimal(self.quantity, "quantity")
        if kl == ks:
            raise ValueError("RatioSpreadPayoff requires distinct long_strike and short_strike")
        if lr <= Decimal("0") or sr <= Decimal("0") or q <= Decimal("0"):
            raise ValueError("long_ratio, short_ratio, and quantity must be > 0")
        object.__setattr__(self, "right", r)
        object.__setattr__(self, "reference_price_key", ref)
        object.__setattr__(self, "long_strike", kl)
        object.__setattr__(self, "short_strike", ks)
        object.__setattr__(self, "long_ratio", lr)
        object.__setattr__(self, "short_ratio", sr)
        object.__setattr__(self, "quantity", q)
        if not self.legs:
            maker = make_call_leg if r is PayoffRight.CALL else make_put_leg
            legs = (
                maker(
                    payoff_id=self.payoff_id, leg_id="long_leg", role=f"long_{r.value}", currency=self.currency,
                    reference_price_key=ref, strike_price=kl, quantity=q * lr, position_side=OptionPositionSide.HOLDER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
                maker(
                    payoff_id=self.payoff_id, leg_id="short_leg", role=f"short_{r.value}", currency=self.currency,
                    reference_price_key=ref, strike_price=ks, quantity=q * sr, position_side=OptionPositionSide.WRITER,
                    settlement_method=self.settlement_method, exercise_treatment=self.exercise_treatment,
                ),
            )
            object.__setattr__(self, "legs", legs)
        super().__post_init__()
