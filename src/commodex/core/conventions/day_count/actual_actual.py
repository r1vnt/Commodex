"""Actual/Actual year fractions over signed civil-date intervals.

Calculations use exact rational arithmetic until the final Decimal division.
Reference: https://strata.opengamma.io/day_counts/
"""

from collections.abc import Iterable, Iterator
from datetime import date
from decimal import Decimal
from fractions import Fraction

from ...calendar.calendar_days import add_months, get_days_in_year, is_leap_year, is_month_end
from .actual import actual_days

__all__ = [
    "actual_actual_isda", "actual_actual_icma", "actual_actual_afb", "actual_actual_year",
]


def _ordered(start: date, end: date) -> tuple[date, date, int]:
    if actual_days(start, end) < 0:
        return end, start, -1
    return start, end, 1


def _decimal(value: Fraction, sign: int) -> Decimal:
    return Decimal(sign * value.numerator) / value.denominator


def actual_actual_isda(start: date, end: date) -> Decimal:
    """Split [start, end) at January 1. Each complete calendar year contributes one."""
    first, last, sign = _ordered(start, end)
    if first.year == last.year:
        return Decimal(sign * (last - first).days) / get_days_in_year(first)
    opening = (date(first.year + 1, 1, 1) - first).days
    closing = (last - date(last.year, 1, 1)).days
    total = last.year - first.year - 1 + Fraction(opening, get_days_in_year(first))
    return _decimal(total + Fraction(closing, get_days_in_year(last)), sign)


def actual_actual_afb(start: date, end: date) -> Decimal:
    """Count back from end, clamping Feb 29 only in non-leap years.

    The residual [first, anniversary) uses 366 only if it includes February 29.
    A February 28 end remains February 28 even in a leap year.
    """
    first, last, sign = _ordered(start, end)
    years = last.year - first.year
    anniversary = add_months(last, -12 * years)
    if anniversary < first:
        years -= 1
        anniversary = add_months(last, -12 * years)
    leap = any(
        is_leap_year(y) and first <= date(y, 2, 29) < anniversary
        for y in range(first.year, anniversary.year + 1)
    )
    return _decimal(years + Fraction((anniversary - first).days, 366 if leap else 365), sign)


def actual_actual_year(start: date, end: date) -> Decimal:
    """Count forward from start, retaining the original February 29 anniversary."""
    first, last, sign = _ordered(start, end)
    years = last.year - first.year
    anniversary = add_months(first, 12 * years)
    if anniversary > last:
        years -= 1
        anniversary = add_months(first, 12 * years)
    if last == anniversary:
        return Decimal(sign * years)
    if anniversary.year == date.max.year:
        # Shift both anniversaries back one Gregorian cycle to avoid year 10000.
        anniversary_start = anniversary.replace(year=9599)
        next_anniversary = first.replace(year=9600)
    else:
        anniversary_start = anniversary
        next_anniversary = add_months(first, 12 * (years + 1))
    length = (next_anniversary - anniversary_start).days
    return _decimal(years + Fraction((last - anniversary).days, length), sign)


def _regular_periods(
    first: date, last: date, frequency: int, reference_start: date | None,
    reference_end: date | None, end_of_month: bool,
) -> Iterator[tuple[date, date]]:
    if reference_start is None and reference_end is None:
        raise ValueError("ICMA requires a reference coupon date or explicit reference_periods")
    if 12 % frequency:
        raise ValueError("Supply explicit reference_periods for non-monthly coupon spacing")
    step = 12 // frequency
    anchors = [d for d in (reference_start, reference_end) if d is not None]
    for d in anchors:
        if type(d) is not date:
            raise TypeError("Reference dates must be civil dates")
        if end_of_month and not is_month_end(d):
            raise ValueError("Expected month-end reference dates")
    # Use the unclamped roll day when one reference endpoint is a short February.
    anchor = max(anchors, key=lambda d: d.day)
    policy = "preserve" if end_of_month else "clamp"

    def roll(index: int) -> date:
        return add_months(anchor, step * index, end_of_month=policy)

    if reference_start is not None and reference_end is not None:
        expected = roll(1) if anchor == reference_start else roll(-1)
        if expected != (reference_end if anchor == reference_start else reference_start):
            raise ValueError("Reference dates must span one regular coupon period")
    offset = ((first.year - anchor.year) * 12 + first.month - anchor.month) // step
    left = roll(offset)
    if left > first:
        offset -= 1
        left = roll(offset)
    while left < last:
        offset += 1
        right = roll(offset)
        yield left, right
        left = right


def actual_actual_icma(
    start: date,
    end: date,
    *,
    frequency: int,
    reference_start: date | None = None,
    reference_end: date | None = None,
    end_of_month: bool = False,
    reference_periods: Iterable[tuple[date, date]] | None = None,
) -> Decimal:
    """Sum accrual overlaps divided by nominal coupon days times payments per year.

    For first stubs supply the first regular coupon as reference_end. For final
    stubs supply the last regular coupon as reference_start. Both endpoints may
    specify a single regular period. Rolls are anchored and unadjusted.

    Alternatively pass the contract's contiguous nominal reference_periods,
    including any notional coupons beyond the accrual endpoints. Explicit periods
    also support frequencies that do not divide twelve.
    """
    first, last, sign = _ordered(start, end)
    if type(frequency) is not int:
        raise TypeError("frequency must be an integer")
    if frequency <= 0:
        raise ValueError("frequency must be positive")
    if type(end_of_month) is not bool:
        raise TypeError("end_of_month must be boolean")
    if reference_periods is None:
        reference_periods = _regular_periods(
            first, last, frequency, reference_start, reference_end, end_of_month
        )
    elif reference_start is not None or reference_end is not None or end_of_month:
        raise ValueError("Use either explicit reference_periods or generated coupon dates")

    total = Fraction()
    covered = 0
    previous = None
    for left, right in reference_periods:
        length = actual_days(left, right)
        if length <= 0 or (previous is not None and previous != left):
            raise ValueError("Reference periods must be increasing and contiguous")
        previous = right
        days = (min(right, last) - max(left, first)).days
        if days > 0:
            total += Fraction(days, frequency * length)
            covered += days
    if covered != (last - first).days:
        raise ValueError("Reference periods must cover the entire accrual interval")
    return _decimal(total, sign)
