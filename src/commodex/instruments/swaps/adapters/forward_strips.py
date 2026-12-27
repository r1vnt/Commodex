"""A strip of cash-settled forwards restated as one fixed-for-floating swap.

Several separately settled periods against one floating benchmark are
economically a swap (forwards' ``classify_freight`` points here). This
adapter takes the strip's settlements as plain records, so Swaps never
imports Forwards, and builds one fixed-floating swap with a period for each
settlement: per-period fixed prices and quantities are kept exactly.

The buyer of the forwards pays the fixed price and receives the floating
one, so the buyer is the swap's ``fixed_payer``. The forwards' own
references are returned alongside the swap (``source_references``), never
discarded.

Restating does not end the forwards. Recording the replacement is a
lifecycle decision for whoever holds both.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise

from ...cashflows.schedules.payment_lags import PaymentLag
from ..contracts.fixed_floating import fixed_floating_swap
from ..exceptions import InvalidSwapContractError
from ..legs.fixed import FixedPriceSchedule, PeriodPrice
from ..quantities.schedules import per_period_quantity
from ..types import LegSchedule

__all__ = ["StripRestatement", "StripSettlement", "forward_strip_swap"]


@dataclass(frozen=True, slots=True, kw_only=True)
class StripSettlement:
    """One settlement of the strip: its pricing month, contract rate and quantity."""

    reference: str  # the forward's own identifier, kept for the audit trail
    period_start: date
    period_end: date
    fixed_price: Decimal
    quantity: Decimal

    def __post_init__(self):
        for name in ("fixed_price", "quantity"):
            value = getattr(self, name)
            if isinstance(value, (bool, float)):
                raise InvalidSwapContractError(f"{name} is exact; pass a Decimal, int or string")
            object.__setattr__(self, name, Decimal(str(value)))
        if self.quantity <= 0:
            raise InvalidSwapContractError("A strip settlement has a positive quantity")
        if self.period_end < self.period_start:
            raise InvalidSwapContractError("A strip settlement ends on or after it starts")
        if not self.reference:
            raise InvalidSwapContractError("A strip settlement names the forward it came from")


@dataclass(frozen=True, slots=True, kw_only=True)
class StripRestatement:
    swap: object  # the SwapInstrument
    source_references: tuple[str, ...]


def _month_start(d: date) -> bool:
    return d.day == 1


def _month_end(d: date) -> bool:
    return (d + timedelta(days=1)).day == 1


def forward_strip_swap(settlements: Sequence[StripSettlement], *, instrument_id: str, specification,
                       trade_date: date, commodity, benchmark, currency: str, unit: str, payment_lag_days: int = 5,
                       averaging="arithmetic_mean", **options) -> StripRestatement:
    """One monthly fixed-floating swap reproducing the strip's settlements, in date order."""
    items = sorted(settlements, key=lambda s: s.period_start)
    if len(items) < 2:
        raise InvalidSwapContractError("A single settlement stays a forward; a swap needs several")
    if len({s.reference for s in items}) != len(items):
        raise InvalidSwapContractError("Two settlements name the same forward")
    for s in items:
        if not (_month_start(s.period_start) and _month_end(s.period_end) and
                s.period_start.month == s.period_end.month and s.period_start.year == s.period_end.year):
            raise InvalidSwapContractError(f"{s.reference} does not price over one calendar month")
    for before, after in pairwise(items):
        if after.period_start != before.period_end + timedelta(days=1):
            raise InvalidSwapContractError(f"{before.reference} and {after.reference} leave a gap or overlap; "
                                           "a swap's periods are consecutive")
    schedule = LegSchedule(frequency="monthly", payment_lag=PaymentLag(offset=payment_lag_days))
    effective, termination = items[0].period_start, items[-1].period_end
    prices = {s.fixed_price for s in items}
    quantities = {s.quantity for s in items}
    pricing = {"fixed_price": next(iter(prices))} if len(prices) == 1 else {"fixed_schedule": FixedPriceSchedule(
        kind="per_period", period_prices=tuple(PeriodPrice(period_start=s.period_start, price=s.fixed_price)
                                               for s in items))}
    volume = {"quantity": next(iter(quantities)), "unit": unit} if len(quantities) == 1 else {
        "quantity_rule": per_period_quantity(schedule, effective, termination, unit=unit,
                                             values={s.period_start: s.quantity for s in items})}
    swap = fixed_floating_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                               effective_date=effective, termination_date=termination, commodity=commodity,
                               benchmark=benchmark, currency=currency, schedule=schedule, averaging=averaging,
                               **pricing, **volume, **options)
    return StripRestatement(swap=swap, source_references=tuple(s.reference for s in items))
