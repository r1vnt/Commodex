"""Allocating a parent contractual quantity across months, days, intervals, cargoes and more.

Every allocation conserves the parent total exactly: shares are computed as
exact fractions and, when a rounding quantum (whole barrels, 0.001 MWh) is
given, the units lost to rounding are handed out by largest remainder. Only
an explicit :class:`QuantityConversion` changes the total, and it records
what it did.

Allocation always works on absolute amounts. Spreading 87,600 MWh over
8,760 hours gives 10 MWh per hour, and :meth:`AllocatedShare.implied_rate`
reports the 10 MW that implies; passing a rate (10 MW) as the thing to
allocate is rejected, because a rate is not divided between intervals.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
from enum import Enum
from fractions import Fraction

from ....core.calendar.physical.common import DeliverySchedule
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .fixed import FlowRate, QuantityAmount

__all__ = [
    "AllocatedShare",
    "AllocationDimension",
    "QuantityAllocation",
    "QuantityConversion",
    "allocate",
    "allocate_explicit",
    "allocate_over_schedule",
]

_MICRO = timedelta(microseconds=1)


class AllocationDimension(str, Enum):
    MONTH = "month"
    DAY = "day"
    INTERVAL = "interval"
    CARGO = "cargo"
    LOCATION = "location"
    GRADE = "grade"
    LEG = "leg"
    COUNTERPARTY = "counterparty"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True)
class AllocatedShare:
    key: str
    amount: QuantityAmount
    weight: Fraction
    duration: timedelta | None = None

    def implied_rate(self, per: str = "hour") -> FlowRate:
        """The constant rate delivering this share over its duration (time-based shares only)."""
        if self.duration is None:
            raise ForwardValidationError(f"Share {self.key} has no delivery duration")
        return FlowRate.implied(self.amount, self.duration, per=per)


@dataclass(frozen=True, slots=True)
class QuantityConversion:
    """An explicit contractual conversion, e.g. 7.33 bbl per tonne."""

    from_unit: str
    to_unit: str
    factor: Decimal
    reference: str = ""

    def __post_init__(self):
        object.__setattr__(self, "factor", _exact_decimal(self.factor, "factor"))
        if self.factor <= 0:
            raise ForwardValidationError("A conversion factor must be positive")

    def apply(self, amount: QuantityAmount) -> QuantityAmount:
        if amount.unit != self.from_unit:
            raise ForwardValidationError(f"The conversion applies to {self.from_unit}, not {amount.unit}")
        return QuantityAmount.from_fraction(amount.exact * Fraction(self.factor), self.to_unit)


@dataclass(frozen=True, slots=True)
class QuantityAllocation:
    parent: QuantityAmount
    dimension: AllocationDimension
    shares: tuple[AllocatedShare, ...]
    conversions: tuple[QuantityConversion, ...] = ()

    def __post_init__(self):
        total = QuantityAmount.zero(self.parent.unit)
        for share in self.shares:
            total = total + share.amount
        if total != self.parent:
            raise ForwardValidationError("Allocated shares must add up to the parent quantity")

    @property
    def total(self) -> QuantityAmount:
        return self.parent

    def keys(self) -> tuple[str, ...]:
        return tuple(s.key for s in self.shares)

    def share(self, key: str) -> AllocatedShare:
        for share in self.shares:
            if share.key == key:
                return share
        raise ForwardValidationError(f"No allocated share {key!r}")

    def amounts(self) -> dict[str, QuantityAmount]:
        return {s.key: s.amount for s in self.shares}

    def subdivide(self, key: str, weights: Mapping[str, object], *, dimension=AllocationDimension.CUSTOM,
                  quantum=None) -> QuantityAllocation:
        """Allocate one share further, e.g. a month's quantity across buyers."""
        return allocate(self.share(key).amount, weights, dimension=dimension, quantum=quantum)

    def convert(self, conversion: QuantityConversion) -> QuantityAllocation:
        """Convert every share and the parent with one explicit conversion."""
        shares = tuple(replace(s, amount=conversion.apply(s.amount)) for s in self.shares)
        return QuantityAllocation(conversion.apply(self.parent), self.dimension, shares,
                                  (*self.conversions, conversion))


def _require_amount(total) -> QuantityAmount:
    if isinstance(total, FlowRate):
        raise ForwardValidationError(
            f"{total.magnitude} {total.unit} is a delivery rate: integrate it over the delivery period "
            "(constant_flow_total) before allocating, or apply it to each interval unchanged")
    if not isinstance(total, QuantityAmount):
        raise ForwardValidationError("Expected a QuantityAmount to allocate")
    if total.magnitude < 0:
        raise ForwardValidationError("Cannot allocate a negative quantity")
    return total


def _weights(weights: Mapping[str, object]) -> dict[str, Fraction]:
    if not weights:
        raise ForwardValidationError("Allocation needs at least one weight")
    result = {}
    for key, weight in weights.items():
        key = _text(str(key), "allocation key")
        if isinstance(weight, QuantityAmount):
            weight = weight.exact
        elif isinstance(weight, timedelta):
            weight = Fraction(weight // _MICRO)
        elif not isinstance(weight, Fraction):
            weight = Fraction(_exact_decimal(weight, "weight"))
        if weight < 0:
            raise ForwardValidationError(f"Weight for {key} is negative")
        result[key] = weight
    if sum(result.values()) == 0:
        raise ForwardValidationError("Allocation weights add up to zero")
    return result


def allocate(total: QuantityAmount, weights: Mapping[str, object], *,
             dimension: AllocationDimension | str = AllocationDimension.CUSTOM, quantum=None,
             durations: Mapping[str, timedelta] | None = None) -> QuantityAllocation:
    """Split ``total`` in proportion to ``weights`` (numbers, quantities or durations).

    With ``quantum`` every share is a whole multiple of it and the total must
    be too; rounding remainders go to the largest fractional parts, ties to
    the earliest key.
    """
    total = _require_amount(total)
    weights = _weights(weights)
    dimension = AllocationDimension(dimension)
    weight_sum = sum(weights.values())
    exact = {k: total.exact * w / weight_sum for k, w in weights.items()}
    if quantum is not None:
        step = Fraction(_exact_decimal(quantum, "quantum"))
        if step <= 0:
            raise ForwardValidationError("The rounding quantum must be positive")
        units = total.exact / step
        if units.denominator != 1:
            raise ForwardValidationError(f"The total is not a whole number of {quantum} {total.unit} units")
        floors = {k: (v / step).numerator // (v / step).denominator for k, v in exact.items()}
        left = units.numerator - sum(floors.values())
        order = sorted(exact, key=lambda k: -((exact[k] / step) - floors[k]))
        for key in order[:left]:
            floors[key] += 1
        exact = {k: floors[k] * step for k in exact}
    durations = durations or {}
    shares = tuple(AllocatedShare(k, QuantityAmount.from_fraction(v, total.unit), weights[k] / weight_sum,
                                  durations.get(k)) for k, v in exact.items())
    return QuantityAllocation(total, dimension, shares)


def allocate_explicit(total: QuantityAmount, amounts: Mapping[str, QuantityAmount], *,
                      dimension: AllocationDimension | str = AllocationDimension.CUSTOM) -> QuantityAllocation:
    """A contractually stated split; it must add up to ``total`` exactly."""
    total = _require_amount(total)
    shares = []
    for key, amount in amounts.items():
        if not isinstance(amount, QuantityAmount) or amount.unit != total.unit or amount.magnitude < 0:
            raise ForwardValidationError(f"Share {key} must be a non-negative amount in {total.unit}")
        shares.append(AllocatedShare(_text(str(key), "allocation key"), amount,
                                     amount.exact / total.exact if total.exact else Fraction(0)))
    return QuantityAllocation(total, AllocationDimension(dimension), tuple(shares))


def allocate_over_schedule(total: QuantityAmount, schedule: DeliverySchedule, *, by: str = "interval",
                           quantum=None) -> QuantityAllocation:
    """Spread ``total`` over a delivery schedule in proportion to qualifying time.

    ``by`` is ``"interval"`` (keys are interval start times in ISO form),
    ``"day"`` (delivery dates) or ``"month"`` (``YYYY-MM``). Each share keeps
    its duration, so :meth:`AllocatedShare.implied_rate` gives the rate.
    """
    if not isinstance(schedule, DeliverySchedule):
        raise ForwardValidationError("Expected a DeliverySchedule")
    keyers = {
        "interval": (AllocationDimension.INTERVAL, lambda i: i.interval.start.value.isoformat()),
        "day": (AllocationDimension.DAY, lambda i: i.delivery_date.isoformat()),
        "month": (AllocationDimension.MONTH, lambda i: f"{i.delivery_date:%Y-%m}"),
    }
    if by not in keyers:
        raise ForwardValidationError("by must be 'interval', 'day' or 'month'")
    dimension, key_of = keyers[by]
    durations: dict[str, timedelta] = {}
    for interval in schedule.intervals:
        key = key_of(interval)
        durations[key] = durations.get(key, timedelta()) + interval.duration
    if not durations:
        raise ForwardValidationError("The schedule has no qualifying intervals")
    return allocate(total, durations, dimension=dimension, quantum=quantum, durations=durations)
