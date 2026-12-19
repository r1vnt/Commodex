"""Participating forward strategy (full protection + partial upside/downside participation) (Section 29)."""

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

__all__ = ("ParticipatingForwardPayoff",)


@dataclass(frozen=True, kw_only=True)
class ParticipatingForwardPayoff(BaseStrategyPayoff):
    """Participating forward preserving asymmetric-ratio put and call legs at a single strike ``K``.

    - Producer: long 100% put(K) + short ``(1 - participation_fraction)`` call(K) -> full floor at K
      and ``participation_fraction`` upside participation above K.
    - Consumer: long 100% call(K) + short ``(1 - participation_fraction)`` put(K) -> full cap at K
      and ``participation_fraction`` downside benefit below K.
    """

    reference_price_key: str
    strike: Decimal
    quantity: Decimal = Decimal("1")
    participation_fraction: Decimal = Decimal("0.5")  # Fraction of favourable move retained in (0, 1)
    perspective: CollarPerspective = CollarPerspective.PRODUCER
    include_underlying_exposure: bool = False
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC

    def __post_init__(self) -> None:
        ref = _text(self.reference_price_key, "reference_price_key")
        k = _exact_decimal(self.strike, "strike")
        q = _exact_decimal(self.quantity, "quantity")
        pf = _exact_decimal(self.participation_fraction, "participation_fraction")
        if q <= Decimal("0"):
            raise ValueError("quantity must be > 0")
        if pf <= Decimal("0") or pf >= Decimal("1"):
            raise ValueError(f"participation_fraction must lie strictly in (0, 1) (got {pf})")
        persp = (
            self.perspective
            if isinstance(self.perspective, CollarPerspective)
            else CollarPerspective(str(self.perspective))
        )
        object.__setattr__(self, "reference_price_key", ref)
        object.__setattr__(self, "strike", k)
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "participation_fraction", pf)
        object.__setattr__(self, "perspective", persp)

        if not self.legs:
            sold_qty = q * (Decimal("1") - pf)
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
                            payoff_id=self.payoff_id, leg_id="long_put", role="full_floor_put",
                            currency=self.currency, reference_price_key=ref, strike_price=k, quantity=q,
                            position_side=OptionPositionSide.HOLDER, settlement_method=self.settlement_method,
                            exercise_treatment=self.exercise_treatment,
                        ),
                        make_call_leg(
                            payoff_id=self.payoff_id, leg_id="short_partial_call", role="partial_upside_call",
                            currency=self.currency, reference_price_key=ref, strike_price=k, quantity=sold_qty,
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
                        make_call_leg(
                            payoff_id=self.payoff_id, leg_id="long_call", role="full_cap_call",
                            currency=self.currency, reference_price_key=ref, strike_price=k, quantity=q,
                            position_side=OptionPositionSide.HOLDER, settlement_method=self.settlement_method,
                            exercise_treatment=self.exercise_treatment,
                        ),
                        make_put_leg(
                            payoff_id=self.payoff_id, leg_id="short_partial_put", role="partial_downside_put",
                            currency=self.currency, reference_price_key=ref, strike_price=k, quantity=sold_qty,
                            position_side=OptionPositionSide.WRITER, settlement_method=self.settlement_method,
                            exercise_treatment=self.exercise_treatment,
                        ),
                    )
                )
            object.__setattr__(self, "legs", tuple(legs))
        super().__post_init__()
