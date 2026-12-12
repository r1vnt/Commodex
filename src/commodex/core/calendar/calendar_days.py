"""Gregorian date arithmetic, independent of holidays and market schedules.

All end_of_* functions return the LAST INCLUDED date, consistently. Use
exclusive_end() to obtain a half-open upper bound; an unrepresentable upper
bound raises rather than pretending date.max is exclusive. ISO weekdays are
1..7; ordinary weekdays and configurable week starts are Monday=0..Sunday=6.
Month/quarter/year distances compare period indexes, not completed anniversaries
or financial day-count fractions. Inputs are exact dates, never timestamps.
"""

from __future__ import annotations

from calendar import isleap, monthrange
from datetime import date

from .constants import CIVIL_CALENDAR_SYSTEM, MAX_CIVIL_DATE, MIN_CIVIL_DATE
from .enums import EndOfMonthPolicy
from .exceptions import DateOutOfRangeError, DateOverflowError, InvalidOffsetError
from .types import WeekMask


def _date(value):
    if type(value) is not date:
        raise TypeError("Gregorian arithmetic requires an exact date, not a datetime.")
    return value


def _integer(value, label):
    if type(value) is not int:
        raise TypeError(f"{label} must be an integer, not a boolean.")
    return value


def _year(value):
    year = value.year if type(value) is date else _integer(value, "year")
    if not 1 <= year <= 9999:
        raise ValueError("Gregorian years must lie in 1..9999.")
    return year


def _month(value):
    if not 1 <= _integer(value, "month") <= 12:
        raise ValueError("month must lie in 1..12.")
    return value


def _overflow(value):
    value = getattr(value, "action", value)
    if value not in ("raise", "clamp"):
        raise ValueError("overflow must be raise or clamp.")
    return value


def _ordinal(value, overflow):
    policy = _overflow(overflow)
    if not date.min.toordinal() <= value <= date.max.toordinal():
        if policy == "raise":
            raise DateOverflowError("Gregorian arithmetic exceeds date.min/date.max.")
        value = max(date.min.toordinal(), min(value, date.max.toordinal()))
    return date.fromordinal(value)


def is_valid_date(value, month=None, day=None):
    """Validate an exact date or a (year, month, day) triple, without coercion."""
    if month is None and day is None:
        return type(value) is date
    if any(type(item) is not int for item in (value, month, day)):
        return False
    try:
        date(value, month, day)
    except ValueError:
        return False
    return True


def validate_civil_date(value, *, minimum=MIN_CIVIL_DATE, maximum=MAX_CIVIL_DATE):
    """Validate proleptic Gregorian representation, not market-data coverage.

    Years 1..9999 retain Python's civil interpretation, including dates before
    regional Gregorian adoption. Use validation.validate_date with a calendar
    and confirmed_range for historical availability and projection checks.
    """
    value, minimum, maximum = _date(value), _date(minimum), _date(maximum)
    if minimum > maximum:
        raise ValueError("Civil-date bounds are reversed.")
    if not minimum <= value <= maximum:
        raise DateOutOfRangeError(
            "Date lies outside explicitly selected civil-date bounds."
        )
    return value


def is_leap_year(value):
    return isleap(_year(value))


def is_leap_day(value):
    value = _date(value)
    return value.month == 2 and value.day == 29


def is_weekday(value, weekmask=WeekMask.MON_FRI):
    return WeekMask.from_spec(weekmask).is_working_weekday(_date(value).weekday())


def is_weekend(value, weekmask=WeekMask.MON_FRI):
    return not is_weekday(value, weekmask)


def is_month_start(value):
    return _date(value).day == 1


def is_month_end(value):
    return _date(value).day == get_days_in_month(value)


def is_quarter_start(value):
    return is_month_start(value) and value.month in (1, 4, 7, 10)


def is_quarter_end(value):
    return is_month_end(value) and value.month in (3, 6, 9, 12)


def is_half_year_start(value):
    return is_month_start(value) and value.month in (1, 7)


def is_half_year_end(value):
    return is_month_end(value) and value.month in (6, 12)


def is_year_start(value):
    return is_month_start(value) and value.month == 1


def is_year_end(value):
    return is_month_end(value) and value.month == 12


def get_year(value):
    return _date(value).year


def get_month(value):
    return _date(value).month


def get_day(value):
    return _date(value).day


def get_weekday(value):
    return _date(value).weekday()


def get_iso_weekday(value):
    return _date(value).isoweekday()


def get_iso_week(value):
    return _date(value).isocalendar().week


def get_iso_week_year(value):
    return _date(value).isocalendar().year


def get_day_of_year(value):
    return _date(value).toordinal() - date(value.year, 1, 1).toordinal() + 1


def get_day_of_month(value):
    return get_day(value)


def get_day_of_quarter(value):
    return calendar_day_distance(start_of_quarter(value), value) + 1


def get_quarter(value):
    return (_date(value).month - 1) // 3 + 1


def get_half_year(value):
    return (_date(value).month - 1) // 6 + 1


def get_days_in_month(value, month=None):
    if type(value) is date:
        if month is not None:
            raise TypeError("A date already supplies its month.")
        return monthrange(value.year, value.month)[1]
    return monthrange(_year(value), _month(month))[1]


def get_days_in_quarter(value, quarter=None):
    if type(value) is date:
        if quarter is not None:
            raise TypeError("A date already supplies its quarter.")
        year, quarter = value.year, get_quarter(value)
    else:
        year = _year(value)
        if not 1 <= _integer(quarter, "quarter") <= 4:
            raise ValueError("quarter must lie in 1..4.")
    first = (quarter - 1) * 3 + 1
    return sum(monthrange(year, month)[1] for month in range(first, first + 3))


def get_days_in_year(value):
    return 366 if is_leap_year(value) else 365


def get_weeks_in_iso_year(value):
    """Weeks in the supplied ISO year; a date supplies its Gregorian year field."""
    return date(_year(value), 12, 28).isocalendar().week


def add_days(value, days, *, overflow="raise"):
    return _ordinal(_date(value).toordinal() + _integer(days, "days"), overflow)


def subtract_days(value, days, *, overflow="raise"):
    return add_days(value, -_integer(days, "days"), overflow=overflow)


def add_weeks(value, weeks, *, overflow="raise"):
    return add_days(value, 7 * _integer(weeks, "weeks"), overflow=overflow)


def add_months(value, months, *, end_of_month=EndOfMonthPolicy.CLAMP, overflow="raise"):
    """Displace a month index. Clamp, reject an absent day, or preserve month ends.

    Each call uses its input as the anchor. For a non-drifting sequence use
    monthly_schedule(..., mode='anchored'), which always uses the original date.
    Out-of-domain overflow='clamp' saturates at date.min/date.max.
    """
    value, months = _date(value), _integer(months, "months")
    policy = EndOfMonthPolicy.from_wire(
        getattr(end_of_month, "alignment", end_of_month)
    )
    if policy == EndOfMonthPolicy.BUSINESS_MONTH_END:
        raise ValueError(
            "Business month ends belong to business_days, not Gregorian arithmetic."
        )
    overflow = _overflow(overflow)
    index = (value.year - 1) * 12 + value.month - 1 + months
    if not 0 <= index < 9999 * 12:
        if overflow == "raise":
            raise DateOverflowError("Month displacement exceeds Gregorian date bounds.")
        return date.min if index < 0 else date.max
    year, month = divmod(index, 12)
    year, month = year + 1, month + 1
    last = monthrange(year, month)[1]
    if policy == EndOfMonthPolicy.REJECT and value.day > last:
        raise InvalidOffsetError("Target month does not contain the anchor day.")
    day = (
        last
        if policy == EndOfMonthPolicy.PRESERVE and is_month_end(value)
        else min(value.day, last)
    )
    return date(year, month, day)


def add_quarters(value, quarters, **policies):
    return add_months(value, 3 * _integer(quarters, "quarters"), **policies)


def add_half_years(value, half_years, **policies):
    return add_months(value, 6 * _integer(half_years, "half_years"), **policies)


def add_years(
    value, years, *, leap_day_policy=None, end_of_month=None, overflow="raise"
):
    """Calendar-relative year displacement with explicit missing-leap-day policy.

    Missing 29 February requires leap_day_policy=clamp/roll_forward/preserve/
    reject/skip (or an explicit existing end_of_month policy). skip returns None.
    With no explicit policy an absent leap day raises; ordinary dates retain
    their month/day. Out-of-domain overflow is separate and never becomes skip.
    """
    value, years = _date(value), _integer(years, "years")
    if leap_day_policy is not None and end_of_month is not None:
        raise ValueError("Select leap_day_policy or end_of_month, not both.")
    if leap_day_policy is None:
        target_year = value.year + years
        if (
            end_of_month is None
            and is_leap_day(value)
            and 1 <= target_year <= 9999
            and not isleap(target_year)
        ):
            raise InvalidOffsetError(
                "Missing leap-day target requires an explicit leap_day_policy."
            )
        return add_months(
            value,
            years * 12,
            end_of_month="clamp" if end_of_month is None else end_of_month,
            overflow=overflow,
        )
    policy = getattr(leap_day_policy, "value", leap_day_policy)
    policy = {
        "preserve_month_end": "preserve",
        "skip_recurrence": "skip",
        "raise": "reject",
    }.get(policy, policy)
    if policy not in ("clamp", "roll_forward", "preserve", "reject", "skip"):
        raise ValueError("Unknown leap-day displacement policy.")
    if policy in ("clamp", "preserve", "reject"):
        return add_months(value, years * 12, end_of_month=policy, overflow=overflow)
    if policy == "skip":
        try:
            return add_months(
                value, years * 12, end_of_month="reject", overflow=overflow
            )
        except InvalidOffsetError:
            return None
    result = add_months(value, years * 12, end_of_month="clamp", overflow=overflow)
    if (
        is_leap_day(value)
        and 1 <= value.year + years <= 9999
        and not isleap(value.year + years)
    ):
        return add_days(result, 1, overflow=overflow)
    return result


def shift_date(
    value,
    *,
    years=0,
    half_years=0,
    quarters=0,
    months=0,
    weeks=0,
    days=0,
    end_of_month=None,
    leap_day_policy=None,
    overflow="raise",
):
    """Combine relative month units once, then add the combined weeks/days."""
    count = (
        12 * _integer(years, "years")
        + 6 * _integer(half_years, "half_years")
        + 3 * _integer(quarters, "quarters")
        + _integer(months, "months")
    )
    day_count = 7 * _integer(weeks, "weeks") + _integer(days, "days")
    if leap_day_policy is not None and count % 12:
        raise ValueError("leap_day_policy requires a whole-year month displacement.")
    if leap_day_policy is not None or years != 0 and count % 12 == 0:
        shifted = add_years(
            value,
            count // 12,
            leap_day_policy=leap_day_policy,
            end_of_month=end_of_month,
            overflow=overflow,
        )
    else:
        shifted = add_months(
            value,
            count,
            end_of_month="clamp" if end_of_month is None else end_of_month,
            overflow=overflow,
        )
    if shifted is None:
        return None
    return add_days(shifted, day_count, overflow=overflow)


def replace_date_components(
    value, *, year=None, month=None, day=None, invalid_day="reject"
):
    """Replace explicit components; invalid_day='clamp' clips an absent day only."""
    value = _date(value)
    year, month = (
        _year(value.year if year is None else year),
        _month(value.month if month is None else month),
    )
    day = _integer(value.day if day is None else day, "day")
    if invalid_day not in ("reject", "clamp") or not 1 <= day <= 31:
        raise ValueError(
            "day must lie in 1..31 and invalid_day must be reject or clamp."
        )
    return date(
        year,
        month,
        min(day, monthrange(year, month)[1]) if invalid_day == "clamp" else day,
    )


def calendar_day_distance(start, end):
    return _date(end).toordinal() - _date(start).toordinal()


def month_distance(start, end):
    return (get_year(end) - get_year(start)) * 12 + get_month(end) - get_month(start)


def quarter_distance(start, end):
    return (get_year(end) - get_year(start)) * 4 + get_quarter(end) - get_quarter(start)


def year_distance(start, end):
    return get_year(end) - get_year(start)


def iter_monthly_dates(
    anchor,
    count,
    *,
    step=1,
    mode="anchored",
    end_of_month=EndOfMonthPolicy.CLAMP,
    overflow="raise",
):
    """Yield count dates INCLUDING anchor; anchored and repeated rolls are explicit."""
    anchor, count, step = (
        _date(anchor),
        _integer(count, "count"),
        _integer(step, "step"),
    )
    if count < 0 or step == 0 or mode not in ("anchored", "repeated"):
        raise ValueError(
            "count must be nonnegative, step nonzero, and mode anchored or repeated."
        )
    # Validate policies even for an empty schedule.
    add_months(anchor, 0, end_of_month=end_of_month, overflow=overflow)
    current = anchor
    for index in range(count):
        if index:
            current = add_months(
                anchor if mode == "anchored" else current,
                index * step if mode == "anchored" else step,
                end_of_month=end_of_month,
                overflow=overflow,
            )
        yield current


def monthly_schedule(anchor, count, **policies):
    """Materialise at most 100000 dates; iter_monthly_dates is the streaming API."""
    if not 0 <= _integer(count, "count") <= 100_000:
        raise ValueError("Materialised schedules support at most 100000 dates.")
    return tuple(iter_monthly_dates(anchor, count, **policies))


def _week_start(value):
    if not 0 <= _integer(value, "week_start") <= 6:
        raise ValueError("week_start must lie in 0..6, Monday first.")
    return value


def start_of_week(value, *, week_start=0):
    value = _date(value)
    return add_days(value, -((value.weekday() - _week_start(week_start)) % 7))


def end_of_week(value, *, week_start=0):
    value = _date(value)
    return add_days(value, 6 - ((value.weekday() - _week_start(week_start)) % 7))


def start_of_iso_week(value):
    return start_of_week(value, week_start=0)


def end_of_iso_week(value):
    return end_of_week(value, week_start=0)


def start_of_month(value):
    return _date(value).replace(day=1)


def end_of_month(value):
    return _date(value).replace(day=get_days_in_month(value))


def start_of_quarter(value):
    return _date(value).replace(month=(get_quarter(value) - 1) * 3 + 1, day=1)


def end_of_quarter(value):
    month = get_quarter(value) * 3
    return date(value.year, month, get_days_in_month(value.year, month))


def start_of_half_year(value):
    return _date(value).replace(month=(get_half_year(value) - 1) * 6 + 1, day=1)


def end_of_half_year(value):
    month = get_half_year(value) * 6
    return date(value.year, month, get_days_in_month(value.year, month))


def start_of_year(value):
    return _date(value).replace(month=1, day=1)


def end_of_year(value):
    return _date(value).replace(month=12, day=31)


def _custom_start(value, anchor, months, end_of_month):
    value, anchor, months = _date(value), _date(anchor), _integer(months, "months")
    if months <= 0:
        raise ValueError("Custom month periods require a positive width.")
    index = month_distance(anchor, value) // months
    start = add_months(anchor, index * months, end_of_month=end_of_month)
    if value < start:
        index -= 1
        start = add_months(anchor, index * months, end_of_month=end_of_month)
    return start, index


def start_of_custom_period(
    value, *, anchor, months, end_of_month=EndOfMonthPolicy.CLAMP
):
    """Containing anchored month-grid period; a mid-month anchor retains its day."""
    return _custom_start(value, anchor, months, end_of_month)[0]


def end_of_custom_period(value, *, anchor, months, end_of_month=EndOfMonthPolicy.CLAMP):
    _, index = _custom_start(value, anchor, months, end_of_month)
    return subtract_days(
        add_months(anchor, (index + 1) * months, end_of_month=end_of_month), 1
    )


def exclusive_end(last_included):
    """Convert an inclusive end to an exclusive bound, rejecting date.max."""
    return add_days(last_included, 1)


__all__ = [
    "CIVIL_CALENDAR_SYSTEM",
    "MAX_CIVIL_DATE",
    "MIN_CIVIL_DATE",
    "add_days",
    "add_half_years",
    "add_months",
    "add_quarters",
    "add_weeks",
    "add_years",
    "calendar_day_distance",
    "end_of_custom_period",
    "end_of_half_year",
    "end_of_iso_week",
    "end_of_month",
    "end_of_quarter",
    "end_of_week",
    "end_of_year",
    "exclusive_end",
    "get_day",
    "get_day_of_month",
    "get_day_of_quarter",
    "get_day_of_year",
    "get_days_in_month",
    "get_days_in_quarter",
    "get_days_in_year",
    "get_half_year",
    "get_iso_week",
    "get_iso_week_year",
    "get_iso_weekday",
    "get_month",
    "get_quarter",
    "get_weekday",
    "get_weeks_in_iso_year",
    "get_year",
    "is_half_year_end",
    "is_half_year_start",
    "is_leap_day",
    "is_leap_year",
    "is_month_end",
    "is_month_start",
    "is_quarter_end",
    "is_quarter_start",
    "is_valid_date",
    "is_weekday",
    "is_weekend",
    "is_year_end",
    "is_year_start",
    "iter_monthly_dates",
    "month_distance",
    "monthly_schedule",
    "quarter_distance",
    "replace_date_components",
    "shift_date",
    "start_of_custom_period",
    "start_of_half_year",
    "start_of_iso_week",
    "start_of_month",
    "start_of_quarter",
    "start_of_week",
    "start_of_year",
    "subtract_days",
    "validate_civil_date",
    "year_distance",
]
