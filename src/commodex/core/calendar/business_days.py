"""Bounded business-date arithmetic over explicit calendars and working-week rules.

Ranges default to [start, end). Offsets count eligible dates strictly after or
before the anchor, without pre-rolling it. A zero offset preserves the anchor
by default; zero_policy can instead select any roll convention or 'raise'.
Nearest-date ties default to following. Search bounds are calendar-day distances
for each search, including each step of a business-day offset.
"""
from __future__ import annotations

from bisect import bisect_right
from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from commodex.core.calendar.constants import MAX_BUSINESS_DAY_SEARCH_DAYS, MAX_CALENDAR_OFFSET_DAYS
from commodex.core.calendar.enums import BusinessDayConvention as Convention, EndOfMonthPolicy
from commodex.core.calendar.exceptions import DateOutOfRangeError, DateOverflowError, InvalidOffsetError, NoBusinessDayError
from commodex.core.calendar.types import DateRange, WeekMask, YearMonth, YearQuarter


def _date(value: Any) -> date:
    if type(value) is not date:
        raise TypeError("Supply an exact Gregorian date, not a datetime or another type.")
    return value


def _integer(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{label} must be an integer.")
    return value


def _days(values: Iterable[date]) -> frozenset[date]:
    return frozenset(_date(value) for value in values)


@dataclass(frozen=True, slots=True)
class BusinessDayCalendar:
    """Immutable working-week history and explicit exceptional date sets.

    Each (effective_from, weekmask) change applies inclusively until the next
    change. Working exceptions reopen holidays/weekends. Emergency closures
    close dates; conflicting explicit reopening/closure records are rejected.
    Weekends describe the effective working week, independently of reopenings.
    """
    weekmask: WeekMask = WeekMask.MON_FRI
    holidays: frozenset[date] = frozenset()
    working_days: frozenset[date] = frozenset()
    closures: frozenset[date] = frozenset()
    weekmask_changes: tuple[tuple[date, WeekMask], ...] = ()
    valid_from: date = date.min
    valid_to: date = date.max
    _change_dates: tuple[date, ...] = field(init=False, repr=False)

    def __post_init__(self):
        object.__setattr__(self, 'weekmask', WeekMask.from_spec(self.weekmask))
        for name in ('holidays', 'working_days', 'closures'):
            object.__setattr__(self, name, _days(getattr(self, name)))
        if self.working_days & self.closures:
            raise ValueError("Working-day exceptions and emergency closures conflict.")
        changes = tuple(sorted(((_date(day), WeekMask.from_spec(mask)) for day, mask in self.weekmask_changes), key=lambda item: item[0]))
        if len({day for day, _ in changes}) != len(changes):
            raise ValueError("Historical weekmask effective dates must be unique.")
        object.__setattr__(self, 'weekmask_changes', changes)
        object.__setattr__(self, '_change_dates', tuple(day for day, _ in changes))
        if _date(self.valid_from) > _date(self.valid_to):
            raise ValueError("Calendar valid_from must not exceed valid_to.")

    def _check(self, day):
        _date(day)
        if not self.valid_from <= day <= self.valid_to:
            raise DateOutOfRangeError("Date lies outside the business calendar's validity range.")

    def weekmask_for_date(self, day: date) -> WeekMask:
        self._check(day)
        index = bisect_right(self._change_dates, day)
        return self.weekmask_changes[index - 1][1] if index else self.weekmask

    def is_holiday(self, day: date) -> bool:
        self._check(day)
        return day not in self.working_days and (day in self.holidays or day in self.closures)

    def is_business_day(self, day: date) -> bool:
        mask = self.weekmask_for_date(day)
        return day in self.working_days or (day not in self.closures and day not in self.holidays
                                            and mask.is_working_weekday(day.weekday()))

    def adjust(self, value: date, convention=Convention.FOLLOWING, *, max_search_days=MAX_BUSINESS_DAY_SEARCH_DAYS) -> date:
        return adjust_business_day(value, convention, self, max_search_days=max_search_days)

    def offset(self, value: date, days: int, *, zero_policy='unadjusted', max_search_days=MAX_BUSINESS_DAY_SEARCH_DAYS) -> date:
        return add_business_days(value, days, self, zero_policy=zero_policy, max_search_days=max_search_days)


class _Engine:
    def __init__(self, calendar=None, *, weekmask=None, holidays=(), working_days=(), closures=(), weekmask_changes=()):
        self.calendar = calendar
        if calendar is not None and (weekmask is not None or weekmask_changes):
            raise ValueError("Supply a calendar or working-week rules, not both.")
        self.rules = BusinessDayCalendar(weekmask=WeekMask.MON_FRI if weekmask is None else weekmask,
            holidays=holidays, working_days=working_days, closures=closures, weekmask_changes=weekmask_changes)
        self.source = getattr(calendar, 'definition', calendar)
        self.lower = _date(getattr(self.source, 'valid_from', date.min))
        upper = getattr(self.source, 'valid_to', None)
        self.upper = date.max if upper is None else _date(upper)
        if self.lower > self.upper:
            raise ValueError("Calendar validity range is inverted.")
        self.predicate = getattr(calendar, 'is_business_day', None)
        if calendar is not None and not callable(self.predicate):
            if not callable(calendar):
                raise TypeError("Calendar must provide is_business_day() or be a date predicate.")
            self.predicate = calendar

    def check(self, day):
        _date(day)
        if not self.lower <= day <= self.upper:
            raise DateOutOfRangeError("Date lies outside the calendar's validity range.")

    def mask(self, day):
        self.check(day)
        if self.calendar is None:
            return self.rules.weekmask_for_date(day)
        method = getattr(self.calendar, 'weekmask_for_date', None) or getattr(self.source, 'weekmask_for_date', None)
        if callable(method):
            return WeekMask.from_spec(method(day))
        mask = getattr(self.source, 'weekmask', None)
        if mask is None:
            raise TypeError("Weekend classification requires an effective weekmask.")
        return WeekMask.from_spec(mask)

    def eligible(self, day):
        self.check(day)
        if day in self.rules.closures:
            return False
        if day in self.rules.working_days:
            return True
        if day in self.rules.holidays:
            return False
        return bool(self.predicate(day)) if self.calendar is not None else self.rules.is_business_day(day)

    def holiday(self, day):
        self.check(day)
        if day in self.rules.working_days:
            return False
        if day in self.rules.holidays or day in self.rules.closures:
            return True
        if self.calendar is None:
            return False
        method = getattr(self.calendar, 'is_holiday', None)
        if not callable(method):
            raise TypeError("Holiday classification requires is_holiday(), not merely business-day eligibility.")
        return bool(method(day))


def is_business_day(day: date, calendar=None, **rules) -> bool:
    return _Engine(calendar, **rules).eligible(day)


def is_holiday(day: date, calendar=None, **rules) -> bool:
    return _Engine(calendar, **rules).holiday(day)


def is_weekend(day: date, calendar=None, **rules) -> bool:
    return not _Engine(calendar, **rules).mask(day).is_working_weekday(day.weekday())


def _limit(value):
    if _integer(value, 'max_search_days') <= 0:
        raise InvalidOffsetError("max_search_days must be positive.")
    return value


def _seek(day, engine, direction, limit, include=False):
    if type(include) is not bool:
        raise TypeError("include_start must be a bool.")
    engine.check(day)
    ordinal = day.toordinal()
    for distance in range(0 if include else 1, limit + 1):
        candidate = ordinal + direction * distance
        if not engine.lower.toordinal() <= candidate <= engine.upper.toordinal():
            break
        resolved = date.fromordinal(candidate)
        if engine.eligible(resolved):
            return resolved
    raise NoBusinessDayError(f"No business day found within {limit} calendar days of {day} in the requested direction.")


def next_business_day(day: date, calendar=None, *, include_start=False,
                       max_search_days=MAX_BUSINESS_DAY_SEARCH_DAYS, **rules) -> date:
    return _seek(day, _Engine(calendar, **rules), 1, _limit(max_search_days), include_start)


def previous_business_day(day: date, calendar=None, *, include_start=False,
                           max_search_days=MAX_BUSINESS_DAY_SEARCH_DAYS, **rules) -> date:
    return _seek(day, _Engine(calendar, **rules), -1, _limit(max_search_days), include_start)


def _nearest(day, engine, limit, tie_break):
    if tie_break not in {'following', 'preceding'}:
        raise ValueError("tie_break must be following or preceding.")
    engine.check(day)
    if engine.eligible(day):
        return day
    directions = (1, -1) if tie_break == 'following' else (-1, 1)
    for distance in range(1, limit + 1):
        for direction in directions:
            ordinal = day.toordinal() + direction * distance
            if engine.lower.toordinal() <= ordinal <= engine.upper.toordinal():
                candidate = date.fromordinal(ordinal)
                if engine.eligible(candidate):
                    return candidate
    raise NoBusinessDayError(f"No business day found within {limit} calendar days on either side of {day}.")


def nearest_business_day(day: date, calendar=None, *, tie_break='following',
                          max_search_days=MAX_BUSINESS_DAY_SEARCH_DAYS, **rules) -> date:
    return _nearest(day, _Engine(calendar, **rules), _limit(max_search_days), tie_break)


def _adjust(day, engine, convention, limit, tie_break='following'):
    if tie_break not in {'following', 'preceding'}:
        raise ValueError("tie_break must be following or preceding.")
    engine.check(day)
    convention = Convention.from_wire(convention)
    if convention == Convention.UNADJUSTED or engine.eligible(day):
        return day
    if convention == Convention.NEAREST:
        return _nearest(day, engine, limit, tie_break)
    direction = -1 if convention in {Convention.PRECEDING, Convention.MODIFIED_PRECEDING} else 1
    if convention in {Convention.FOLLOWING, Convention.PRECEDING}:
        return _seek(day, engine, direction, limit)
    # Modified rolls search only their permitted month/half-month before
    # switching direction, including at calendar/date validity boundaries.
    boundary = date(day.year, day.month, 1 if direction < 0 else monthrange(day.year, day.month)[1])
    if convention == Convention.HALF_MONTH_MODIFIED_FOLLOWING and day.day <= 15:
        boundary = date(day.year, day.month, 15)
    distance_to_boundary = abs((boundary - day).days)
    available = (engine.upper - day).days if direction > 0 else (day - engine.lower).days
    permitted = min(distance_to_boundary, available)
    for step in range(1, min(limit, permitted) + 1):
        candidate = date.fromordinal(day.toordinal() + direction * step)
        if engine.eligible(candidate):
            return candidate
    if limit < permitted:
        raise NoBusinessDayError("Modified roll reached max_search_days before its period boundary.")
    if available < distance_to_boundary:
        raise NoBusinessDayError("Calendar coverage ends before the modified-roll period boundary.")
    return _seek(day, engine, -direction, limit)


def adjust_business_day(day: date, convention=Convention.FOLLOWING, calendar=None, *,
                        max_search_days=MAX_BUSINESS_DAY_SEARCH_DAYS, tie_break='following', **rules) -> date:
    return _adjust(day, _Engine(calendar, **rules), convention, _limit(max_search_days), tie_break)


def add_business_days(day: date, days: int, calendar=None, *, zero_policy='unadjusted',
                      max_search_days=MAX_BUSINESS_DAY_SEARCH_DAYS, **rules) -> date:
    """Offset without pre-rolling; zero preserves day, rolls, or raises as explicitly selected."""
    count, limit, engine = _integer(days, 'days'), _limit(max_search_days), _Engine(calendar, **rules)
    if abs(count) > MAX_CALENDAR_OFFSET_DAYS:
        raise InvalidOffsetError(f"Business-day offsets are limited to {MAX_CALENDAR_OFFSET_DAYS} steps.")
    engine.check(day)
    if zero_policy != 'raise':
        policy = Convention.from_wire(zero_policy)
    if count == 0:
        if zero_policy == 'raise':
            if not engine.eligible(day):
                raise NoBusinessDayError("Zero offset on a non-business date is prohibited by zero_policy='raise'.")
            return day
        return _adjust(day, engine, policy, limit)
    direction = 1 if count > 0 else -1
    for _ in range(abs(count)):
        day = _seek(day, engine, direction, limit)
    return day


def subtract_business_days(day: date, days: int, calendar=None, **options) -> date:
    return add_business_days(day, -_integer(days, 'days'), calendar, **options)


def _span(start, end):
    if isinstance(start, DateRange):
        if end is not None:
            raise TypeError("A DateRange already supplies both endpoints.")
        return start.start, start.end
    _date(start)
    _date(end)
    if start > end:
        raise ValueError("Business-date ranges require start <= end; use business_day_distance for signed counts.")
    return start, end


def _range(start, end, engine, include_start, include_end):
    if type(include_start) is not bool or type(include_end) is not bool:
        raise TypeError("Endpoint inclusion flags must be bools.")
    a, b = _span(start, end)
    for ordinal in range(a.toordinal() + (not include_start), b.toordinal() + include_end):
        day = date.fromordinal(ordinal)
        if engine.eligible(day):
            yield day


def business_date_range(start: date | DateRange, end: date | None = None, calendar=None, *,
                         include_start=True, include_end=False, **rules) -> tuple[date, ...]:
    return tuple(_range(start, end, _Engine(calendar, **rules), include_start, include_end))


def business_days_between(start: date | DateRange, end: date | None = None, calendar=None, *,
                          include_start=True, include_end=False, **rules) -> int:
    return sum(1 for _ in _range(start, end, _Engine(calendar, **rules), include_start, include_end))


def business_day_distance(start: date, end: date, calendar=None, **options) -> int:
    """Signed half-open count on [earlier, later); reversing endpoints negates it."""
    _date(start)
    _date(end)
    sign = (start < end) - (start > end)
    return sign * business_days_between(min(start, end), max(start, end), calendar, **options)


def _period_bounds(period):
    if isinstance(period, DateRange):
        if period.is_empty():
            raise NoBusinessDayError("An empty period contains no business dates.")
        return period.start, date.fromordinal(period.end.toordinal() - 1)
    if isinstance(period, YearMonth):
        return date(period.year, period.month, 1), date(period.year, period.month, monthrange(period.year, period.month)[1])
    if isinstance(period, YearQuarter):
        first, last = (period.quarter - 1) * 3 + 1, period.quarter * 3
        return date(period.year, first, 1), date(period.year, last, monthrange(period.year, last)[1])
    year = _integer(period, 'period year')
    return date(year, 1, 1), date(year, 12, 31)


def _nth(period, n, engine):
    index = _integer(n, 'n')
    if index == 0:
        raise InvalidOffsetError("n is one-indexed and cannot be zero.")
    first, last = _period_bounds(period)
    ordinals = range(first.toordinal(), last.toordinal() + 1) if index > 0 else range(last.toordinal(), first.toordinal() - 1, -1)
    remaining = abs(index)
    for ordinal in ordinals:
        day = date.fromordinal(ordinal)
        if engine.eligible(day):
            remaining -= 1
            if remaining == 0:
                return day
    raise NoBusinessDayError(f"Period has fewer than {abs(index)} business days.")


def nth_business_day(period: DateRange | YearMonth | YearQuarter | int, n: int, calendar=None, **rules) -> date:
    """One-indexed eligible day; negative n counts backwards from the period end."""
    return _nth(period, n, _Engine(calendar, **rules))


def first_business_day(period, calendar=None, **rules) -> date:
    return nth_business_day(period, 1, calendar, **rules)


def last_business_day(period, calendar=None, **rules) -> date:
    return nth_business_day(period, -1, calendar, **rules)


def _month(year, month):
    if type(year) is date or isinstance(year, YearMonth):
        if month is not None:
            raise ValueError("Month is already supplied by the date/YearMonth.")
        return YearMonth(year.year, year.month)
    return YearMonth(year, month)


def _quarter(year, quarter):
    if type(year) is date or isinstance(year, (YearQuarter, YearMonth)):
        if quarter is not None:
            raise ValueError("Quarter is already supplied by the date/period.")
        return YearQuarter(year.year, year.quarter if isinstance(year, YearQuarter) else (year.month - 1) // 3 + 1)
    return YearQuarter(year, quarter)


def _year(value):
    return value.year if type(value) is date or isinstance(value, (YearMonth, YearQuarter)) else _integer(value, 'year')


def first_business_day_of_month(year, month=None, calendar=None, **rules):
    return first_business_day(_month(year, month), calendar, **rules)


def last_business_day_of_month(year, month=None, calendar=None, **rules):
    return last_business_day(_month(year, month), calendar, **rules)


def nth_business_day_of_month(year, month=None, n=1, calendar=None, **rules):
    return nth_business_day(_month(year, month), n, calendar, **rules)


def first_business_day_of_quarter(year, quarter=None, calendar=None, **rules):
    return first_business_day(_quarter(year, quarter), calendar, **rules)


def last_business_day_of_quarter(year, quarter=None, calendar=None, **rules):
    return last_business_day(_quarter(year, quarter), calendar, **rules)


def nth_business_day_of_quarter(year, quarter=None, n=1, calendar=None, **rules):
    return nth_business_day(_quarter(year, quarter), n, calendar, **rules)


def first_business_day_of_year(year, calendar=None, **rules):
    return first_business_day(_year(year), calendar, **rules)


def last_business_day_of_year(year, calendar=None, **rules):
    return last_business_day(_year(year), calendar, **rules)


def nth_business_day_of_year(year, n=1, calendar=None, **rules):
    return nth_business_day(_year(year), n, calendar, **rules)


def is_month_end(day: date) -> bool:
    return _date(day).day == monthrange(day.year, day.month)[1]


def is_quarter_end(day: date) -> bool:
    return is_month_end(day) and day.month % 3 == 0


def is_year_end(day: date) -> bool:
    return _date(day).month == 12 and day.day == 31


def is_business_month_end(day: date, calendar=None, **rules) -> bool:
    engine = _Engine(calendar, **rules)
    return engine.eligible(day) and day == _nth(YearMonth(day.year, day.month), -1, engine)


def is_business_quarter_end(day: date, calendar=None, **rules) -> bool:
    engine = _Engine(calendar, **rules)
    return engine.eligible(day) and day == _nth(YearQuarter(day.year, (day.month - 1) // 3 + 1), -1, engine)


def is_business_year_end(day: date, calendar=None, **rules) -> bool:
    engine = _Engine(calendar, **rules)
    return engine.eligible(day) and day == _nth(day.year, -1, engine)


def add_calendar_months(day: date, months: int, calendar=None, *, end_of_month=EndOfMonthPolicy.CLAMP,
                         convention=Convention.UNADJUSTED, max_search_days=MAX_BUSINESS_DAY_SEARCH_DAYS, **rules) -> date:
    """Shift calendar indices, then apply the explicitly selected date roll.

    CLAMP retains day-of-month where possible; REJECT refuses missing days;
    PRESERVE keeps Gregorian month ends. BUSINESS_MONTH_END preserves a source
    business month end as the destination's last eligible date, otherwise clamps.
    """
    _date(day)
    offset = _integer(months, 'months')
    policy = EndOfMonthPolicy.from_wire(end_of_month)
    limit, engine = _limit(max_search_days), _Engine(calendar, **rules)
    engine.check(day)
    y, m = divmod((day.year - 1) * 12 + day.month - 1 + offset, 12)
    year, month = y + 1, m + 1
    if not 1 <= year <= 9999:
        raise DateOverflowError("Calendar-month shift exceeds Gregorian date bounds.")
    last = monthrange(year, month)[1]
    if policy == EndOfMonthPolicy.REJECT and day.day > last:
        raise InvalidOffsetError("Destination month does not contain the original day-of-month.")
    if policy == EndOfMonthPolicy.BUSINESS_MONTH_END and engine.eligible(day) and day == _nth(YearMonth(day.year, day.month), -1, engine):
        target = _nth(YearMonth(year, month), -1, engine)
    else:
        target = date(year, month, last if policy == EndOfMonthPolicy.PRESERVE and is_month_end(day) else min(day.day, last))
    return _adjust(target, engine, convention, limit)


def add_calendar_quarters(day: date, quarters: int, calendar=None, **options) -> date:
    return add_calendar_months(day, 3 * _integer(quarters, 'quarters'), calendar, **options)


def add_calendar_years(day: date, years: int, calendar=None, **options) -> date:
    return add_calendar_months(day, 12 * _integer(years, 'years'), calendar, **options)


__all__ = (
    'BusinessDayCalendar', 'is_business_day', 'is_holiday', 'is_weekend', 'next_business_day',
    'previous_business_day', 'adjust_business_day', 'add_business_days', 'subtract_business_days',
    'business_days_between', 'business_date_range', 'business_day_distance', 'nearest_business_day',
    'nth_business_day', 'first_business_day', 'last_business_day', 'first_business_day_of_month',
    'last_business_day_of_month', 'nth_business_day_of_month', 'first_business_day_of_quarter',
    'last_business_day_of_quarter', 'nth_business_day_of_quarter', 'first_business_day_of_year',
    'last_business_day_of_year', 'nth_business_day_of_year', 'add_calendar_months', 'add_calendar_quarters',
    'add_calendar_years', 'is_month_end', 'is_business_month_end', 'is_quarter_end',
    'is_business_quarter_end', 'is_year_end', 'is_business_year_end',
)
