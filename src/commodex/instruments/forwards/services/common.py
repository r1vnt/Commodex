"""Lightweight forward commitments for commodity-associated services (section 20).

A :class:`ServiceCommitment` is a contractual profile, not a full
instrument. It records:

* service commencement and completion, provider, customer and location;
* reserved capacity (an amount such as tank space, or a rate such as
  pipeline throughput) and scheduled utilisation;
* charges: a fixed reservation price, a capacity charge per unit of reserved
  capacity and a variable unit charge on utilisation (:class:`ServiceCharges`);
* a minimum utilisation commitment per billing period, charged at the unit
  rate when not met;
* availability conditions that abate charges when the provider cannot
  perform (:class:`AvailabilityTerms`);
* cancellation provisions on the section 10
  :class:`~..flexibility.cancellation.CancellationRight`, with an agreed fee.

:meth:`ServiceCommitment.statement` bills one period from supplied
utilisation and availability. Storage contracts, transportation rights and
tolling agreements can be far richer than this; ``dedicated_family`` names
the future instrument family that should own the full instrument, and
``instrument_reference`` can point to it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar

from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import fraction, references
from ..exceptions import ForwardValidationError
from ..flexibility.cancellation import (
    CancellationNotice,
    CancellationOutcome,
    CancellationRight,
    resolve_cancellation,
)
from ..flexibility.rights import RightStatus
from ..quantities.fixed import FlowRate, QuantityAmount
from ..quantities.scheduled import QuantitySchedule

__all__ = [
    "AvailabilityTerms",
    "CancellationTerms",
    "ServiceCharges",
    "ServiceCommitment",
    "ServiceStatement",
    "ServiceStatus",
]


class ServiceStatus(StrEnum):
    NOT_COMMENCED = "not_commenced"
    ACTIVE = "active"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


def _money(amount, currency) -> Money:
    return Money(amount=amount, currency=currency)


@dataclass(frozen=True, slots=True, kw_only=True)
class ServiceCharges:
    """Per billing period: a fixed reservation fee and a charge per unit of reserved capacity;
    per unit used: ``unit_charge`` in ``utilisation_unit``.

    ``deficiency_rate`` is the charge per unit of use below the minimum
    commitment; it defaults to the unit charge.
    """

    currency: str
    reservation_fee: Decimal = Decimal(0)
    capacity_rate: Decimal = Decimal(0)
    unit_charge: Decimal = Decimal(0)
    utilisation_unit: str | None = None
    deficiency_rate: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        for name in ("reservation_fee", "capacity_rate", "unit_charge"):
            value = _exact_decimal(getattr(self, name), name)
            if value < 0:
                raise ForwardValidationError(f"{name} cannot be negative")
            object.__setattr__(self, name, value)
        if self.deficiency_rate is not None:
            rate = _exact_decimal(self.deficiency_rate, "deficiency rate")
            if rate < 0:
                raise ForwardValidationError("deficiency_rate cannot be negative")
            object.__setattr__(self, "deficiency_rate", rate)
        if (self.unit_charge or self.deficiency_rate) and not self.utilisation_unit:
            raise ForwardValidationError("Utilisation charges need the unit they are charged per")
        if self.utilisation_unit is not None:
            QuantityAmount.zero(self.utilisation_unit)


@dataclass(frozen=True, slots=True, kw_only=True)
class AvailabilityTerms:
    """The provider must make the service available at least ``minimum_availability`` of the time.

    When the service is unavailable for part of a period, reservation
    charges are abated pro rata (``abate_reservation``) and the minimum
    utilisation scales down with availability (``scale_minimum``), so the
    customer is not charged for capacity it could not use. Abatement can
    start only below the guaranteed level (``abate_below_minimum_only``).
    """

    minimum_availability: Decimal = Decimal(1)
    abate_reservation: bool = True
    scale_minimum: bool = True
    abate_below_minimum_only: bool = False
    conditions: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "minimum_availability", fraction(self.minimum_availability, "minimum availability"))
        object.__setattr__(self, "conditions", references(self.conditions, "availability condition"))


@dataclass(frozen=True, slots=True, kw_only=True)
class CancellationTerms:
    """A cancellation right with a fixed fee and/or a fee per day of service cancelled.

    ``fee_cap`` limits the total fee; ``fee_days_cap`` limits how many
    cancelled days are charged (for example a 90-day notice equivalent).
    """

    right: CancellationRight
    fixed_fee: Decimal = Decimal(0)
    fee_per_remaining_day: Decimal = Decimal(0)
    fee_cap: Decimal | None = None
    fee_days_cap: int | None = None

    def __post_init__(self):
        if not isinstance(self.right, CancellationRight):
            raise ForwardValidationError("Expected a cancellation right")
        for name in ("fixed_fee", "fee_per_remaining_day", "fee_cap"):
            if getattr(self, name) is None:
                continue
            value = _exact_decimal(getattr(self, name), name)
            if value < 0:
                raise ForwardValidationError(f"{name} cannot be negative")
            object.__setattr__(self, name, value)
        if self.fee_days_cap is not None and (type(self.fee_days_cap) is not int or self.fee_days_cap < 0):
            raise ForwardValidationError("fee_days_cap must be a non-negative whole number")


@dataclass(frozen=True, slots=True)
class ServiceStatement:
    label: str
    reservation: Money
    utilisation: Money
    minimum_shortfall: Money
    availability_credit: Money
    notes: tuple[str, ...]

    @property
    def total(self) -> Money:
        amount = (self.reservation.amount + self.utilisation.amount + self.minimum_shortfall.amount
                  - self.availability_credit.amount)
        return _money(amount, self.reservation.currency)


@dataclass(frozen=True, slots=True, kw_only=True)
class ServiceCommitment:
    """A forward service commitment over ``[commencement, completion)``."""

    dedicated_family: ClassVar[str] = "services"

    service_id: str
    provider: str
    customer: str
    location: str
    commencement: date
    completion: date
    reserved_capacity: QuantityAmount | FlowRate
    charges: ServiceCharges
    scheduled: QuantitySchedule | None = None
    minimum_utilisation: QuantityAmount | None = None
    availability: AvailabilityTerms | None = None
    cancellation: CancellationTerms | None = None
    instrument_reference: str | None = None
    commodity_contract_reference: str | None = None

    def __post_init__(self):
        for name in ("service_id", "provider", "customer", "location"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        if self.provider == self.customer:
            raise ForwardValidationError("The provider and customer must differ")
        if not isinstance(self.commencement, date) or not isinstance(self.completion, date) \
                or self.completion <= self.commencement:
            raise ForwardValidationError("A service needs a completion date after its commencement")
        if not isinstance(self.reserved_capacity, (QuantityAmount, FlowRate)) or self.reserved_capacity.magnitude <= 0:
            raise ForwardValidationError("Reserved capacity is a positive amount or rate")
        if not isinstance(self.charges, ServiceCharges):
            raise ForwardValidationError("Expected service charges")
        if self.scheduled is not None:
            if not isinstance(self.scheduled, QuantitySchedule):
                raise ForwardValidationError("Expected a utilisation schedule")
            entries = self.scheduled.entries
            if entries[0].start < self.commencement or entries[-1].end > self.completion:
                raise ForwardValidationError("Scheduled utilisation must fall within the service period")
        if self.minimum_utilisation is not None:
            if not isinstance(self.minimum_utilisation, QuantityAmount) or self.minimum_utilisation.magnitude <= 0:
                raise ForwardValidationError("A minimum utilisation is a positive QuantityAmount")
            if not self.charges.utilisation_unit:
                raise ForwardValidationError("A minimum utilisation needs a utilisation unit to bill any shortfall")
        for name, kind in (("availability", AvailabilityTerms), ("cancellation", CancellationTerms)):
            if getattr(self, name) is not None and not isinstance(getattr(self, name), kind):
                raise ForwardValidationError(f"Expected {kind.__name__}")
        for name in ("instrument_reference", "commodity_contract_reference"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))

    # ------------------------------------------------------------------ status and cancellation

    def cancellation_outcome(self, notices: Iterable[CancellationNotice], *, as_of: datetime) -> CancellationOutcome:
        if self.cancellation is None:
            raise ForwardValidationError("The service has no cancellation provision")
        return resolve_cancellation(self.cancellation.right, notices, as_of=as_of)

    def status_on(self, day: date, *, cancellation: CancellationOutcome | None = None) -> ServiceStatus:
        if cancellation is not None and cancellation.status is RightStatus.EXERCISED \
                and day >= cancellation.notice.effective_at.date():
            return ServiceStatus.CANCELLED
        if day < self.commencement:
            return ServiceStatus.NOT_COMMENCED
        return ServiceStatus.ACTIVE if day < self.completion else ServiceStatus.COMPLETED

    def cancellation_fee(self, outcome: CancellationOutcome) -> Money | None:
        """The agreed fee for an exercised cancellation: fixed plus a rate per service day cancelled."""
        if self.cancellation is None or outcome.status not in (RightStatus.EXERCISED, RightStatus.PARTIALLY_EXERCISED):
            return None
        effective = max(outcome.notice.effective_at.date(), self.commencement)
        days = max((self.completion - effective).days, 0)
        terms = self.cancellation
        if terms.fee_days_cap is not None:
            days = min(days, terms.fee_days_cap)
        fee = terms.fixed_fee + terms.fee_per_remaining_day * days
        if terms.fee_cap is not None:
            fee = min(fee, terms.fee_cap)
        return _money(fee, self.charges.currency)

    # ------------------------------------------------------------------ utilisation and billing

    def utilisation_problem(self, used: QuantityAmount | FlowRate) -> str | None:
        """Whether a supplied utilisation (an amount or a rate, like the capacity) exceeds the reservation."""
        capacity = self.reserved_capacity
        if type(used) is not type(capacity):
            raise ForwardValidationError("Compare utilisation in the same form as the reserved capacity")
        if isinstance(capacity, FlowRate):
            over = used.over_hours(1).to(capacity.volume_unit).exact > capacity.over_hours(1).exact
        else:
            over = used.to(capacity.unit).exact > capacity.exact
        return f"utilisation {used.magnitude} {used.unit} exceeds the reserved capacity" if over else None

    def scheduled_for(self, day: date) -> QuantityAmount | None:
        if self.scheduled is None:
            return None
        entry = next((e for e in self.scheduled.entries if e.covers(day)), None)
        return None if entry is None else entry.amount

    def statement(self, label: str, *, utilised: QuantityAmount, available_fraction=1) -> ServiceStatement:
        """Charges for one billing period from supplied utilisation and availability."""
        charges, currency = self.charges, self.charges.currency
        available = fraction(available_fraction, "available fraction")
        reservation = charges.reservation_fee + charges.capacity_rate * self.reserved_capacity.magnitude
        notes = []
        used = Decimal(0)
        if charges.utilisation_unit:
            used = utilised.to(charges.utilisation_unit).magnitude
        utilisation = charges.unit_charge * used
        shortfall = Decimal(0)
        if self.minimum_utilisation is not None:
            minimum = self.minimum_utilisation.to(charges.utilisation_unit).magnitude
            if self.availability is not None and self.availability.scale_minimum:
                minimum *= available
            if used < minimum:
                rate = charges.unit_charge if charges.deficiency_rate is None else charges.deficiency_rate
                shortfall = (minimum - used) * rate
                notes.append(f"utilisation {used} is below the minimum {minimum}")
        credit = Decimal(0)
        terms = self.availability
        if terms is not None and available < 1:
            if available < terms.minimum_availability:
                notes.append(f"availability {available} is below the required {terms.minimum_availability}")
            if terms.abate_reservation:
                floor = terms.minimum_availability if terms.abate_below_minimum_only else Decimal(1)
                credit = reservation * max(floor - available, Decimal(0))
        return ServiceStatement(_text(label, "label"), _money(reservation, currency), _money(utilisation, currency),
                                _money(shortfall, currency), _money(credit, currency), tuple(notes))

