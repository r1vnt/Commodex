"""Butterfly spread strategy composing 3 strikes (long K1, short 2x K2, long K3) (Section 29)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..enums import ExerciseTreatment, PayoffRight
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide, VanillaSettlementMethod
from .base import BaseStrategyPayoff, make_call_leg, make_put_leg

__all__ = ("ButterflyPayoff",)


@dataclass(frozen=True, kw_only=True)
class ButterflyPayoff(BaseStrategyPayoff):
    """Long butterfly composing long 1x K1 + short 2x K2 + long 1x K3 (calls or puts) with ``K1 < K2 < K3``."""

    reference_price_key: str
    lower_strike: Decimal
    middle_strike: Decimal
    upper_strike: Decimal
    right: PayoffRight = PayoffRight.CALL
    quantity: Decimal = Decimal("1")
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC

    def __post_init__(self) -> None:
        ref = _text(self.reference_price_key, "reference_price_key")
        k1 = _exact_decimal(self.lower_strike, "lower_strike")
        k2 = _exact_decimal(self.middle_strike, "middle_strike")
        k3 = _exact_decimal(self.upper_strike, "upper_strike")
        if not (k1 < k2 < k3):
            raise ValueError(f"ButterflyPayoff requires lower_strike ({k1}) < middle_strike ({k2}) < upper_strike ({k3})")
        r = self.right if isinstance(self.right, PayoffRight) else PayoffRight(str(self.right))
        q = _exact_decimal(self.quantity, "quantity")
        if q <= Decimal("0"):
            raise ValueError("quantity must be > 0")
        object.__setattr__(self, "reference_price_key", ref)
        object.__setattr__(self, "lower_strike", k1)
        object.__setattr__(self, "middle_strike", k2)
        object.__setattr__(self, "upper_strike", k3)
        object.__setattr__(self, "right", r)
        object.__setattr__(self, "quantity", q)
        if not self.legs:
            maker = make_call_leg if r is PayoffRight.CALL else make_put_leg
            legs = (
                maker(
                    payoff_id=self.payoff_id,
                    leg_id="lower_wing",
                    role=f"long_{r.value}_wing_low",
                    currency=self.currency,
                    reference_price_key=ref,
                    strike_price=k1,
                    quantity=q,
                    position_side=OptionPositionSide.HOLDER,
                    settlement_method=self.settlement_method,
                    exercise_treatment=self.exercise_treatment,
                ),
                maker(
                    payoff_id=self.payoff_id,
                    leg_id="body",
                    role=f"short_2x_{r.value}_body",
                    currency=self.currency,
                    reference_price_key=ref,
                    strike_price=k2,
                    quantity=q * Decimal("2"),
                    position_side=OptionPositionSide.WRITER,
                    settlement_method=self.settlement_method,
                    exercise_treatment=self.exercise_treatment,
                ),
                maker(
                    payoff_id=self.payoff_id,
                    leg_id="upper_wing",
                    role=f"long_{r.value}_wing_high",
                    currency=self.currency,
                    reference_price_key=ref,
                    strike_price=k3,
                    quantity=q,
                    position_side=OptionPositionSide.HOLDER,
                    settlement_method=self.settlement_method,
                    exercise_treatment=self.exercise_treatment,
                ),
            )
            object.__setattr__(self, "legs", legs)
        super().__post_init__()
