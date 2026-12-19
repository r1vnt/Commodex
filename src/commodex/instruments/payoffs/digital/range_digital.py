"""Range digital payoff ``Pi = C * 1_{L <= S_T <= U}`` with configurable boundary inclusion (Section 10.3)."""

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

__all__ = ("RangeDigitalPayoff",)


@dataclass(frozen=True, kw_only=True)
class RangeDigitalPayoff(BaseDigitalPayoff):
    """Range digital paying ``C`` when ``L <= S_T <= U`` (or outside range when ``pay_inside=False``)."""

    reference_price_key: str
    lower_bound: Decimal
    upper_bound: Decimal
    payout_amount: Decimal | None = None
    payout_reference: str | None = None
    lower_boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    upper_boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    pay_inside: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "reference_price_key", _text(self.reference_price_key, "reference_price_key"))
        lo = _exact_decimal(self.lower_bound, "lower_bound")
        hi = _exact_decimal(self.upper_bound, "upper_bound")
        if hi < lo:
            raise ValueError(f"upper_bound ({hi}) cannot be less than lower_bound ({lo})")
        object.__setattr__(self, "lower_bound", lo)
        object.__setattr__(self, "upper_bound", hi)
        lb = (
            self.lower_boundary
            if isinstance(self.lower_boundary, BoundaryTreatment)
            else BoundaryTreatment(str(self.lower_boundary))
        )
        ub = (
            self.upper_boundary
            if isinstance(self.upper_boundary, BoundaryTreatment)
            else BoundaryTreatment(str(self.upper_boundary))
        )
        object.__setattr__(self, "lower_boundary", lb)
        object.__setattr__(self, "upper_boundary", ub)
        DigitalPayoutSpec(amount=self.payout_amount, amount_reference=self.payout_reference)

    def _delegate(self) -> CashOrNothingPayoff:
        direction = ThresholdDirection.INSIDE_RANGE if self.pay_inside else ThresholdDirection.OUTSIDE_RANGE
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
                level=self.lower_bound,
                upper_level=self.upper_bound,
                direction=direction,
                boundary=self.lower_boundary,
                upper_boundary=self.upper_boundary,
                monitoring=MonitoringStyle.TERMINAL,
            ),
            payout=DigitalPayoutSpec(amount=self.payout_amount, amount_reference=self.payout_reference),
        )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return self._delegate().get_dependencies()

    def evaluate(self, context: Any) -> PayoffResult:
        return self._delegate().evaluate(context)
