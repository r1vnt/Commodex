"""Compose eligibility before counting. All set algebra belongs to Calendar.

Date labels and absolute time are separate domains. Select a timezone when
expanding labels into local days. Set operations merge adjacent coverage and
discard slot boundaries; segment the result explicitly for separate rates.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, time, timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise

from ...calendar import intervals as algebra
from ...calendar.business_days import business_date_range
from ...calendar.delivery_periods import DeliverySchedule as CalendarSchedule
from ...calendar.periods.types import PricingPeriod
from ...calendar.physical.common import DeliverySchedule as PhysicalSchedule
from ...calendar.timezones import local_day_bounds
from ...calendar.types import DateRange, DeliveryPeriod, IntervalSet, TimeInterval
from .assessment import AssessmentExposure
from .flow import FlowExposure, FlowInterval, _Number, _labelled_intervals, _decimal, _nonnegative
from .operational import OperationalExposure
from .trading import TradingExposure


__all__ = [
    "date_schedule",
    "business_day_schedule",
    "period_date_schedule",
    "intersect_schedules",
    "union_schedules",
    "exclude_schedule",
    "segment_schedule",
    "aggregate_schedule",
    "weight_schedule",
    "restrict_flow",
]


def date_schedule(
    dates: Iterable[date], *, timezone: str | None = None, day_start: time = time()
) -> IntervalSet:
    """Convert eligible labels into date ranges or explicit local-day windows."""
    if timezone is None and day_start != time():
        raise ValueError("A local day start requires a timezone")
    labels = tuple(dates)
    if any(type(label) is not date for label in labels):
        raise TypeError("Expected civil dates")
    if timezone is not None:
        return IntervalSet(local_day_bounds(d, timezone, day_start=day_start) for d in labels)
    return IntervalSet(DateRange(d, d + timedelta(days=1)) for d in labels)


def business_day_schedule(start: date, end: date, *, calendar) -> IntervalSet:
    """Select dates in [start, end) with a Calendar business or composite calendar."""
    if calendar is None:
        raise ValueError("Supply a business or joint calendar")
    return date_schedule(business_date_range(start, end, calendar=calendar))


def period_date_schedule(period: PricingPeriod) -> IntervalSet:
    """Project an eligible pricing or delivery period onto its operational dates."""
    if not isinstance(period, PricingPeriod) or period.profile is None:
        raise ValueError("Supply a resolved period with an operational profile")
    return date_schedule(
        part.delivery_date for part in _labelled_intervals(period.eligible_intervals, period.profile)
    )


def _coverage(source) -> IntervalSet:
    if isinstance(source, IntervalSet):
        return source
    if isinstance(source, (DateRange, TimeInterval)):
        return IntervalSet((source,))
    if isinstance(source, (PricingPeriod, CalendarSchedule)):
        return source.eligible_intervals
    if isinstance(source, DeliveryPeriod):
        return IntervalSet((source.to_utc_time_interval(),))
    if isinstance(source, PhysicalSchedule):
        return source.period.eligible_intervals
    if isinstance(source, FlowExposure):
        return IntervalSet(source.intervals)
    if isinstance(source, OperationalExposure):
        return IntervalSet(iv for day in source.days for iv in day.eligible_intervals)
    if isinstance(source, AssessmentExposure):
        return date_schedule(e.actual_assessment_date for e in source.eligible_assessments)
    if isinstance(source, TradingExposure):
        # The summary retains trade labels but cannot reconstruct active windows.
        return date_schedule(source.trade_dates)
    if isinstance(source, Iterable) and not isinstance(source, (str, bytes)):
        items = tuple(source)
        if items and type(items[0]) is date:
            return date_schedule(items)
        return IntervalSet(items)
    raise TypeError("Expected Calendar intervals, date labels or a resolved schedule")


def intersect_schedules(first, second, *others) -> IntervalSet:
    """Keep coverage common to every input."""
    return algebra.intersection(*map(_coverage, (first, second, *others)))


def union_schedules(first, second, *others) -> IntervalSet:
    """Combine coverage without counting overlaps twice."""
    return algebra.union(*map(_coverage, (first, second, *others)))


def exclude_schedule(source, exclusions, *others) -> IntervalSet:
    """Subtract all exclusions from an eligible schedule."""
    mask = union_schedules(exclusions, *others) if others else _coverage(exclusions)
    return algebra.difference(_coverage(source), mask)


def segment_schedule(source, boundaries) -> tuple[DateRange | TimeInterval, ...]:
    """Cut eligible windows at Calendar boundaries, preserving gaps."""
    return algebra.split_interval(_coverage(source), boundaries)


def _measure(interval: DateRange | TimeInterval, unit: str) -> Fraction:
    if isinstance(interval, DateRange):
        if unit != "days":
            raise ValueError("Date schedules require days; project to local windows for time")
        return Fraction(interval.calendar_days())
    scales = {"seconds": 1_000_000, "minutes": 60_000_000, "hours": 3_600_000_000}
    if unit not in scales:
        raise ValueError("Time schedules require seconds, minutes or hours")
    return Fraction(interval.duration // timedelta.resolution, scales[unit])


def aggregate_schedule(source, *, unit: str) -> Decimal:
    """Total unique eligible days or elapsed time across the combined coverage."""
    if unit not in ("days", "seconds", "minutes", "hours"):
        raise ValueError("Unknown aggregation unit")
    return _decimal(sum((_measure(iv, unit) for iv in _coverage(source)), Fraction()))


def weight_schedule(source, weights: Iterable[_Number], *, unit: str, boundaries=None) -> Decimal:
    """Sum segment exposure times nonnegative factors, without normalising.

    Weights correspond to the chronological pieces returned by segment_schedule
    with the same boundaries. Pass the resulting list or tuple directly to
    preserve adjacent segments. A cut in a gap produces no extra piece.
    """
    if (boundaries is None and isinstance(source, (tuple, list))
            and all(isinstance(iv, (DateRange, TimeInterval)) for iv in source)):
        pieces = tuple(source)
        if any(iv.is_empty() for iv in pieces) or any(
            type(a) is not type(b) or a.end > b.start for a, b in pairwise(pieces)
        ):
            raise ValueError("Weighted segments must be nonempty, ordered and disjoint")
    else:
        pieces = segment_schedule(source, () if boundaries is None else boundaries)
    if unit not in ("days", "seconds", "minutes", "hours"):
        raise ValueError("Unknown aggregation unit")
    return _decimal(sum(
        (_measure(iv, unit) * _nonnegative(w) for iv, w in zip(pieces, weights, strict=True)),
        Fraction(),
    ))


def restrict_flow(flow: FlowExposure, contract) -> FlowExposure:
    """Clip operating windows while retaining their original delivery labels.

    Date ranges select whole assigned dates. Time windows clip each interval.
    Reapply contractual weights and months after clipping when applicable.
    """
    if not isinstance(flow, FlowExposure):
        raise TypeError("Expected FlowExposure")
    if flow.weighted_flow_days is not None or flow.charging_months is not None:
        raise ValueError("Restrict the raw flow before applying weights or charging months")
    mask = _coverage(contract)
    if mask.intervals and isinstance(mask.intervals[0], DateRange):
        records = (p for p in flow.periods if mask.contains(p.delivery_date))
    else:
        records = (
            FlowInterval(p.delivery_date, iv)
            for p in flow.periods
            for iv in algebra.intersection(p.interval, mask)
        )
    return FlowExposure(records, convention=flow.convention)
