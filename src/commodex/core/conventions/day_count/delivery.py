"""Measure Calendar delivery records without deriving new market schedules.

Pass the resolved product (base, peak, off-peak, weekday, weekend, holiday
or seasonal) as the source. Optional eligible and interruption masks narrow
that product. All windows are half-open UTC intervals. Durations use actual
elapsed time, including fractional minutes and daylight-saving transitions.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction

from ...calendar.delivery_periods import (
    DeliverySchedule as CalendarSchedule,
    get_period_delivery_intervals,
)
from ...calendar.periods.types import PricingPeriod
from ...calendar.physical.common import DeliverySchedule as PhysicalSchedule
from ...calendar.timezones import get_timezone
from ...calendar.types import DateRange, DeliveryPeriod, IntervalSet, TimeInterval, UTCTimestamp
from .flow import _decimal, _labelled_intervals, _nonnegative, _Number

__all__ = [
    "count_delivery_days",
    "count_delivery_hours",
    "count_delivery_minutes",
    "count_delivery_intervals",
    "calculate_delivery_fraction",
    "calculate_remaining_delivery_fraction",
    "calculate_elapsed_delivery_fraction",
    "calculate_weighted_delivery_exposure",
]

_Source = DeliveryPeriod | PricingPeriod | CalendarSchedule | PhysicalSchedule
_Mask = TimeInterval | IntervalSet | Iterable[TimeInterval]
_HOUR = 3_600_000_000


def _intervals(source: _Source, resolution: timedelta | None = None):
    if resolution is not None and not isinstance(source, PricingPeriod):
        raise ValueError("Fixed resolution requires a Calendar pricing/delivery period")
    if isinstance(source, PhysicalSchedule):
        return tuple(slot.interval for slot in source.intervals)
    if isinstance(source, CalendarSchedule):
        return source.intervals
    if isinstance(source, DeliveryPeriod):
        return (source.to_utc_time_interval(),)
    if isinstance(source, PricingPeriod):
        if source.purpose.value != "delivery":
            raise ValueError("Expected a delivery-purpose period")
        return tuple(get_period_delivery_intervals(source, resolution=resolution))
    raise TypeError("Expected a Calendar delivery period or schedule")


def _mask(values: _Mask) -> IntervalSet:
    if isinstance(values, TimeInterval):
        return IntervalSet((values,))
    result = values if isinstance(values, IntervalSet) else IntervalSet(values)
    if any(not isinstance(iv, TimeInterval) for iv in result):
        raise TypeError("Delivery masks require TimeInterval values")
    return result


def _eligible(
    source: _Source, *, eligible: _Mask | None = None,
    interruptions: _Mask = (), window: TimeInterval | None = None,
) -> IntervalSet:
    result = IntervalSet(_intervals(source))
    if eligible is not None:
        result = result.intersection(_mask(eligible))
    if window is not None:
        if not isinstance(window, TimeInterval):
            raise TypeError("window must be a TimeInterval")
        result = result.intersection(window)
    return result.difference(_mask(interruptions))


def _us(intervals: IntervalSet) -> int:
    return intervals.total_duration() // timedelta.resolution


def _has_time(active: IntervalSet, slot: TimeInterval) -> bool:
    windows = active.intervals
    index = bisect_right(windows, slot.start, key=lambda iv: iv.end)
    return index < len(windows) and windows[index].start < slot.end


def count_delivery_days(period: _Source, **filters) -> int:
    """Count distinct delivery labels with positive exposure, including partial days."""
    active = _eligible(period, **filters)
    if isinstance(period, PhysicalSchedule):
        return len({
            slot.delivery_date for slot in period.intervals if _has_time(active, slot.interval)
        })
    parent = period.period if isinstance(period, CalendarSchedule) else period
    if isinstance(parent, PricingPeriod) and parent.profile is not None:
        return len({p.delivery_date for p in _labelled_intervals(active, parent.profile)})
    zone = get_timezone(period.timezone)
    labels: set[date] = set()
    for iv in active:
        first = iv.start.value.astimezone(zone).date()
        last = (iv.end.value - timedelta.resolution).astimezone(zone).date()
        labels.update(DateRange(first, last).iter_dates())
        labels.add(last)
    return len(labels)


def count_delivery_hours(period: _Source, **filters) -> Decimal:
    """Eligible elapsed hours after optional eligible, interruptions and window filters."""
    return Decimal(_us(_eligible(period, **filters))) / _HOUR


def count_delivery_minutes(period: _Source, **filters) -> Decimal:
    """Eligible elapsed minutes, without rounding partial minutes."""
    return Decimal(_us(_eligible(period, **filters))) / 60_000_000


def count_delivery_intervals(
    period: _Source, *, resolution: timedelta | None = None, **filters
) -> int:
    """Count original slots with any exposure. A cut within a slot never counts twice.

    For a resolved period, the default slots are its contiguous eligible windows.
    Pass a timedelta resolution to request Calendar's fixed-duration decomposition.
    """
    slots = _intervals(period, resolution)
    if not filters:
        return len(slots)
    active = _eligible(period, **filters)
    return sum(_has_time(active, slot) for slot in slots)


def _fraction(part: int, whole: int) -> Decimal:
    if whole == 0:
        raise ValueError("Delivery fraction requires positive reference exposure")
    return Decimal(part) / whole


def calculate_delivery_fraction(
    period: _Source, portion: _Source | _Mask | None = None, *,
    window: TimeInterval | None = None, **filters,
) -> Decimal:
    """Share of eligible contract time inside a subperiod, schedule or window.

    The first argument is the full reference. Eligibility and interruptions
    modify both sides. The portion or window restricts only the numerator.
    """
    whole = _eligible(period, **filters)
    if portion is not None and window is not None:
        raise ValueError("Supply either portion or window")
    if window is not None:
        portion = window
    if portion is None:
        raise ValueError("Supply a delivery portion or window")
    if isinstance(portion, (DeliveryPeriod, PricingPeriod, CalendarSchedule, PhysicalSchedule)):
        selected = IntervalSet(_intervals(portion))
    else:
        selected = _mask(portion)
    return _fraction(_us(whole.intersection(selected)), _us(whole))


def _progress(period, reference, filters):
    instant = reference if isinstance(reference, UTCTimestamp) else UTCTimestamp(reference)
    active = _eligible(period, **filters)
    elapsed = sum(
        (min(iv.end, instant) - iv.start) // timedelta.resolution
        for iv in active if iv.start < instant
    )
    return elapsed, _us(active)


def calculate_elapsed_delivery_fraction(
    period: _Source, reference: datetime | UTCTimestamp, **filters
) -> Decimal:
    """Share of eligible exposure before an aware timestamp."""
    return _fraction(*_progress(period, reference, filters))


def calculate_remaining_delivery_fraction(
    period: _Source, reference: datetime | UTCTimestamp, **filters
) -> Decimal:
    """Share of eligible exposure at or after an aware timestamp."""
    elapsed, total = _progress(period, reference, filters)
    return _fraction(total - elapsed, total)


def calculate_weighted_delivery_exposure(
    period: _Source,
    weights: Mapping[TimeInterval, _Number] | Iterable[_Number],
    *,
    resolution: timedelta | None = None,
    **filters,
) -> Decimal:
    """Integrate nonnegative shape factors over eligible time, in weighted hours.

    A sequence aligns to the original slots before clipping. A mapping supplies
    disjoint time bands independent of slot boundaries. Every eligible instant
    must be covered (use explicit zero weights for inactive bands).
    """
    active = _eligible(period, **filters)
    if isinstance(weights, Mapping):
        if resolution is not None:
            raise ValueError("Time bands already specify their own resolution")
        bands = weights
    else:
        bands = zip(_intervals(period, resolution), weights, strict=True)
    return _decimal(_weighted_microseconds(active, bands) / _HOUR)


def _weighted_microseconds(
    active: IntervalSet,
    weights: Mapping[TimeInterval, _Number] | Iterable[tuple[TimeInterval, _Number]],
) -> Fraction:
    """Integrate disjoint shape bands without rounding to a reporting unit."""
    if isinstance(weights, Mapping):
        if any(not isinstance(iv, TimeInterval) or iv.is_empty() for iv in weights):
            raise ValueError("Shape bands must be nonempty TimeIntervals")
        bands = sorted(weights.items(), key=lambda pair: pair[0].start)
    else:
        bands = weights

    windows = active.intervals
    index = covered = 0
    total = Fraction()
    previous = None
    for band, value in bands:
        factor = _nonnegative(value)
        if previous is not None and band.start < previous:
            raise ValueError("Overlapping shape bands")
        previous = band.end
        while index < len(windows) and windows[index].start < band.end:
            iv = windows[index]
            duration = iv.intersection(band).duration // timedelta.resolution
            total += duration * factor
            covered += duration
            if iv.end > band.end:
                break
            index += 1
    if covered != _us(active):
        raise ValueError("Shape weights must cover all eligible delivery time")
    return total
