"""One leg period as resolved at a cutoff."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..enums import (
    AmountStatus,
    PeriodDeterminationState,
    PeriodFixingState,
    PeriodPaymentState,
    SwapPeriodState,
)
from ..exposure.volume import QuantityBasis
from ..legs.base import LegPeriodAmount
from ..pricing.disruption import FixingDecision

__all__ = ["SwapPeriodResult"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapPeriodResult:
    """A leg period's state, quantity, fixings, average, fallbacks and gross amount.

    ``known_fixings`` and ``missing_fixings`` map each benchmark to its
    fixing days. ``fallbacks`` holds the decision for every day that needed
    more than the scheduled publication, naming the step used and who
    decided it. ``gross_amount`` is the leg's own amount before netting, or
    None while unknown; a provisional estimate is never put there.
    """

    leg_id: str
    period_id: str
    accrual_start: date
    accrual_end: date
    payment_date: date
    determination_date: date
    state: SwapPeriodState
    fixing_state: PeriodFixingState
    determination_state: PeriodDeterminationState
    payment_state: PeriodPaymentState
    status: AmountStatus
    quantity: Decimal | None
    unit: str
    quantity_basis: QuantityBasis
    known_fixings: Mapping[str, tuple[date, ...]] = field(default_factory=dict)
    missing_fixings: Mapping[str, tuple[date, ...]] = field(default_factory=dict)
    average: Decimal | None = None  # the period price (an average, a single fixing or the fixed price)
    provisional_average: Decimal | None = None  # a running average while fixings are missing; information only
    provisional_amount: Decimal | None = None  # the leg amount on that running average; never netted or paid
    estimate_withheld: bool = False  # an estimate exists but the missing-data policy does not show it
    fallbacks: tuple[FixingDecision, ...] = ()
    gross_amount: Decimal | None = None
    currency: str = ""
    paid: Decimal = Decimal(0)
    amount: LegPeriodAmount | None = None  # the full evaluated record, with conversions and observations

    @property
    def resolved(self) -> bool:
        return self.status is AmountStatus.RESOLVED
