"""Actual-day year fractions for civil dates, using the active Decimal context.

Leap tests follow the Act/365 Actual and Act/365L conventions documented at
https://strata.opengamma.io/day_counts/ . Reversing dates reverses the sign.
"""

from datetime import date
from decimal import Decimal
from fractions import Fraction

from ...calendar.calendar_days import is_leap_year

__all__ = [
    "actual_days", "year_fraction", "actual_360", "actual_364", "actual_365_fixed",
    "actual_365_actual", "actual_365_leap", "actual_365_25", "actual_custom",
]

_Number = int | float | Decimal | Fraction


def actual_days(start: date, end: date) -> int:
    """Return signed elapsed calendar days, including weekends and holidays."""
    if type(start) is not date or type(end) is not date:
        raise TypeError("start and end must be civil dates")
    return (end - start).days


def actual_custom(start: date, end: date, denominator: _Number) -> Decimal:
    """ACT/N with a finite, strictly positive denominator."""
    return _divide_days(actual_days(start, end), denominator)


def _divide_days(days: int, denominator: _Number) -> Decimal:
    """Divide a signed day count by a finite positive basis."""
    if isinstance(denominator, bool) or not isinstance(denominator, (int, float, Decimal, Fraction)):
        raise TypeError("denominator must be numeric")
    if isinstance(denominator, Fraction):
        if denominator <= 0:
            raise ValueError("denominator must be positive")
        return Decimal(days * denominator.denominator) / Decimal(denominator.numerator)
    divisor = Decimal(str(denominator)) if isinstance(denominator, float) else Decimal(denominator)
    if not divisor.is_finite() or divisor <= 0:
        raise ValueError("denominator must be finite and positive")
    return Decimal(days) / divisor


def actual_360(start: date, end: date) -> Decimal:
    return actual_custom(start, end, 360)


def actual_364(start: date, end: date) -> Decimal:
    return actual_custom(start, end, 364)


def actual_365_fixed(start: date, end: date) -> Decimal:
    return actual_custom(start, end, 365)


def actual_365_25(start: date, end: date) -> Decimal:
    return actual_custom(start, end, Decimal("365.25"))


def _contains_leap_day(first: date, last: date) -> bool:
    """Test (first, last] in chronological order."""
    return any(
        is_leap_year(year) and first < date(year, 2, 29) <= last
        for year in range(first.year, last.year + 1)
    )


def actual_365_actual(start: date, end: date) -> Decimal:
    """ACT/365A uses 366 when the accrual interval contains 29 February."""
    days = actual_days(start, end)
    leap = _contains_leap_day(min(start, end), max(start, end))
    return Decimal(days) / (366 if leap else 365)


def actual_365_leap(
    start: date,
    end: date,
    *,
    frequency: int,
    next_coupon_date: date | None = None,
) -> Decimal:
    """ACT/365L for one coupon period, with frequency in payments per year.

    The later accrual date is assumed to be the coupon date unless supplied.
    For partial accruals pass the scheduled next coupon explicitly. Annual
    periods test for a leap day through that coupon. Other frequencies test
    the coupon year. Only elapsed accrual days enter the numerator.
    """
    days = actual_days(start, end)
    if type(frequency) is not int:
        raise TypeError("frequency must be an integer number of payments per year")
    if frequency <= 0:
        raise ValueError("frequency must be positive")
    first, last = sorted((start, end))
    coupon = last if next_coupon_date is None else next_coupon_date
    if type(coupon) is not date:
        raise TypeError("next_coupon_date must be a civil date")
    if coupon < last:
        raise ValueError("next_coupon_date cannot precede the accrual end")
    leap = _contains_leap_day(first, coupon) if frequency == 1 else is_leap_year(coupon.year)
    return Decimal(days) / (366 if leap else 365)


def year_fraction(
    start: date,
    end: date,
    denominator: _Number | str,
    *,
    frequency: int | None = None,
    next_coupon_date: date | None = None,
) -> Decimal:
    """Calculate ACT/N from a numeric denominator or a named actual-day basis."""
    basis = denominator.strip().upper() if isinstance(denominator, str) else None
    if basis == "ACT/365L":
        if frequency is None:
            raise ValueError("ACT/365L requires frequency")
        return actual_365_leap(
            start, end, frequency=frequency, next_coupon_date=next_coupon_date
        )
    if frequency is not None or next_coupon_date is not None:
        raise ValueError("Coupon schedule arguments apply only to ACT/365L")
    if not isinstance(denominator, str):
        return actual_custom(start, end, denominator)
    functions = {
        "ACT/360": actual_360,
        "ACT/364": actual_364,
        "ACT/365 FIXED": actual_365_fixed,
        "ACT/365F": actual_365_fixed,
        "ACT/365.25": actual_365_25,
        "ACT/365 ACTUAL": actual_365_actual,
        "ACT/365A": actual_365_actual,
    }
    if basis is None or basis not in functions:
        raise ValueError(f"Unknown actual-day basis {denominator!r}")
    return functions[basis](start, end)
