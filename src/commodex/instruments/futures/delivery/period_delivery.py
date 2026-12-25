"""Ratable delivery through a month or another period.

A delivery-period contract (power, gas) delivers its quantity day by day:
each day's share follows the contract's own delivery intervals, so a
23-hour clock-change day gets 23 hours. Other contracts delivering ratably
split the quantity evenly over the delivery days, with any indivisible
remainder placed on the earliest days. Either way the daily quantities add
up exactly to the total.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from ..base import FuturesInstrument
from ..enums import ContractVariant
from ..exceptions import FuturesValidationError, InvalidFuturesQuantityError
from ..types import exact_decimal

__all__ = ["RatableProgress", "RatableSchedule", "ratable_progress", "ratable_schedule"]

_DAY = timedelta(days=1)


@dataclass(frozen=True, slots=True, kw_only=True)
class RatableSchedule:
    instrument_id: str
    contracts: int
    unit: str
    days: tuple[tuple[date, Decimal], ...]

    @property
    def total(self) -> Decimal:
        return sum((q for _, q in self.days), Decimal(0))

    def due_through(self, day: date) -> Decimal:
        return sum((q for d, q in self.days if d <= day), Decimal(0))


def _period(instrument):
    terms = instrument.delivery_terms
    if terms is not None and terms.delivery_start is not None:
        return terms.delivery_start, terms.delivery_end
    return instrument.maturity.start, instrument.maturity.end


def ratable_schedule(instrument: FuturesInstrument, contracts: int, *, delivery_days=None,
                     step: Decimal | None = None) -> RatableSchedule:
    """Daily quantities for ``contracts`` contracts.

    ``delivery_days`` restricts an even split to those days (for example
    business days); ``step`` is the smallest deliverable amount for an even
    split (default: one unit).
    """
    if type(contracts) is not int or contracts <= 0:
        raise InvalidFuturesQuantityError("contracts is a positive whole number")
    start, end = _period(instrument)
    unit = instrument.economics.size_unit
    total = instrument.economics.quantity(contracts)
    rules = instrument.variant(ContractVariant.DELIVERY_PERIOD)
    if rules is not None and delivery_days is None:
        days = []
        day = start
        while day <= end:
            per_day = rules.quantity(day, day) * contracts
            if per_day:
                days.append((day, per_day))
            day += _DAY
        if sum(q for _, q in days) != total:
            raise InvalidFuturesQuantityError("The daily delivery intervals do not add up to the contract size")
        return RatableSchedule(instrument_id=str(instrument.instrument_id), contracts=contracts, unit=unit,
                               days=tuple(days))
    if delivery_days is None:
        delivery_days = [start + _DAY * i for i in range((end - start).days + 1)]
    delivery_days = sorted(set(delivery_days))
    if not delivery_days or delivery_days[0] < start or delivery_days[-1] > end:
        raise FuturesValidationError(f"Delivery days must fall within {start} to {end}")
    step = exact_decimal(step if step is not None else 1, "step", positive=True, allow_zero=False)
    units = total / step
    if units != units.to_integral_value():
        raise InvalidFuturesQuantityError(f"{total} {unit} is not a whole number of {step} {unit} steps")
    whole, remainder = divmod(int(units), len(delivery_days))
    days = tuple((d, (whole + (1 if i < remainder else 0)) * step) for i, d in enumerate(delivery_days))
    return RatableSchedule(instrument_id=str(instrument.instrument_id), contracts=contracts, unit=unit,
                           days=tuple((d, q) for d, q in days if q))


@dataclass(frozen=True, slots=True, kw_only=True)
class RatableProgress:
    as_of: date
    due: Decimal
    delivered: Decimal
    unit: str

    @property
    def shortfall(self) -> Decimal:
        return max(self.due - self.delivered, Decimal(0))

    @property
    def excess(self) -> Decimal:
        return max(self.delivered - self.due, Decimal(0))


def ratable_progress(schedule: RatableSchedule, delivered: Mapping[date, Decimal], *, as_of: date) -> RatableProgress:
    """Due against supplied delivered quantities through ``as_of`` (deliveries after it are ignored)."""
    done = sum((exact_decimal(q, "delivered") for d, q in delivered.items() if d <= as_of), Decimal(0))
    return RatableProgress(as_of=as_of, due=schedule.due_through(as_of), delivered=done, unit=schedule.unit)
