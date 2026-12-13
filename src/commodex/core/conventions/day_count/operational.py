"""Operational days and countable laytime, without rates or liability rules.

Supply dated facility availability or a resolved Calendar schedule. Sunday
and holiday exclusions apply to the assigned operational date. Interruptions
are absolute half-open intervals, so DST and overlapping reports do not
distort the elapsed time.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, time, timedelta
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from ...calendar.business_days import is_holiday
from ...calendar.delivery_periods import DeliverySchedule as CalendarSchedule
from ...calendar.periods.types import PricingPeriod
from ...calendar.physical.common import DeliverySchedule as PhysicalSchedule
from ...calendar.types import IntervalSet, TimeInterval
from .flow import FlowExposure, FlowInterval, _decimal, flow_exposure, flow_from_schedule


__all__ = [
    "OperationalBasis",
    "PartialDayPolicy",
    "OperationalPolicy",
    "OperationalDay",
    "OperationalExposure",
    "operational_from_schedule",
    "operational_exposure",
    "count_operational_days",
    "laytime_exposure",
]


class OperationalBasis(StrEnum):
    PORT_WORKING = "port_working"
    WAREHOUSE = "warehouse"
    TERMINAL = "terminal"
    INSPECTION = "inspection"
    LOADING = "loading"
    DISCHARGE = "discharge"
    WEATHER_WORKING = "weather_working"
    PRODUCTION = "production"
    BANKING = "banking"
    LAYTIME = "laytime"


class PartialDayPolicy(StrEnum):
    PRORATE = "prorate"
    INCLUDE = "include"
    EXCLUDE = "exclude"


@dataclass(frozen=True, slots=True)
class OperationalPolicy:
    """Contractual filters applied after the underlying schedule is resolved.

    By default a full day is the sum of its scheduled shifts. Set standard_day
    for a fixed reference duration, e.g. a 24-hour laytime equivalent. Proration
    against a fixed duration can exceed one on a long day.
    """

    include_sundays: bool = True
    include_holidays: bool = True
    exclude_weather: bool = True
    partial_days: PartialDayPolicy = PartialDayPolicy.PRORATE
    standard_day: timedelta | None = None

    def __post_init__(self):
        for name in ("include_sundays", "include_holidays", "exclude_weather"):
            if type(getattr(self, name)) is not bool:
                raise TypeError(f"{name} must be boolean")
        object.__setattr__(self, "partial_days", PartialDayPolicy(self.partial_days))
        if self.standard_day is not None and (
            not isinstance(self.standard_day, timedelta) or self.standard_day <= timedelta()
        ):
            raise ValueError("standard_day must be a positive timedelta")


@dataclass(frozen=True, slots=True)
class OperationalDay:
    """One assigned date, including dates reduced to zero by exclusions."""

    label: date
    scheduled_duration: timedelta
    eligible_intervals: tuple[TimeInterval, ...]
    day_fraction: Fraction

    @property
    def eligible_duration(self) -> timedelta:
        return sum((iv.duration for iv in self.eligible_intervals), timedelta())


@dataclass(frozen=True, slots=True)
class OperationalExposure:
    basis: OperationalBasis
    policy: OperationalPolicy
    days: tuple[OperationalDay, ...]

    @property
    def operating_dates(self) -> tuple[date, ...]:
        return tuple(day.label for day in self.days if day.eligible_intervals)

    @property
    def operational_days(self) -> Decimal:
        return _decimal(sum((day.day_fraction for day in self.days), Fraction()))

    @property
    def eligible_duration(self) -> timedelta:
        return sum((day.eligible_duration for day in self.days), timedelta())

    @property
    def operating_hours(self) -> Decimal:
        return Decimal(self.eligible_duration // timedelta.resolution) / 3_600_000_000


def _interruptions(values: Iterable[TimeInterval]) -> IntervalSet:
    intervals = tuple(values)
    if any(not isinstance(iv, TimeInterval) or iv.is_empty() for iv in intervals):
        raise ValueError("Interruptions must be nonempty TimeIntervals")
    return IntervalSet(intervals)


def operational_from_schedule(
    schedule: FlowExposure | CalendarSchedule | PhysicalSchedule | PricingPeriod,
    *,
    basis: OperationalBasis | str,
    policy: OperationalPolicy = OperationalPolicy(),
    holidays: Iterable[date] | None = None,
    interruptions: Iterable[TimeInterval] = (),
    weather_interruptions: Iterable[TimeInterval] = (),
    window: TimeInterval | None = None,
) -> OperationalExposure:
    """Measure scheduled shifts after contract exclusions and supplied interruptions.

    Provide the full schedule plus window for a partial first or last day.
    INCLUDE and EXCLUDE affect day credits only, never elapsed operating hours.
    Holiday exclusions require explicit holiday dates (an empty set is valid).
    """
    kind = OperationalBasis(basis)
    if not isinstance(policy, OperationalPolicy):
        raise TypeError("Expected OperationalPolicy")
    if window is not None and not isinstance(window, TimeInterval):
        raise TypeError("window must be a TimeInterval")
    if holidays is None and not policy.include_holidays:
        raise ValueError("Supply holidays when excluding holidays")
    holiday_dates = frozenset(() if holidays is None else holidays)
    if any(type(d) is not date for d in holiday_dates):
        raise TypeError("Holidays must be civil dates")
    unavailable = _interruptions(interruptions)
    weather = _interruptions(weather_interruptions)
    if policy.exclude_weather:
        unavailable = unavailable.union(weather)

    if isinstance(schedule, FlowExposure):
        records = schedule.periods
    elif isinstance(schedule, PhysicalSchedule):
        records = tuple(FlowInterval(s.delivery_date, s.interval) for s in schedule.intervals)
    else:
        records = flow_from_schedule(schedule, convention="custom").periods

    by_date: dict[date, list[TimeInterval]] = {}
    for record in records:
        by_date.setdefault(record.delivery_date, []).append(record.interval)

    days = []
    for label, intervals in sorted(by_date.items()):
        shifts = IntervalSet(intervals)
        scheduled = shifts.total_duration()
        if (not policy.include_sundays and label.weekday() == 6) or (
            not policy.include_holidays and label in holiday_dates
        ):
            active = IntervalSet()
        else:
            active = shifts if window is None else shifts.intersection(window)
            active = active.difference(unavailable)
        duration = active.total_duration()
        reference = policy.standard_day or scheduled
        if policy.partial_days == PartialDayPolicy.INCLUDE:
            credit = Fraction(int(bool(duration)))
        elif policy.partial_days == PartialDayPolicy.EXCLUDE:
            credit = Fraction(int(duration >= reference))
        else:
            credit = Fraction(duration // timedelta.resolution, reference // timedelta.resolution)
        days.append(OperationalDay(label, scheduled, active.intervals, credit))
    return OperationalExposure(kind, policy, tuple(days))


def operational_exposure(
    start: date,
    end: date,
    *,
    basis: OperationalBasis | str,
    calendar=None,
    permitted_dates: Iterable[date] | None = None,
    timezone: str = "UTC",
    day_start: time = time(),
    policy: OperationalPolicy = OperationalPolicy(),
    holidays: Iterable[date] | None = None,
    interruptions: Iterable[TimeInterval] = (),
    weather_interruptions: Iterable[TimeInterval] = (),
    window: TimeInterval | None = None,
) -> OperationalExposure:
    """Measure whole local operating days in [start, end), then apply policy.

    Use a facility/banking calendar or explicit permitted dates. Laytime and
    weather working days can start from all calendar days. For split shifts
    use operational_from_schedule instead.
    """
    kind = OperationalBasis(basis)
    if calendar is not None:
        convention = "business"
    elif permitted_dates is not None:
        convention = "contract"
    elif kind in (OperationalBasis.LAYTIME, OperationalBasis.WEATHER_WORKING):
        convention = "calendar"
    else:
        raise ValueError(f"{kind} requires a calendar or permitted_dates")
    schedule = flow_exposure(
        start, end, convention=convention, calendar=calendar,
        permitted_dates=permitted_dates, timezone=timezone, day_start=day_start,
    )
    if holidays is None and calendar is not None and not policy.include_holidays:
        holidays = (d for d in schedule.delivery_dates if is_holiday(d, calendar))
    return operational_from_schedule(
        schedule, basis=kind, policy=policy, holidays=holidays, window=window,
        interruptions=interruptions, weather_interruptions=weather_interruptions,
    )


def count_operational_days(start: date, end: date, **options) -> Decimal:
    """Count credited operational days with the selected partial-day policy."""
    return operational_exposure(start, end, **options).operational_days


def laytime_exposure(start: date, end: date, **options) -> OperationalExposure:
    """Apply supplied counting terms only. No allowed-time or liability inference."""
    return operational_exposure(start, end, basis=OperationalBasis.LAYTIME, **options)
