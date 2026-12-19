"""Three-way commodity collar strategy (E&P producer & consumer 3-leg hedge) (Section 29)."""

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

__all__ = ("ThreeWayCollarPayoff",)


@dataclass(frozen=True, kw_only=True)
class ThreeWayCollarPayoff(BaseStrategyPayoff):
    """Three-way commodity collar preserving all 3 option legs (and optional underlying exposure).

    - Producer (``K1 < K2 < K3``): short sub-floor put(K1) + long floor put(K2) + short cap call(K3)
    - Consumer (``K1 < K2 < K3``): short floor put(K1) + long cap call(K2) + short super-cap call(K3)
    """

    reference_price_key: str
    strike_1: Decimal  # Sub-floor put (producer) or short floor put (consumer)
    strike_2: Decimal  # Long floor put (producer) or long cap call (consumer)
    strike_3: Decimal  # Short cap call (producer) or short super-cap call (consumer)
    quantity: Decimal = Decimal("1")
    perspective: CollarPerspective = CollarPerspective.PRODUCER
    include_underlying_exposure: bool = False
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC

    def __post_init__(self) -> None:
        ref = _text(self.reference_price_key, "reference_price_key")
        k1 = _exact_decimal(self.strike_1, "strike_1")
        k2 = _exact_decimal(self.strike_2, "strike_2")
        k3 = _exact_decimal(self.strike_3, "strike_3")
        if not (k1 < k2 < k3):
            raise ValueError(f"ThreeWayCollarPayoff requires strike_1 ({k1}) < strike_2 ({k2}) < strike_3 ({k3})")
        q = _exact_decimal(self.quantity, "quantity")
        if q <= Decimal("0"):
            raise ValueError("quantity must be > 0")
        persp = (
            self.perspective
            if isinstance(self.perspective, CollarPerspective)
            else CollarPerspective(str(self.perspective))
        )
        object.__setattr__(self, "reference_price_key", ref)
        object.__setattr__(self, "strike_1", k1)
        object.__setattr__(self, "strike_2", k2)
        object.__setattr__(self, "strike_3", k3)
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "perspective", persp)

        if not self.legs:
            legs: list[StrategyLeg] = []
            if persp is CollarPerspective.PRODUCER:
                if self.include_underlying_exposure:
                    legs.append(
                        make_underlying_floating_leg(
                            payoff_id=self.payoff_id, leg_id="underlying_sale", role="underlying_commodity_sale",
                            currency=self.currency, reference_price_key=ref, quantity=q, sign=Decimal("1"),
                        )
                    )
                legs.extend(
                    (
                        make_put_leg(
                            payoff_id=self.payoff_id, leg_id="short_subfloor_put", role="short_subfloor_put",
                            currency=self.currency, reference_price_key=ref, strike_price=k1, quantity=q,
                            position_side=OptionPositionSide.WRITER, settlement_method=self.settlement_method,
                            exercise_treatment=self.exercise_treatment,
                        ),
                        make_put_leg(
                            payoff_id=self.payoff_id, leg_id="long_floor_put", role="long_floor_put",
                            currency=self.currency, reference_price_key=ref, strike_price=k2, quantity=q,
                            position_side=OptionPositionSide.HOLDER, settlement_method=self.settlement_method,
                            exercise_treatment=self.exercise_treatment,
                        ),
                        make_call_leg(
                            payoff_id=self.payoff_id, leg_id="short_cap_call", role="short_cap_call",
                            currency=self.currency, reference_price_key=ref, strike_price=k3, quantity=q,
                            position_side=OptionPositionSide.WRITER, settlement_method=self.settlement_method,
                            exercise_treatment=self.exercise_treatment,
                        ),
                    )
                )
            else:
                if self.include_underlying_exposure:
                    legs.append(
                        make_underlying_floating_leg(
                            payoff_id=self.payoff_id, leg_id="underlying_purchase", role="underlying_commodity_purchase",
                            currency=self.currency, reference_price_key=ref, quantity=q, sign=Decimal("-1"),
                        )
                    )
                legs.extend(
                    (
                        make_put_leg(
                            payoff_id=self.payoff_id, leg_id="short_floor_put", role="short_floor_put",
                            currency=self.currency, reference_price_key=ref, strike_price=k1, quantity=q,
                            position_side=OptionPositionSide.WRITER, settlement_method=self.settlement_method,
                            exercise_treatment=self.exercise_treatment,
                        ),
                        make_call_leg(
                            payoff_id=self.payoff_id, leg_id="long_cap_call", role="long_cap_call",
                            currency=self.currency, reference_price_key=ref, strike_price=k2, quantity=q,
                            position_side=OptionPositionSide.HOLDER, settlement_method=self.settlement_method,
                            exercise_treatment=self.exercise_treatment,
                        ),
                        make_call_leg(
                            payoff_id=self.payoff_id, leg_id="short_supercap_call", role="short_supercap_call",
                            currency=self.currency, reference_price_key=ref, strike_price=k3, quantity=q,
                            position_side=OptionPositionSide.WRITER, settlement_method=self.settlement_method,
                            exercise_treatment=self.exercise_treatment,
                        ),
                    )
                )
            object.__setattr__(self, "legs", tuple(legs))
        super().__post_init__()
