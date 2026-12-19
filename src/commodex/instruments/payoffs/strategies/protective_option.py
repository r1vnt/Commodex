"""Protective option strategy (protective put for producer / protective call for consumer) (Section 29).

Producer protective put:
    V(S) = Q * S + Q * max(K - S, 0) = Q * max(S, K)
Consumer protective call:
    V(S) = -Q * S + Q * max(S - K, 0) = -Q * min(S, K)

Preserves separate underlying floating exposure and protective option legs.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..enums import ExerciseTreatment
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide, VanillaSettlementMethod
from .base import (
    BaseStrategyPayoff,
    StrategyLeg,
    make_call_leg,
    make_put_leg,
    make_underlying_floating_leg,
)
from .collar import CollarPerspective

__all__ = ("ProtectiveOptionPayoff",)


@dataclass(frozen=True, kw_only=True)
class ProtectiveOptionPayoff(BaseStrategyPayoff):
    """Underlying commodity exposure combined with a long protective put (producer) or call (consumer)."""

    reference_price_key: str
    strike_price: Decimal
    quantity: Decimal = Decimal("1")
    option_quantity: Decimal | None = None
    perspective: CollarPerspective = CollarPerspective.PRODUCER
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC

    def __post_init__(self) -> None:
        ref = _text(self.reference_price_key, "reference_price_key")
        k = _exact_decimal(self.strike_price, "strike_price")
        q = _exact_decimal(self.quantity, "quantity")
        if q <= Decimal("0"):
            raise ValueError("quantity must be > 0")
        oq = _exact_decimal(self.option_quantity, "option_quantity") if self.option_quantity is not None else q
        if oq <= Decimal("0"):
            raise ValueError("option_quantity must be > 0")
        persp = (
            self.perspective
            if isinstance(self.perspective, CollarPerspective)
            else CollarPerspective(str(self.perspective))
        )
        object.__setattr__(self, "reference_price_key", ref)
        object.__setattr__(self, "strike_price", k)
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "option_quantity", oq)
        object.__setattr__(self, "perspective", persp)

        if not self.legs:
            if persp is CollarPerspective.PRODUCER:
                built: tuple[StrategyLeg, ...] = (
                    make_underlying_floating_leg(
                        payoff_id=self.payoff_id,
                        leg_id="underlying_sale",
                        role="underlying_commodity_sale",
                        currency=self.currency,
                        reference_price_key=ref,
                        quantity=q,
                        sign=Decimal("1"),
                    ),
                    make_put_leg(
                        payoff_id=self.payoff_id,
                        leg_id="protective_put",
                        role="long_protective_put",
                        currency=self.currency,
                        reference_price_key=ref,
                        strike_price=k,
                        quantity=oq,
                        position_side=OptionPositionSide.HOLDER,
                        settlement_method=self.settlement_method,
                        exercise_treatment=self.exercise_treatment,
                    ),
                )
            else:
                built = (
                    make_underlying_floating_leg(
                        payoff_id=self.payoff_id,
                        leg_id="underlying_purchase",
                        role="underlying_commodity_purchase",
                        currency=self.currency,
                        reference_price_key=ref,
                        quantity=q,
                        sign=Decimal("-1"),
                    ),
                    make_call_leg(
                        payoff_id=self.payoff_id,
                        leg_id="protective_call",
                        role="long_protective_call",
                        currency=self.currency,
                        reference_price_key=ref,
                        strike_price=k,
                        quantity=oq,
                        position_side=OptionPositionSide.HOLDER,
                        settlement_method=self.settlement_method,
                        exercise_treatment=self.exercise_treatment,
                    ),
                )
            object.__setattr__(self, "legs", built)
        super().__post_init__()
