"""Shaped power and gas delivery: which intervals qualify, and the rate in each.

Two independent choices make a shaped quantity:

* the **shape** selects qualifying intervals (baseload, peak, off-peak,
  weekdays, weekends, business days, or a custom load product). Peak and
  off-peak are always a market-specific :func:`load_product` supplied by the
  caller; this module has no built-in peak hours.
* the **rate source** gives the rate in each interval: a constant rate,
  dated :class:`RateSegment` records (monthly or seasonal shapes,
  time-varying capacity), an hour-of-day shape, or a custom callable such as
  a nominated profile.

Interval resolution (hourly, half-hourly, quarter-hourly) comes from the
schedule. :class:`Interruption` windows cap or stop the rate, and the
curtailed amount is kept so the contracted and delivered shapes both remain
visible.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum
from fractions import Fraction
from zoneinfo import ZoneInfo

from ....core.calendar.physical.common import (
    DeliveryInterval,
    DeliverySchedule,
    build_delivery_schedule,
)
from ....core.calendar.physical.power_delivery import (
    load_product,
    offpeak_complement,
    with_load_product,
)
from ....core.calendar.types import TimeInterval
from ..exceptions import ForwardValidationError
from .fixed import FlowRate, QuantityAmount
from .flow_based import IntervalQuantity

__all__ = [
    "DeliveryShape",
    "Interruption",
    "RateSegment",
    "ShapedDelivery",
    "hour_of_day_shape",
    "monthly_rate_segments",
    "seasonal_rate_segments",
    "shape_convention",
    "shaped_delivery",
    "shaped_schedule",
]

_ALL_DAYS = (0, 1, 2, 3, 4, 5, 6)
_MICRO = timedelta(microseconds=1)


class DeliveryShape(str, Enum):
    BASELOAD = "baseload"
    PEAK = "peak"
    OFF_PEAK = "off_peak"
    WEEKDAY = "weekday"
    WEEKEND = "weekend"
    BUSINESS_DAY = "business_day"
    CUSTOM = "custom"


def shape_convention(convention, shape, *, peak_product=None, calendar_id=None, product=None,
                     weekdays=(0, 1, 2, 3, 4), weekend_days=(5, 6)):
    """``convention`` restricted to the intervals of ``shape``.

    ``peak_product`` (a market's own peak definition) is required for PEAK and
    OFF_PEAK, ``calendar_id`` for BUSINESS_DAY, and ``product`` for CUSTOM.
    Weekday and weekend day sets are configurable because markets differ.
    """
    shape = DeliveryShape(shape)
    base_id = convention.profile.profile_id if hasattr(convention.profile, "profile_id") else "SHAPE"
    if shape is DeliveryShape.BASELOAD:
        return with_load_product(convention, load_product(f"{base_id}.BASELOAD", kind="baseload",
                                                          weekdays=_ALL_DAYS))
    if shape in (DeliveryShape.PEAK, DeliveryShape.OFF_PEAK):
        if peak_product is None:
            raise ForwardValidationError(
                "Peak and off-peak need the market's own peak product: there is no universal peak window")
        if shape is DeliveryShape.PEAK:
            return with_load_product(convention, peak_product)
        return offpeak_complement(convention, peak_product)
    if shape is DeliveryShape.WEEKDAY:
        return with_load_product(convention, load_product(f"{base_id}.WEEKDAY", kind="weekday",
                                                          weekdays=tuple(weekdays)))
    if shape is DeliveryShape.WEEKEND:
        return with_load_product(convention, load_product(f"{base_id}.WEEKEND", kind="weekend",
                                                          weekdays=tuple(weekend_days)))
    if shape is DeliveryShape.BUSINESS_DAY:
        if not calendar_id:
            raise ForwardValidationError("Business-day delivery needs the id of a business-day calendar")
        return with_load_product(convention, load_product(f"{base_id}.BUSINESS", kind="baseload",
                                                          weekdays=_ALL_DAYS, eligibility="business",
                                                          calendar_id=calendar_id))
    if product is None:
        raise ForwardValidationError("A custom shape needs a load product")
    return with_load_product(convention, product)


def shaped_schedule(period, convention, shape, *, context, resolution=None, **shape_options) -> DeliverySchedule:
    """The qualifying delivery intervals of ``period`` under ``shape``.

    ``resolution`` gives hourly (1 h) or sub-hourly (30 or 15 min) intervals;
    it defaults to the convention's resolution.
    """
    shaped = shape_convention(convention, shape, **shape_options)
    return build_delivery_schedule(period, shaped, context=context, resolution=resolution)


@dataclass(frozen=True, slots=True)
class RateSegment:
    """A rate applying over ``interval``: one block of a monthly, seasonal or capacity shape."""

    interval: TimeInterval
    rate: FlowRate
    label: str = ""

    def __post_init__(self):
        if not isinstance(self.interval, TimeInterval):
            raise ForwardValidationError("A rate segment needs a TimeInterval")
        if not isinstance(self.rate, FlowRate):
            raise ForwardValidationError("A rate segment needs a FlowRate")

    @classmethod
    def for_dates(cls, start: date, end: date, rate: FlowRate, *, timezone: str = "UTC",
                  label: str = "") -> RateSegment:
        """A segment from local midnight of ``start`` up to local midnight of ``end`` (exclusive)."""
        if end <= start:
            raise ForwardValidationError("A rate segment must end after it starts")
        zone = ZoneInfo(timezone)
        return cls(TimeInterval(datetime.combine(start, datetime.min.time(), zone),
                                datetime.combine(end, datetime.min.time(), zone)), rate, label)


def monthly_rate_segments(year: int, rates: Mapping[int, FlowRate], *, timezone: str = "UTC") -> tuple[RateSegment, ...]:
    """One segment per calendar month listed in ``rates`` (month number -> rate)."""
    segments = []
    for month in sorted(rates):
        if not 1 <= month <= 12:
            raise ForwardValidationError(f"Invalid month {month}")
        end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
        segments.append(RateSegment.for_dates(date(year, month, 1), end, rates[month], timezone=timezone,
                                              label=f"{year:04d}-{month:02d}"))
    return tuple(segments)


def seasonal_rate_segments(seasons: Sequence[tuple[str, date, date, FlowRate]], *,
                           timezone: str = "UTC") -> tuple[RateSegment, ...]:
    """Segments for contract seasons given as ``(label, start, end_exclusive, rate)``."""
    return tuple(RateSegment.for_dates(start, end, rate, timezone=timezone, label=label)
                 for label, start, end, rate in seasons)


def hour_of_day_shape(rates: Mapping[int, FlowRate], *, default: FlowRate | None = None) -> Callable:
    """A rate source keyed by local hour of day (0-23), for hourly load shapes."""
    rates = dict(rates)
    if any(not 0 <= hour <= 23 for hour in rates):
        raise ForwardValidationError("Hours of day must be 0-23")

    def rate_for(interval: DeliveryInterval):
        rate = rates.get(interval.local_start.naive.hour, default)
        if rate is None:
            raise ForwardValidationError(f"No rate for local hour {interval.local_start.naive.hour}")
        return rate

    return rate_for


@dataclass(frozen=True, slots=True)
class Interruption:
    """A window where delivery stops (``capacity=None``) or is capped at ``capacity``."""

    interval: TimeInterval
    capacity: FlowRate | None = None
    reason: str = ""

    def __post_init__(self):
        if not isinstance(self.interval, TimeInterval):
            raise ForwardValidationError("An interruption needs a TimeInterval")
        if self.capacity is not None and not isinstance(self.capacity, FlowRate):
            raise ForwardValidationError("An interruption's capacity must be a FlowRate")


@dataclass(frozen=True, slots=True)
class ShapedDelivery:
    """Per-interval delivered amounts, with what was contracted and what was curtailed."""

    intervals: tuple[IntervalQuantity, ...]
    contracted: tuple[IntervalQuantity, ...]
    unit: str

    @property
    def total(self) -> QuantityAmount:
        return _sum((i.amount for i in self.intervals), self.unit)

    @property
    def contracted_total(self) -> QuantityAmount:
        return _sum((i.amount for i in self.contracted), self.unit)

    @property
    def curtailed_total(self) -> QuantityAmount:
        return self.contracted_total - self.total

    def by_day(self) -> dict[date, QuantityAmount]:
        return _group(self.intervals, lambda i: i.delivery_date, self.unit)

    def by_month(self) -> dict[str, QuantityAmount]:
        return _group(self.intervals, lambda i: f"{i.delivery_date:%Y-%m}", self.unit)


def _sum(amounts: Iterable[QuantityAmount], unit: str) -> QuantityAmount:
    total = QuantityAmount.zero(unit)
    for amount in amounts:
        total = total + amount
    return total


def _group(intervals, key, unit):
    grouped: dict = {}
    for item in intervals:
        k = key(item)
        grouped[k] = grouped.get(k, QuantityAmount.zero(unit)) + item.amount
    return grouped


def _overlap(a: TimeInterval, b: TimeInterval) -> timedelta:
    start = max(a.start.value, b.start.value)
    end = min(a.end.value, b.end.value)
    return max(end - start, timedelta())


def _from_segments(interval: DeliveryInterval, segments, uncovered):
    """Exact piecewise integration of dated rate segments over one interval."""
    amount, covered, rates = None, timedelta(), set()
    for segment in segments:
        overlap = _overlap(interval.interval, segment.interval)
        if overlap:
            part = segment.rate.over(overlap)
            amount = part if amount is None else amount + part
            covered += overlap
            rates.add(segment.rate)
    if covered < interval.duration and uncovered == "raise":
        raise ForwardValidationError(f"No rate covers part of the interval starting {interval.interval.start.value}")
    rate = next(iter(rates)) if len(rates) == 1 and covered == interval.duration else None
    return amount, rate


def shaped_delivery(schedule: DeliverySchedule, rates, *, interruptions: Iterable[Interruption] = (),
                    uncovered: str = "raise") -> ShapedDelivery:
    """Integrate ``rates`` over each qualifying interval of ``schedule``.

    ``rates`` is a constant :class:`FlowRate`, a sequence of non-overlapping
    :class:`RateSegment` records, or a callable ``rate_for(DeliveryInterval)``.
    Interval parts no segment covers raise unless ``uncovered="zero"``.
    """
    if not isinstance(schedule, DeliverySchedule):
        raise ForwardValidationError("Expected a DeliverySchedule")
    if uncovered not in ("raise", "zero"):
        raise ForwardValidationError("uncovered must be 'raise' or 'zero'")
    if isinstance(rates, QuantityAmount):
        raise ForwardValidationError(
            "An absolute quantity is not a rate: use allocate_over_schedule to spread a total")
    segments = None
    if isinstance(rates, FlowRate):
        def rate_for(_interval):
            return rates
    elif callable(rates):
        rate_for = rates
    else:
        segments = tuple(rates)
        if not all(isinstance(s, RateSegment) for s in segments):
            raise ForwardValidationError("Expected a FlowRate, RateSegment records or a rate callable")
        ordered = sorted(segments, key=lambda s: s.interval.start.value)
        if any(b.interval.start.value < a.interval.end.value for a, b in itertools.pairwise(ordered)):
            raise ForwardValidationError("Rate segments overlap")
        if len({s.rate.volume_unit for s in segments}) > 1:
            raise ForwardValidationError("Rate segments deliver different units")
    interruptions = tuple(interruptions)
    contracted, delivered, unit = [], [], None
    for interval in schedule.intervals:
        if segments is not None:
            amount, rate = _from_segments(interval, segments, uncovered)
            if amount is None:
                continue
        else:
            rate = rate_for(interval)
            if not isinstance(rate, FlowRate):
                raise ForwardValidationError("A rate source must return a FlowRate")
            amount = rate.over(interval.duration)
        unit = unit or amount.unit
        if amount.unit != unit:
            raise ForwardValidationError("The rate source delivers different units across intervals")
        contracted.append(IntervalQuantity(interval.interval, amount, interval.delivery_date, rate))
        actual = _curtail(interval, amount, rate, interruptions)
        delivered.append(IntervalQuantity(interval.interval, actual, interval.delivery_date,
                                          rate if actual == amount else None))
    if unit is None:
        raise ForwardValidationError("No qualifying intervals received a rate")
    return ShapedDelivery(tuple(delivered), tuple(contracted), unit)


def _curtail(interval: DeliveryInterval, amount: QuantityAmount, rate, interruptions) -> QuantityAmount:
    lost = QuantityAmount.zero(amount.unit)
    duration = interval.duration
    for interruption in interruptions:
        overlap = _overlap(interval.interval, interruption.interval)
        if not overlap:
            continue
        if rate is not None:
            scheduled = rate.over(overlap)
        else:
            scheduled = amount.scaled(Fraction(overlap // _MICRO, duration // _MICRO))
        allowed = QuantityAmount.zero(amount.unit)
        if interruption.capacity is not None:
            if interruption.capacity.volume_unit != amount.unit:
                raise ForwardValidationError("Interruption capacity must deliver the shape's unit")
            allowed = interruption.capacity.over(overlap)
        if scheduled.magnitude > allowed.magnitude:
            lost = lost + (scheduled - allowed)
    result = amount - lost
    if result.magnitude < 0:
        raise ForwardValidationError("Interruption windows overlap within one interval")
    return result

