"""Signed 30-day-month year fractions using civil dates and Decimal arithmetic.

Rules follow OpenGamma Strata's day-count reference and QuantLib's NASD
definition. Adjusted days are synthetic and need not be valid civil dates.
"""

from datetime import date
from decimal import Decimal

from ...calendar.calendar_days import is_month_end
from .actual import actual_days

__all__ = [
    "thirty_360_isda", "thirty_u_360", "thirty_u_360_eom", "thirty_e_360",
    "thirty_e_360_isda", "thirty_e_plus_360", "thirty_360_nasd", "thirty_360_psa",
    "thirty_e_365",
]


def _interval(start: date, end: date) -> tuple[date, date, int]:
    days = actual_days(start, end)
    if days < 0:
        return end, start, -1
    return start, end, int(days > 0)


def _feb_end(value: date) -> bool:
    return value.month == 2 and is_month_end(value)


def _days(
    first: date, last: date, sign: int, d1: int, d2: int,
    *, roll_month: bool = False,
) -> int:
    # A linear month index handles December rollover without constructing year 10000.
    months = 12 * (last.year - first.year) + last.month - first.month + int(roll_month)
    return sign * (30 * months + d2 - d1)


def _thirty_360_isda_days(start: date, end: date) -> int:
    first, last, sign = _interval(start, end)
    d1 = min(first.day, 30)
    d2 = 30 if last.day == 31 and d1 == 30 else last.day
    return _days(first, last, sign, d1, d2)


def _thirty_u_360_days(start: date, end: date, *, end_of_month: bool = True) -> int:
    if type(end_of_month) is not bool:
        raise TypeError("end_of_month must be boolean")
    if end_of_month:
        return _thirty_u_360_eom_days(start, end)
    return _thirty_360_isda_days(start, end)


def _thirty_u_360_eom_days(start: date, end: date) -> int:
    first, last, sign = _interval(start, end)
    feb_start = _feb_end(first)
    d1 = 30 if feb_start or first.day == 31 else first.day
    d2 = last.day
    if (feb_start and _feb_end(last)) or (d1 == 30 and d2 == 31):
        d2 = 30
    return _days(first, last, sign, d1, d2)


def _thirty_e_360_days(start: date, end: date) -> int:
    first, last, sign = _interval(start, end)
    return _days(first, last, sign, min(first.day, 30), min(last.day, 30))


def _thirty_e_360_isda_days(
    start: date, end: date, *, maturity_date: date | None = None,
    is_maturity: bool | None = None,
) -> int:
    first, last, sign = _interval(start, end)
    if is_maturity is not None and type(is_maturity) is not bool:
        raise TypeError("is_maturity must be boolean")
    if maturity_date is not None:
        if type(maturity_date) is not date:
            raise TypeError("maturity_date must be a civil date")
        if maturity_date < last:
            raise ValueError("maturity_date precedes the accrual end")
        if is_maturity is not None and is_maturity != (last == maturity_date):
            raise ValueError("Conflicting maturity information")
        is_maturity = last == maturity_date
    if sign and _feb_end(last) and is_maturity is None:
        raise ValueError("February month-end requires maturity_date or is_maturity")
    d1 = 30 if is_month_end(first) else first.day
    d2 = 30 if last.day == 31 or (_feb_end(last) and not is_maturity) else last.day
    return _days(first, last, sign, d1, d2)


def _thirty_e_plus_360_days(start: date, end: date) -> int:
    first, last, sign = _interval(start, end)
    roll = last.day == 31
    return _days(first, last, sign, min(first.day, 30), 1 if roll else last.day,
                     roll_month=roll)


def _thirty_360_nasd_days(start: date, end: date) -> int:
    first, last, sign = _interval(start, end)
    d1 = min(first.day, 30)
    roll = last.day == 31 and d1 < 30
    d2 = 1 if roll else min(last.day, 30)
    return _days(first, last, sign, d1, d2, roll_month=roll)


def _thirty_360_psa_days(start: date, end: date) -> int:
    first, last, sign = _interval(start, end)
    d1 = 30 if _feb_end(first) else min(first.day, 30)
    d2 = 30 if last.day == 31 and d1 == 30 else last.day
    return _days(first, last, sign, d1, d2)


def _thirty_e_365_days(start: date, end: date) -> int:
    first, last, sign = _interval(start, end)
    d1 = 30 if is_month_end(first) else first.day
    d2 = 30 if is_month_end(last) else last.day
    return _days(first, last, sign, d1, d2)


def thirty_360_isda(start: date, end: date) -> Decimal:
    """Bond basis. Shorten a final 31st only for a start on the 30th or 31st."""
    return Decimal(_thirty_360_isda_days(start, end)) / 360


def thirty_u_360(start: date, end: date, *, end_of_month: bool = True) -> Decimal:
    """US schedule convention. Disabling EOM gives the bond-basis rules."""
    return Decimal(_thirty_u_360_days(start, end, end_of_month=end_of_month)) / 360


def thirty_u_360_eom(start: date, end: date) -> Decimal:
    """US EOM. Adjust a February end only when both dates end February."""
    return Decimal(_thirty_u_360_eom_days(start, end)) / 360


def thirty_e_360(start: date, end: date) -> Decimal:
    """Eurobond basis. Cap both day numbers at 30."""
    return Decimal(_thirty_e_360_days(start, end)) / 360


def thirty_e_360_isda(
    start: date, end: date, *, maturity_date: date | None = None,
    is_maturity: bool | None = None,
) -> Decimal:
    """Adjust month ends except February maturity.

    Supply the contract maturity date or indicate whether the chronological
    end is maturity. This information is required only for a February end.
    """
    days = _thirty_e_360_isda_days(
        start, end, maturity_date=maturity_date, is_maturity=is_maturity
    )
    return Decimal(days) / 360


def thirty_e_plus_360(start: date, end: date) -> Decimal:
    """European plus. Move every ending 31st to the following month's first."""
    return Decimal(_thirty_e_plus_360_days(start, end)) / 360


def thirty_360_nasd(start: date, end: date) -> Decimal:
    """NASD. Roll a final 31st forward only when the start precedes the 30th."""
    return Decimal(_thirty_360_nasd_days(start, end)) / 360


def thirty_360_psa(start: date, end: date) -> Decimal:
    """PSA. Adjust February month-end at the start only, then apply the 31st rule."""
    return Decimal(_thirty_360_psa_days(start, end)) / 360


def thirty_e_365(start: date, end: date) -> Decimal:
    """Treat each month-end as day 30 and divide the synthetic count by 365."""
    return Decimal(_thirty_e_365_days(start, end)) / 365
