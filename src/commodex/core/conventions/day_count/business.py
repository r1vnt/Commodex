"""Business-day counts and BUS/N year fractions over half-open civil-date periods.

The numerator is the number of business days in ``[start, end)`` under a
Calendar business, joint or composite calendar. BUS/252 (the Brazilian
convention) divides by 252. BUS/N accepts any finite positive basis. Reversing
the dates reverses the sign. Holiday and weekend rules belong to Calendar, so a
calendar is always required: a weekends-only count is rarely what a contract means.
"""

from datetime import date
from decimal import Decimal

from ...calendar.business_days import business_days_between
from .actual import _Number, _divide_days

__all__ = [
    "business_days",
    "bus_252",
    "bus_custom",
    "business_period_fraction",
]


def _check(start: date, end: date, calendar) -> None:
    if type(start) is not date or type(end) is not date:
        raise TypeError("start and end must be civil dates")
    if calendar is None:
        raise ValueError("Supply a business or joint calendar")


def business_days(start: date, end: date, *, calendar) -> int:
    """Return signed business days in [start, end), or in [end, start) negated."""
    _check(start, end, calendar)
    if start == end:
        return 0
    lo, hi, sign = (start, end, 1) if start < end else (end, start, -1)
    return sign * business_days_between(lo, hi, calendar=calendar)


def bus_custom(start: date, end: date, *, calendar, denominator: _Number) -> Decimal:
    """BUS/N: signed business days divided by a finite, strictly positive basis."""
    return _divide_days(business_days(start, end, calendar=calendar), denominator)


def bus_252(start: date, end: date, *, calendar) -> Decimal:
    """BUS/252: signed business days divided by 252."""
    return bus_custom(start, end, calendar=calendar, denominator=252)


def business_period_fraction(
    start: date, end: date, reference_start: date, reference_end: date, *, calendar
) -> Decimal:
    """Share of a reference period's business days falling in [start, end).

    Use this to pro-rate a monthly or quarterly amount by business days. The
    measured window is clipped to the reference period, so the result lies in
    [0, 1]. A reference period with no business days is rejected.
    """
    _check(reference_start, reference_end, calendar)
    if reference_start >= reference_end:
        raise ValueError("reference_end must follow reference_start")
    _check(start, end, calendar)
    if start > end:
        raise ValueError("end must not precede start")
    total = business_days(reference_start, reference_end, calendar=calendar)
    if total == 0:
        raise ValueError("Reference period contains no business days")
    lo, hi = max(start, reference_start), min(end, reference_end)
    if lo >= hi:
        return Decimal(0)
    return Decimal(business_days(lo, hi, calendar=calendar)) / Decimal(total)
