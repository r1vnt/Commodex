"""Future charter hire: forward time charters (section 19.2).

A forward time charter hires a vessel of a stated class for a period that
starts in a future delivery window, at a daily hire rate. Hire is normally
paid in advance in fixed instalments (every 15 days by default, due on or a
set number of days before the first day each covers); the final
hire settles the actual days on hire less off-hire. Charter-party terms,
off-hire events and performance claims belong to the dedicated Freight
package.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import references
from ..exceptions import ForwardValidationError
from .route import VesselClass

__all__ = ["ForwardTimeCharter", "HireInstalment", "HireStatement"]


@dataclass(frozen=True, slots=True)
class HireInstalment:
    due: date
    start: date
    end: date
    days: int
    amount: Money


@dataclass(frozen=True, slots=True)
class HireStatement:
    days_on_hire: Decimal
    off_hire_days: Decimal
    hire: Money
    ballast_bonus: Money
    paid: Money

    @property
    def balance(self) -> Money:
        """Positive when the charterer still owes hire."""
        amount = self.hire.amount + self.ballast_bonus.amount - self.paid.amount
        return Money(amount=amount, currency=self.hire.currency)


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardTimeCharter:
    charter_id: str
    vessel_class: VesselClass
    delivery_start: date
    delivery_end: date
    delivery_place: str
    redelivery_places: tuple[str, ...]
    minimum_days: int
    maximum_days: int
    hire_rate: Decimal
    currency: str
    instalment_days: int = 15
    payment_days_before: int = 0
    ballast_bonus: Decimal = Decimal(0)
    charter_party_reference: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "charter_id", _text(self.charter_id, "charter_id"))
        if not isinstance(self.vessel_class, VesselClass):
            raise ForwardValidationError("Expected a vessel class")
        if not isinstance(self.delivery_start, date) or not isinstance(self.delivery_end, date) \
                or self.delivery_end < self.delivery_start:
            raise ForwardValidationError("A delivery window needs dates with end on or after start")
        object.__setattr__(self, "delivery_place", _text(self.delivery_place, "delivery place"))
        places = references(self.redelivery_places, "redelivery place")
        if not places:
            raise ForwardValidationError("Name the redelivery range")
        object.__setattr__(self, "redelivery_places", places)
        for name in ("minimum_days", "maximum_days", "instalment_days"):
            if type(getattr(self, name)) is not int or getattr(self, name) <= 0:
                raise ForwardValidationError(f"{name} must be a positive whole number")
        if type(self.payment_days_before) is not int or self.payment_days_before < 0:
            raise ForwardValidationError("payment_days_before must be a non-negative whole number")
        if self.minimum_days > self.maximum_days:
            raise ForwardValidationError("The minimum period cannot exceed the maximum")
        for name in ("hire_rate", "ballast_bonus"):
            value = _exact_decimal(getattr(self, name), name)
            if value < 0:
                raise ForwardValidationError(f"{name} cannot be negative")
            object.__setattr__(self, name, value)
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        if self.charter_party_reference is not None:
            object.__setattr__(self, "charter_party_reference", _text(self.charter_party_reference, "charter party"))

    def delivery_problems(self, *, delivered_on: date, place: str) -> tuple[str, ...]:
        found = []
        if not self.delivery_start <= delivered_on <= self.delivery_end:
            found.append(f"delivery on {delivered_on} is outside {self.delivery_start} to {self.delivery_end}")
        if place != self.delivery_place:
            found.append(f"delivered at {place}, not {self.delivery_place}")
        return tuple(found)

    def redelivery_problems(self, *, delivered_on: date, redelivered_on: date, place: str) -> tuple[str, ...]:
        found = []
        days = (redelivered_on - delivered_on).days
        if days < self.minimum_days:
            found.append(f"redelivered after {days} days; the minimum period is {self.minimum_days}")
        elif days > self.maximum_days:
            found.append(f"redelivered after {days} days; the maximum period is {self.maximum_days}")
        if place not in self.redelivery_places:
            found.append(f"{place} is outside the redelivery range")
        return tuple(found)

    def instalments(self, delivered_on: date, until: date) -> tuple[HireInstalment, ...]:
        """Hire instalments in advance from delivery, each due ``payment_days_before`` its first day.

        The last instalment covers only the days up to ``until`` (the
        expected redelivery date).
        """
        if until <= delivered_on:
            raise ForwardValidationError("Instalments need an end after delivery")
        result, start = [], delivered_on
        while start < until:
            end = min(start + timedelta(days=self.instalment_days), until)
            days = (end - start).days
            due = start - timedelta(days=self.payment_days_before)
            result.append(HireInstalment(due, start, end, days,
                                         Money(amount=self.hire_rate * days, currency=self.currency)))
            start = end
        return tuple(result)

    def final_hire(self, *, delivered_on: date, redelivered_on: date, off_hire_days=0, paid=0) -> HireStatement:
        """Hire for the days on hire less supplied off-hire, against hire already paid."""
        if redelivered_on <= delivered_on:
            raise ForwardValidationError("Redelivery must follow delivery")
        days = Decimal((redelivered_on - delivered_on).days)
        off = _exact_decimal(off_hire_days, "off-hire days")
        if not 0 <= off <= days:
            raise ForwardValidationError("Off-hire days must lie between zero and the days on hire")
        return HireStatement(days, off, Money(amount=(days - off) * self.hire_rate, currency=self.currency),
                             Money(amount=self.ballast_bonus, currency=self.currency),
                             Money(amount=_exact_decimal(paid, "hire paid"), currency=self.currency))
