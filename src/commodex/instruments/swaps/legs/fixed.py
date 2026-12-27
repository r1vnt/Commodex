"""Fixed legs: one price, a price for each period, stepped prices or escalating prices.

The fixed price of a period is P = multiplier x base price + differential,
rounded to the leg's price places, then multiplied by the period's quantity.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..enums import AmountStatus, LegKind
from ..exceptions import InvalidSwapPriceRuleError
from ..types import LegPriceRule
from .base import LegInputs, LegPeriodAmount, _exact, finish, period_quantity

__all__ = [
    "FixedPriceSchedule",
    "FixedScheduleKind",
    "PeriodPrice",
    "PriceStep",
    "evaluate_fixed",
    "fixed_rule",
]


class FixedScheduleKind(StrEnum):
    PER_PERIOD = "per_period"  # a stated price for each period
    STEPPED = "stepped"  # a price that changes on stated dates
    ESCALATING = "escalating"  # a base price raised by a rate at regular intervals


@dataclass(frozen=True, slots=True, kw_only=True)
class PeriodPrice:
    period_start: date
    price: Decimal

    def __post_init__(self):
        if type(self.period_start) is not date:
            raise InvalidSwapPriceRuleError("period_start must be a date")
        object.__setattr__(self, "price", _price(self.price, "price"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceStep:
    """``price`` applies to periods starting on or after ``effective_from``, until the next step."""

    effective_from: date
    price: Decimal

    def __post_init__(self):
        if type(self.effective_from) is not date:
            raise InvalidSwapPriceRuleError("effective_from must be a date")
        object.__setattr__(self, "price", _price(self.price, "price"))


def _price(value, name: str) -> Decimal:
    try:
        return _exact(value, name)
    except ValueError as exc:
        raise InvalidSwapPriceRuleError(str(exc)) from exc


@dataclass(frozen=True, slots=True, kw_only=True)
class FixedPriceSchedule:
    """A fixed price that is not the same every period.

    ``ESCALATING`` raises ``base_price`` by ``escalation_rate`` every
    ``interval_months`` from ``escalation_from``: compounded,
    P = base x (1 + r)^n, or simple, P = base x (1 + r n), where n counts whole
    intervals completed before the period starts.
    """

    kind: FixedScheduleKind
    period_prices: tuple[PeriodPrice, ...] = ()
    steps: tuple[PriceStep, ...] = ()
    base_price: Decimal | None = None
    escalation_rate: Decimal | None = None
    escalation_from: date | None = None
    interval_months: int = 12
    compounding: bool = True

    def __post_init__(self):
        object.__setattr__(self, "kind", FixedScheduleKind(self.kind))
        object.__setattr__(self, "period_prices", tuple(sorted(self.period_prices, key=lambda p: p.period_start)))
        object.__setattr__(self, "steps", tuple(sorted(self.steps, key=lambda s: s.effective_from)))
        given = {"period_prices": bool(self.period_prices), "steps": bool(self.steps),
                 "escalation": any(v is not None for v in (self.base_price, self.escalation_rate,
                                                           self.escalation_from))}
        needs = {FixedScheduleKind.PER_PERIOD: "period_prices", FixedScheduleKind.STEPPED: "steps",
                 FixedScheduleKind.ESCALATING: "escalation"}[self.kind]
        extra = [k for k, v in given.items() if v and k != needs]
        if extra or not given[needs]:
            raise InvalidSwapPriceRuleError(f"A {self.kind.value} schedule states only its {needs}")
        if len({p.period_start for p in self.period_prices}) != len(self.period_prices):
            raise InvalidSwapPriceRuleError("Two prices for one period")
        if len({s.effective_from for s in self.steps}) != len(self.steps):
            raise InvalidSwapPriceRuleError("Two steps on one date")
        if self.kind is FixedScheduleKind.ESCALATING:
            if self.base_price is None or self.escalation_rate is None or type(self.escalation_from) is not date:
                raise InvalidSwapPriceRuleError("An escalating price states base_price, escalation_rate and "
                                                "escalation_from")
            object.__setattr__(self, "base_price", _price(self.base_price, "base_price"))
            object.__setattr__(self, "escalation_rate", _price(self.escalation_rate, "escalation_rate"))
            if self.escalation_rate <= -1:
                raise InvalidSwapPriceRuleError("An escalation rate of -100% or less wipes out the price")
        if isinstance(self.interval_months, bool) or not isinstance(self.interval_months, int) \
                or self.interval_months < 1:
            raise InvalidSwapPriceRuleError("interval_months must be a positive int")

    def price_for(self, period_start: date) -> Decimal:
        """The base fixed price of the period starting ``period_start``."""
        if self.kind is FixedScheduleKind.PER_PERIOD:
            for entry in self.period_prices:
                if entry.period_start == period_start:
                    return entry.price
            raise InvalidSwapPriceRuleError(f"No fixed price for the period starting {period_start}")
        if self.kind is FixedScheduleKind.STEPPED:
            applicable = [s for s in self.steps if s.effective_from <= period_start]
            if not applicable:
                raise InvalidSwapPriceRuleError(f"No price step applies to the period starting {period_start}")
            return applicable[-1].price
        months = (period_start.year - self.escalation_from.year) * 12 + period_start.month \
            - self.escalation_from.month - (period_start.day < self.escalation_from.day)
        n = max(months // self.interval_months, 0)
        rate = self.escalation_rate
        return self.base_price * ((1 + rate) ** n if self.compounding else 1 + rate * n)

    def check_periods(self, period_starts: Iterable[date]) -> None:
        """A per-period schedule covers exactly the leg's periods; a stepped one starts by the first."""
        starts = sorted(set(period_starts))
        if self.kind is FixedScheduleKind.PER_PERIOD:
            stated = {p.period_start for p in self.period_prices}
            missing, extra = sorted(set(starts) - stated), sorted(stated - set(starts))
            if missing or extra:
                raise InvalidSwapPriceRuleError(
                    "The fixed price schedule does not match the leg's periods"
                    + (f"; missing {', '.join(map(str, missing))}" if missing else "")
                    + (f"; not a period start: {', '.join(map(str, extra))}" if extra else ""))
        elif self.kind is FixedScheduleKind.STEPPED and starts and self.steps[0].effective_from > starts[0]:
            raise InvalidSwapPriceRuleError(f"The first price step starts after the first period ({starts[0]})")


def fixed_rule(*, currency: str, price=None, schedule: FixedPriceSchedule | None = None, unit: str | None = None,
               multiplier=1, differential=0) -> LegPriceRule:
    """A fixed price rule: one ``price`` or a ``schedule``."""
    return LegPriceRule(kind=LegKind.FIXED, price_currency=currency, price_unit=unit, fixed_price=price,
                        fixed_schedule=schedule, multiplier=multiplier, differential=differential)


def base_fixed_price(rule: LegPriceRule, period_start: date) -> Decimal:
    """The fixed price (or rate) before multiplier and differential."""
    return rule.fixed_price if rule.fixed_price is not None else rule.fixed_schedule.price_for(period_start)


def evaluate_fixed(leg, period, inputs: LegInputs, *, fx=None) -> LegPeriodAmount:
    rule = leg.price_rule
    base = base_fixed_price(rule, period.accrual_start)
    price = leg.rounding.round_price(rule.multiplier * base + rule.differential)
    quantity, missing = period_quantity(leg, period, inputs)
    status = AmountStatus.RESOLVED if quantity is not None else AmountStatus.UNRESOLVED
    return finish(leg, period, price=price, quantity=quantity,
                  price_amount=price * quantity if quantity is not None else None, status=status, inputs=inputs,
                  fx=fx, missing=missing, components={"base_price": base, "multiplier": rule.multiplier,
                                                      "differential": rule.differential})
