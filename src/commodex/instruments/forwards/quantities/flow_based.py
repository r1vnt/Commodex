"""Flow-based quantities: integrating a delivery rate over qualifying time.

``Q_total = q_flow * dt`` for a constant rate and ``sum(q_i * dt_i)`` for an
irregular profile. Durations come from the calendar layer: a
:class:`~commodex.core.calendar.physical.common.DeliverySchedule` lists only
the qualifying delivery intervals (hours in a peak product, gas days, ...),
so a 10 MW forward is integrated over its actual delivery hours, including
daylight-saving days, and never treated as a quantity of "10 MW".
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from ....core.calendar.physical.common import DeliveryInterval, DeliverySchedule
from ....core.calendar.types import TimeInterval
from ..exceptions import ForwardValidationError
from .fixed import FlowRate, QuantityAmount

__all__ = [
    "FlowSegment",
    "IntervalQuantity",
    "constant_flow_total",
    "delivery_duration",
    "interval_deliveries",
    "irregular_flow_total",
    "qualifying_hours",
]


def delivery_duration(over) -> timedelta:
    """Exact qualifying duration of a timedelta, interval, delivery interval or delivery schedule."""
    if isinstance(over, timedelta):
        if over < timedelta():
            raise ForwardValidationError("A delivery duration cannot be negative")
        return over
    if isinstance(over, TimeInterval):
        return over.end.value - over.start.value
    if isinstance(over, DeliveryInterval):
        return over.duration
    if isinstance(over, DeliverySchedule):
        return sum((interval.duration for interval in over.intervals), timedelta())
    raise ForwardValidationError(
        "Expected a timedelta, TimeInterval, DeliveryInterval or DeliverySchedule as the delivery duration")


def qualifying_hours(over):
    """Qualifying delivery hours, e.g. 8,760 for a non-leap baseload year."""
    return FlowRate(1, "MW").over(delivery_duration(over)).magnitude


def constant_flow_total(rate: FlowRate, over) -> QuantityAmount:
    """``q_flow * dt``: the total delivered at a constant ``rate`` over the qualifying duration."""
    if isinstance(rate, QuantityAmount):
        raise ForwardValidationError(
            "This is an absolute quantity, not a rate: allocate it instead of integrating it")
    if not isinstance(rate, FlowRate):
        raise ForwardValidationError("Expected a FlowRate")
    return rate.over(delivery_duration(over))


@dataclass(frozen=True, slots=True)
class FlowSegment:
    """A constant rate over one interval of an irregular flow profile."""

    rate: FlowRate
    interval: TimeInterval

    def __post_init__(self):
        if not isinstance(self.rate, FlowRate):
            raise ForwardValidationError("A flow segment's rate must be a FlowRate")
        if not isinstance(self.interval, TimeInterval):
            raise ForwardValidationError("A flow segment's interval must be a TimeInterval")

    @property
    def amount(self) -> QuantityAmount:
        return self.rate.over(delivery_duration(self.interval))


def irregular_flow_total(segments: Iterable[FlowSegment]) -> QuantityAmount:
    """``sum(q_i * dt_i)`` over non-overlapping segments delivering the same unit."""
    segments = sorted(segments, key=lambda s: s.interval.start.value)
    if not segments:
        raise ForwardValidationError("An irregular flow needs at least one segment")
    unit = segments[0].rate.volume_unit
    total = QuantityAmount.zero(unit)
    previous_end = None
    for segment in segments:
        if segment.rate.volume_unit != unit:
            raise ForwardValidationError(
                f"Segments deliver different units ({unit}, {segment.rate.volume_unit}): convert first")
        if previous_end is not None and segment.interval.start.value < previous_end:
            raise ForwardValidationError("Flow segments overlap")
        previous_end = segment.interval.end.value
        total = total + segment.amount
    return total


@dataclass(frozen=True, slots=True)
class IntervalQuantity:
    """The absolute amount delivered in one interval, with the rate it was delivered at if constant."""

    interval: TimeInterval
    amount: QuantityAmount
    delivery_date: date | None = None
    rate: FlowRate | None = None

    def __post_init__(self):
        if not isinstance(self.interval, TimeInterval):
            raise ForwardValidationError("interval must be a TimeInterval")
        if not isinstance(self.amount, QuantityAmount):
            raise ForwardValidationError("amount must be a QuantityAmount")

    @property
    def duration(self) -> timedelta:
        return delivery_duration(self.interval)

    def implied_rate(self, per: str = "hour") -> FlowRate:
        """The constant rate that delivers this interval's amount over its duration."""
        return FlowRate.implied(self.amount, self.duration, per=per)


def interval_deliveries(rate: FlowRate, schedule: DeliverySchedule) -> tuple[IntervalQuantity, ...]:
    """The amount a constant ``rate`` delivers in each qualifying interval of ``schedule``."""
    if not isinstance(schedule, DeliverySchedule):
        raise ForwardValidationError("Expected a DeliverySchedule")
    if not isinstance(rate, FlowRate):
        raise ForwardValidationError("Expected a FlowRate")
    return tuple(
        IntervalQuantity(interval.interval, rate.over(interval.duration), interval.delivery_date, rate)
        for interval in schedule.intervals
    )
