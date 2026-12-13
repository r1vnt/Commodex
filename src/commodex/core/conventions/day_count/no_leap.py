"""No-leap day counts. NL/360 and NL/365 default to (start, end]."""

from calendar import leapdays
from datetime import date
from decimal import Decimal

from ...calendar.calendar_days import is_leap_day
from ..enums import IntervalBoundary
from .actual import _Number, _divide_days, actual_days

__all__ = ["no_leap_days", "no_leap_360", "no_leap_365", "no_leap_custom"]


def no_leap_days(
    start: date, end: date, *, boundary: IntervalBoundary | str = IntervalBoundary.RIGHT_CLOSED
) -> int:
    """Count included dates other than February 29.

    Boundaries apply chronologically. Reversing dates negates the count.
    A closed singleton includes one date unless it is February 29.
    """
    days = actual_days(start, end)
    boundary = IntervalBoundary(boundary)
    if days == 0:
        return int(boundary is IntervalBoundary.CLOSED and not is_leap_day(start))
    first, last = (end, start) if days < 0 else (start, end)
    # leapdays counts whole years in [y1, y2). Include a boundary year
    # through February 29 only once that date has been reached.
    excluded = leapdays(
        first.year + ((first.month, first.day) >= (2, 29)),
        last.year + ((last.month, last.day) >= (2, 29)),
    )
    count = abs(days) - excluded
    if boundary in (IntervalBoundary.LEFT_CLOSED, IntervalBoundary.CLOSED):
        count += int(not is_leap_day(first))
    if boundary in (IntervalBoundary.LEFT_CLOSED, IntervalBoundary.OPEN):
        count -= int(not is_leap_day(last))
    return -count if days < 0 else count


def no_leap_custom(
    start: date, end: date, denominator: _Number, *,
    boundary: IntervalBoundary | str = IntervalBoundary.RIGHT_CLOSED,
) -> Decimal:
    """NL/N with a finite positive denominator."""
    return _divide_days(no_leap_days(start, end, boundary=boundary), denominator)


def no_leap_360(
    start: date, end: date, *, boundary: IntervalBoundary | str = IntervalBoundary.RIGHT_CLOSED
) -> Decimal:
    """NL/360, excluding the start and including the end by default."""
    return no_leap_custom(start, end, 360, boundary=boundary)


def no_leap_365(start: date, end: date, *, boundary: IntervalBoundary | str = IntervalBoundary.RIGHT_CLOSED) -> Decimal:
    """NL/365, excluding the start and including the end by default."""
    return no_leap_custom(start, end, 365, boundary=boundary)
