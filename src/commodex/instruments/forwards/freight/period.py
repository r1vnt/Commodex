"""Reserved freight capacity and future transportation services (section 19.2).

A capacity reservation (a contract of affreightment, a rail or barge
programme, reserved container slots or pipeline transport) commits a
carrier to move a total quantity in a number of liftings over a period.
:class:`FreightCapacityReservation` checks each lifting's size, loading date
and destination, tracks what is left, and charges any agreed fee for
reserved capacity the shipper did not use once the period ends.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import references
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .route import FreightRoute

__all__ = ["CapacityPosition", "FreightCapacityReservation", "Lifting", "TransportMode"]


class TransportMode(StrEnum):
    VESSEL = "vessel"
    BARGE = "barge"
    RAIL = "rail"
    TRUCK = "truck"
    PIPELINE = "pipeline"
    CONTAINER = "container"


@dataclass(frozen=True, slots=True, kw_only=True)
class Lifting:
    lifting_id: str
    quantity: QuantityAmount
    loaded_on: date
    destination: str

    def __post_init__(self):
        object.__setattr__(self, "lifting_id", _text(self.lifting_id, "lifting_id"))
        if not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude <= 0:
            raise ForwardValidationError("A lifting needs a positive quantity")
        if not isinstance(self.loaded_on, date):
            raise ForwardValidationError("loaded_on must be a date")
        object.__setattr__(self, "destination", _text(self.destination, "destination"))


@dataclass(frozen=True, slots=True)
class CapacityPosition:
    lifted: QuantityAmount
    remaining: QuantityAmount
    liftings: int
    unused_charge: Money | None


@dataclass(frozen=True, slots=True, kw_only=True)
class FreightCapacityReservation:
    reservation_id: str
    mode: TransportMode
    origin: str
    destinations: tuple[str, ...]
    period_start: date
    period_end: date
    total: QuantityAmount
    currency: str
    rate_per_unit: Decimal
    minimum_lifting: QuantityAmount | None = None
    maximum_lifting: QuantityAmount | None = None
    maximum_liftings: int | None = None
    unused_capacity_rate: Decimal | None = None
    route: FreightRoute | None = None

    def __post_init__(self):
        object.__setattr__(self, "reservation_id", _text(self.reservation_id, "reservation_id"))
        object.__setattr__(self, "mode", TransportMode(self.mode))
        object.__setattr__(self, "origin", _text(self.origin, "origin"))
        destinations = references(self.destinations, "destination")
        if not destinations:
            raise ForwardValidationError("Name the permitted destinations")
        object.__setattr__(self, "destinations", destinations)
        if not isinstance(self.period_start, date) or not isinstance(self.period_end, date) \
                or self.period_end < self.period_start:
            raise ForwardValidationError("A reservation period needs dates with end on or after start")
        if not isinstance(self.total, QuantityAmount) or self.total.magnitude <= 0:
            raise ForwardValidationError("The reserved total must be a positive QuantityAmount")
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        for name in ("rate_per_unit", "unused_capacity_rate"):
            if getattr(self, name) is not None:
                value = _exact_decimal(getattr(self, name), name)
                if value < 0:
                    raise ForwardValidationError(f"{name} cannot be negative")
                object.__setattr__(self, name, value)
        for name in ("minimum_lifting", "maximum_lifting"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, QuantityAmount) or value.magnitude <= 0):
                raise ForwardValidationError(f"{name} must be a positive QuantityAmount")
        if self.minimum_lifting and self.maximum_lifting and \
                self.minimum_lifting.to(self.total.unit).exact > self.maximum_lifting.to(self.total.unit).exact:
            raise ForwardValidationError("The minimum lifting cannot exceed the maximum")
        if self.maximum_liftings is not None and (type(self.maximum_liftings) is not int or self.maximum_liftings <= 0):
            raise ForwardValidationError("maximum_liftings must be a positive whole number")

    def _units(self, quantity: QuantityAmount) -> Fraction:
        return quantity.to(self.total.unit).exact

    def lifting_problems(self, lifting: Lifting, existing: Iterable[Lifting] = ()) -> tuple[str, ...]:
        prior = [x for x in existing if x.lifting_id != lifting.lifting_id]
        found = []
        if not self.period_start <= lifting.loaded_on <= self.period_end:
            found.append(f"loading on {lifting.loaded_on} is outside the reservation period")
        if lifting.destination not in self.destinations:
            found.append(f"{lifting.destination} is not a permitted destination")
        size = self._units(lifting.quantity)
        if self.minimum_lifting is not None and size < self._units(self.minimum_lifting):
            found.append("the lifting is below the minimum lifting size")
        if self.maximum_lifting is not None and size > self._units(self.maximum_lifting):
            found.append("the lifting is above the maximum lifting size")
        if self.maximum_liftings is not None and len(prior) + 1 > self.maximum_liftings:
            found.append(f"more than {self.maximum_liftings} liftings")
        if sum((self._units(x.quantity) for x in prior), Fraction(0)) + size > self.total.exact:
            found.append("the lifting would exceed the reserved total")
        return tuple(found)

    def freight(self, lifting: Lifting) -> Money:
        return Money(amount=lifting.quantity.to(self.total.unit).magnitude * self.rate_per_unit,
                     currency=self.currency)

    def position(self, liftings: Iterable[Lifting], *, as_of: date) -> CapacityPosition:
        """Lifted and remaining capacity; the unused-capacity charge once the period has ended."""
        done = [x for x in liftings if x.loaded_on <= as_of]
        lifted = sum((self._units(x.quantity) for x in done), Fraction(0))
        remaining = max(self.total.exact - lifted, Fraction(0))
        charge = None
        if as_of > self.period_end and self.unused_capacity_rate is not None:
            charge = Money(amount=QuantityAmount.from_fraction(remaining, self.total.unit).magnitude
                           * self.unused_capacity_rate, currency=self.currency)
        return CapacityPosition(QuantityAmount.from_fraction(lifted, self.total.unit),
                                QuantityAmount.from_fraction(remaining, self.total.unit), len(done), charge)
