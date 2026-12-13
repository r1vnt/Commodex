"""Contractual flow labels, elapsed delivery time and explicit flow weights.

Date ranges are half-open. Flow amounts and dimensional conversion belong to
commodex.core.units.temporal. Pass FlowExposure as its schedule, selecting the
contract's flow basis explicitly. Weighted allocations use delivery_days=...
with the weighted_flow_days value, never an inferred time conversion.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, time, timedelta
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from itertools import pairwise

from ...calendar.business_days import business_date_range
from ...calendar.delivery_periods import DeliverySchedule as CalendarSchedule
from ...calendar.periods.profiles import operational_boundary, operational_day
from ...calendar.periods.types import PricingPeriod
from ...calendar.physical.common import DeliverySchedule
from ...calendar.timezones import local_day_bounds
from ...calendar.types import DateRange, TimeInterval


__all__ = [
    "FlowConvention",
    "FlowCountingMode",
    "FlowExposure",
    "FlowInterval",
    "flow_exposure",
    "flow_from_schedule",
]


class FlowConvention(StrEnum):
    CALENDAR = "calendar"
    BUSINESS = "business"
    CONTRACT = "contract"
    GAS = "gas"
    POWER = "power"
    PRODUCTION = "production"
    INJECTION = "injection"
    WITHDRAWAL = "withdrawal"
    PIPELINE = "pipeline"
    LOADING = "loading"
    DISCHARGE = "discharge"
    CUSTOM = "custom"


class FlowCountingMode(StrEnum):
    NOMINAL = "nominal"
    ELAPSED = "elapsed"
    WEIGHTED = "weighted"


_Number = int | float | Decimal | Fraction


def _nonnegative(value: _Number) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, Fraction)):
        raise TypeError("Flow weights and monthly periods must be numeric")
    if isinstance(value, float):
        value = Decimal(str(value))
    if isinstance(value, Decimal) and not value.is_finite():
        raise ValueError("Flow weights and monthly periods must be finite")
    if value < 0:
        raise ValueError("Flow weights and monthly periods cannot be negative")
    return Fraction(value)


def _decimal(value: Fraction) -> Decimal:
    return Decimal(value.numerator) / value.denominator


@dataclass(frozen=True, slots=True)
class FlowInterval:
    """One eligible operating window assigned to a contractual delivery date."""

    delivery_date: date
    interval: TimeInterval

    def __post_init__(self) -> None:
        if type(self.delivery_date) is not date:
            raise TypeError("Expected a civil delivery date")
        if not isinstance(self.interval, TimeInterval) or self.interval.is_empty():
            raise ValueError("Expected a nonempty TimeInterval")


@dataclass(frozen=True, slots=True, init=False)
class FlowExposure:
    """A Units-compatible schedule. A split day counts once at nominal rates.

    Supply either one weight per distinct day or one per original interval.
    Weights are contributions in flow days, not multipliers of elapsed time.
    Monthly periods must be explicitly authorised by the contract.
    """

    convention: FlowConvention
    periods: tuple[FlowInterval, ...]
    delivery_dates: tuple[date, ...]
    elapsed_duration: timedelta
    weighted_flow_days: Decimal | None
    charging_months: Decimal | None

    def __init__(
        self,
        periods: Iterable[FlowInterval],
        *,
        convention: FlowConvention | str = FlowConvention.CUSTOM,
        day_weights: Mapping[date, _Number] | None = None,
        interval_weights: Iterable[_Number] | None = None,
        charging_months: _Number | None = None,
    ):
        records = tuple(periods)
        if not all(isinstance(p, FlowInterval) for p in records):
            raise TypeError("Expected labelled FlowInterval records")
        if any(a.interval.end > b.interval.start for a, b in pairwise(records)):
            raise ValueError("Flow intervals must be ordered and non-overlapping")
        labels = tuple(sorted({p.delivery_date for p in records}))
        if day_weights is not None:
            if interval_weights is not None:
                raise ValueError("Choose either day_weights or interval_weights")
            if not isinstance(day_weights, Mapping) or set(day_weights) != set(labels):
                raise ValueError("Supply exactly one weight per eligible date")
            weights = tuple(day_weights[d] for d in labels)
        elif interval_weights is not None:
            weights = tuple(interval_weights)
            if len(weights) != len(records):
                raise ValueError("Supply exactly one weight per interval")
        else:
            weights = None
        weighted = None
        if weights is not None:
            weighted = _decimal(sum(map(_nonnegative, weights), Fraction()))
        months = None if charging_months is None else _decimal(_nonnegative(charging_months))
        duration = sum((p.interval.duration for p in records), timedelta())
        object.__setattr__(self, "convention", FlowConvention(convention))
        object.__setattr__(self, "periods", records)
        object.__setattr__(self, "delivery_dates", labels)
        object.__setattr__(self, "elapsed_duration", duration)
        object.__setattr__(self, "weighted_flow_days", weighted)
        object.__setattr__(self, "charging_months", months)

    @property
    def intervals(self) -> tuple[TimeInterval, ...]:
        return tuple(p.interval for p in self.periods)

    @property
    def delivery_days(self) -> int:
        return len(self.delivery_dates)

    @property
    def nominal_flow_days(self) -> int:
        return self.delivery_days

    @property
    def elapsed_seconds(self) -> Decimal:
        return Decimal(self.elapsed_duration // timedelta.resolution) / 1_000_000

    @property
    def delivery_hours(self) -> Decimal:
        return Decimal(self.elapsed_duration // timedelta.resolution) / 3_600_000_000

    @property
    def elapsed_day_equivalent(self) -> Decimal:
        return Decimal(self.elapsed_duration // timedelta.resolution) / 86_400_000_000

    def flow_days(self, mode: FlowCountingMode | str) -> Decimal:
        mode = FlowCountingMode(mode)
        if mode is FlowCountingMode.NOMINAL:
            return Decimal(self.delivery_days)
        if mode is FlowCountingMode.ELAPSED:
            return self.elapsed_day_equivalent
        if self.weighted_flow_days is None:
            raise ValueError("Weighted days require explicit day or interval weights")
        return self.weighted_flow_days


def flow_exposure(
    start: date,
    end: date,
    *,
    convention: FlowConvention | str = FlowConvention.CALENDAR,
    timezone: str = "UTC",
    day_start: time = time(),
    calendar=None,
    permitted_dates: Iterable[date] | None = None,
    **weights,
) -> FlowExposure:
    """Build whole local flow days labelled by opening date in [start, end).

    Business days require a business calendar. Contract and operating days
    require permitted_dates. For market-defined gas/power days and partial
    operating windows use flow_from_schedule or labelled FlowInterval records.
    """
    kind = FlowConvention(convention)
    span = DateRange(start, end)
    if kind in (FlowConvention.GAS, FlowConvention.POWER, FlowConvention.CUSTOM):
        raise ValueError("Supply a resolved market schedule or labelled flow intervals")
    if kind == FlowConvention.BUSINESS:
        if calendar is None or permitted_dates is not None:
            raise ValueError("Business flow requires a calendar and no permitted_dates")
        dates = business_date_range(start, end, calendar=calendar)
    else:
        if calendar is not None:
            raise ValueError("calendar applies only to business flow")
        if kind == FlowConvention.CALENDAR:
            if permitted_dates is not None:
                raise ValueError("Use contract flow to restrict calendar dates")
            dates = span.iter_dates()
        else:
            if permitted_dates is None:
                raise ValueError(f"{kind} flow requires explicit permitted_dates")
            allowed = set(permitted_dates)
            if any(type(day) is not date for day in allowed):
                raise TypeError("permitted_dates must contain civil dates")
            dates = sorted(day for day in allowed if start <= day < end)
    periods = (
        FlowInterval(d, local_day_bounds(d, timezone, day_start=day_start)) for d in dates
    )
    return FlowExposure(periods, convention=kind, **weights)


def _labelled_intervals(windows, profile):
    """Split resolved UTC masks at their own operational boundaries."""
    for window in windows:
        cursor = window.start
        label = operational_day(cursor, profile)
        while cursor < window.end:
            following = label + timedelta(days=1)
            stop = min(window.end, operational_boundary(following, profile))
            if stop <= cursor:
                raise ValueError("Operational day boundaries must advance")
            yield FlowInterval(label, TimeInterval(cursor, stop))
            cursor = stop
            label = following


def flow_from_schedule(
    schedule: DeliverySchedule | CalendarSchedule | PricingPeriod,
    *,
    convention: FlowConvention | str | None = None,
    **weights,
) -> FlowExposure:
    """Measure a resolved Calendar delivery schedule or physical operating period.

    Physical schedules preserve individual settlement slots. For a delivery
    period supply its contractual kind explicitly. Masks are split by operational
    day, including end-labelled days, without filling any excluded hours.
    """
    if isinstance(schedule, DeliverySchedule):
        kind = FlowConvention(schedule.convention.kind)
        if convention is not None and FlowConvention(convention) != kind:
            raise ValueError("Flow convention conflicts with the physical schedule")
        periods = (FlowInterval(slot.delivery_date, slot.interval) for slot in schedule.intervals)
    else:
        if isinstance(schedule, CalendarSchedule):
            period = schedule.period
            windows = schedule.intervals
            weights.setdefault("charging_months", schedule.charging_months)
        elif isinstance(schedule, PricingPeriod):
            period = schedule
            windows = period.eligible_intervals
        else:
            raise TypeError("Expected a resolved Calendar delivery schedule or period")
        if period is None or period.profile is None or period.purpose.value != "delivery":
            raise ValueError("A delivery period with an operational profile is required")
        if convention is None:
            raise ValueError("Specify the flow convention for this delivery period")
        kind = FlowConvention(convention)
        periods = _labelled_intervals(windows, period.profile)
    return FlowExposure(periods, convention=kind, **weights)
