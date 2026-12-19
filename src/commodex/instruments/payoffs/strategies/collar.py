"""Producer and consumer commodity price collar strategy (Section 29.1).

Producer collar hedge:
    H(S) = Q * [max(K_f - S, 0) - max(S - K_c, 0)]
Combined with underlying sale (``include_underlying_exposure=True``):
    V(S) = Q * S + H(S)
constraining the effective realised price to ``[K_f, K_c]`` before premiums and basis risk.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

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

__all__ = (
    "CollarPerspective",
    "CollarPayoff",
)


class CollarPerspective(StrEnum):
    """Commercial hedging perspective of a commodity collar."""

    PRODUCER = "producer"  # Long put(K_floor) + Short call(K_cap); optional +Q*S sale
    CONSUMER = "consumer"  # Long call(K_cap) + Short put(K_floor); optional -Q*S purchase


@dataclass(frozen=True, kw_only=True)
class CollarPayoff(BaseStrategyPayoff):
    """Commodity price collar preserving separate put, call, and optional underlying exposure legs."""

    reference_price_key: str
    floor_strike: Decimal  # K_f
    cap_strike: Decimal  # K_c
    quantity: Decimal = Decimal("1")
    perspective: CollarPerspective = CollarPerspective.PRODUCER
    include_underlying_exposure: bool = False  # True -> V(S) = ±Q*S + H(S)
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC

    def __post_init__(self) -> None:
        ref = _text(self.reference_price_key, "reference_price_key")
        kf = _exact_decimal(self.floor_strike, "floor_strike")
        kc = _exact_decimal(self.cap_strike, "cap_strike")
        if kf > kc:
            raise ValueError(f"CollarPayoff requires floor_strike ({kf}) <= cap_strike ({kc})")
        q = _exact_decimal(self.quantity, "quantity")
        if q <= Decimal("0"):
            raise ValueError("quantity must be > 0")
        persp = (
            self.perspective
            if isinstance(self.perspective, CollarPerspective)
            else CollarPerspective(str(self.perspective))
        )
        object.__setattr__(self, "reference_price_key", ref)
        object.__setattr__(self, "floor_strike", kf)
        object.__setattr__(self, "cap_strike", kc)
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "perspective", persp)

        if not self.legs:
            legs: list[StrategyLeg] = []
            if persp is CollarPerspective.PRODUCER:
                if self.include_underlying_exposure:
                    legs.append(
                        make_underlying_floating_leg(
                            payoff_id=self.payoff_id,
                            leg_id="underlying_sale",
                            role="underlying_commodity_sale",
                            currency=self.currency,
                            reference_price_key=ref,
                            quantity=q,
                            sign=Decimal("1"),
                        )
                    )
                legs.append(
                    make_put_leg(
                        payoff_id=self.payoff_id,
                        leg_id="floor_put",
                        role="long_floor_put",
                        currency=self.currency,
                        reference_price_key=ref,
                        strike_price=kf,
                        quantity=q,
                        position_side=OptionPositionSide.HOLDER,
                        settlement_method=self.settlement_method,
                        exercise_treatment=self.exercise_treatment,
                    )
                )
                legs.append(
                    make_call_leg(
                        payoff_id=self.payoff_id,
                        leg_id="cap_call",
                        role="short_cap_call",
                        currency=self.currency,
                        reference_price_key=ref,
                        strike_price=kc,
                        quantity=q,
                        position_side=OptionPositionSide.WRITER,
                        settlement_method=self.settlement_method,
                        exercise_treatment=self.exercise_treatment,
                    )
                )
            else:
                if self.include_underlying_exposure:
                    legs.append(
                        make_underlying_floating_leg(
                            payoff_id=self.payoff_id,
                            leg_id="underlying_purchase",
                            role="underlying_commodity_purchase",
                            currency=self.currency,
                            reference_price_key=ref,
                            quantity=q,
                            sign=Decimal("-1"),
                        )
                    )
                legs.append(
                    make_call_leg(
                        payoff_id=self.payoff_id,
                        leg_id="cap_call",
                        role="long_cap_call",
                        currency=self.currency,
                        reference_price_key=ref,
                        strike_price=kc,
                        quantity=q,
                        position_side=OptionPositionSide.HOLDER,
                        settlement_method=self.settlement_method,
                        exercise_treatment=self.exercise_treatment,
                    )
                )
                legs.append(
                    make_put_leg(
                        payoff_id=self.payoff_id,
                        leg_id="floor_put",
                        role="short_floor_put",
                        currency=self.currency,
                        reference_price_key=ref,
                        strike_price=kf,
                        quantity=q,
                        position_side=OptionPositionSide.WRITER,
                        settlement_method=self.settlement_method,
                        exercise_treatment=self.exercise_treatment,
                    )
                )
            object.__setattr__(self, "legs", tuple(legs))
        super().__post_init__()
