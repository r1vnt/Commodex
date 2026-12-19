"""Binary call payoff ``C * 1_{S_T > K}`` (or ``>= K``) with explicit boundary semantics (Section 10.1 & 10.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import BoundaryTreatment
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseDigitalPayoff, DigitalPayoutSpec
from .cash_or_nothing import CashOrNothingPayoff
from .threshold import MonitoringStyle, ThresholdCondition, ThresholdDirection

__all__ = ("BinaryCallPayoff",)


@dataclass(frozen=True, kw_only=True)
class BinaryCallPayoff(BaseDigitalPayoff):
    """Binary call paying ``payout`` when ``reference_price_key > strike_price`` (or ``>=`` if INCLUSIVE)."""

    reference_price_key: str
    strike_price: Decimal
    payout_amount: Decimal | None = None
    payout_reference: str | None = None
    boundary: BoundaryTreatment = BoundaryTreatment.STRICT

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "reference_price_key", _text(self.reference_price_key, "reference_price_key"))
        object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))
        b = self.boundary if isinstance(self.boundary, BoundaryTreatment) else BoundaryTreatment(str(self.boundary))
        object.__setattr__(self, "boundary", b)
        # Validate payout spec immediately
        DigitalPayoutSpec(amount=self.payout_amount, amount_reference=self.payout_reference)

    def _delegate(self) -> CashOrNothingPayoff:
        return CashOrNothingPayoff(
            payoff_id=self.payoff_id,
            currency=self.currency,
            settlement_timing=self.settlement_timing,
            position_side=self.position_side,
            quotation_scale=self.quotation_scale,
            rounding=self.rounding,
            contingent_confirmation_key=self.contingent_confirmation_key,
            condition=ThresholdCondition(
                observable_key=self.reference_price_key,
                level=self.strike_price,
                direction=ThresholdDirection.ABOVE,
                boundary=self.boundary,
                monitoring=MonitoringStyle.TERMINAL,
            ),
            payout=DigitalPayoutSpec(amount=self.payout_amount, amount_reference=self.payout_reference),
        )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return self._delegate().get_dependencies()

    def evaluate(self, context: Any) -> PayoffResult:
        return self._delegate().evaluate(context)
