"""Gregorian boundaries, ISO week years, signed shifts and anchor preservation."""

from datetime import date, datetime

import pytest

from commodex.core.calendar import calendar_days as c
from commodex.core.calendar.exceptions import DateOverflowError, InvalidOffsetError
from commodex.core.calendar.policies import DateOverflowPolicy, MonthEndPolicy
from commodex.core.calendar.types import WeekMask


@pytest.mark.parametrize(
    "args,expected",
    [
        ((date(2024, 2, 29),), True),
        ((2024, 2, 29), True),
        ((2023, 2, 29), False),
        ((1900, 2, 29), False),
        ((2000, 2, 29), True),
        ((0, 1, 1), False),
        ((10000, 1, 1), False),
        ((True, 1, 1), False),
        ((2024, 1, True), False),
        ((datetime(2024, 1, 1),), False),
        (("2024-01-01",), False),
        ((2024, 1, None), False),
    ],
)
def test_date_validity_without_coercion(args, expected):
    assert c.is_valid_date(*args) is expected


def test_gregorian_century_rules_and_400_year_cycle():
    assert not c.is_leap_year(1900) and c.is_leap_year(2000)
    assert c.is_leap_year(date(2024, 1, 1)) and not c.is_leap_year(2100)
    assert c.is_leap_day(date(2024, 2, 29)) and not c.is_leap_day(date(2024, 2, 28))
    assert sum(c.get_days_in_year(year) for year in range(2000, 2400)) == 146097
    assert sum(c.is_leap_year(year) for year in range(2000, 2400)) == 97
    assert sum(c.get_weeks_in_iso_year(year) == 53 for year in range(2000, 2400)) == 71
    for year in range(2000, 2400):
        assert sum(
            c.get_days_in_quarter(year, quarter) for quarter in range(1, 5)
        ) == c.get_days_in_year(year)


def test_explicit_nonstandard_weekends():
    friday, saturday, sunday = date(2027, 1, 8), date(2027, 1, 9), date(2027, 1, 10)
    assert c.is_weekday(friday) and c.is_weekend(saturday) and c.is_weekend(sunday)
    assert c.is_weekend(friday, WeekMask.SUN_THU)
    assert c.is_weekday(sunday, "1111001")
    assert not c.is_weekend(saturday, WeekMask.ALL_DAYS)
    assert c.is_weekend(friday, "0000000")


@pytest.mark.parametrize(
    "day,week,year,weekday",
    [
        (date(2015, 12, 31), 53, 2015, 4),
        (date(2016, 1, 1), 53, 2015, 5),
        (date(2019, 12, 30), 1, 2020, 1),
        (date(2021, 1, 3), 53, 2020, 7),
        (date(2021, 1, 4), 1, 2021, 1),
    ],
)
def test_iso_week_year_edges(day, week, year, weekday):
    assert c.get_iso_week(day) == week
    assert c.get_iso_week_year(day) == year
    assert c.get_iso_weekday(day) == weekday
    assert c.get_weekday(day) == weekday - 1
    assert c.get_weeks_in_iso_year(year) in (52, 53)


def test_components_and_lengths():
    day = date(2024, 6, 30)
    assert (c.get_year(day), c.get_month(day), c.get_day(day)) == (2024, 6, 30)
    assert c.get_day_of_month(day) == 30 and c.get_day_of_year(day) == 182
    assert (
        c.get_day_of_quarter(day) == 91
        and c.get_quarter(day) == 2
        and c.get_half_year(day) == 1
    )
    assert c.get_days_in_month(day) == 30 and c.get_days_in_month(2024, 2) == 29
    assert c.get_days_in_quarter(date(2024, 2, 1)) == 91
    assert c.get_days_in_quarter(2023, 1) == 90
    assert c.get_days_in_year(day) == 366 and c.get_days_in_year(2023) == 365
    assert (
        c.get_quarter(date(2027, 12, 31)) == 4
        and c.get_half_year(date(2027, 7, 1)) == 2
    )


@pytest.mark.parametrize(
    "name,yes,no",
    [
        ("is_month_start", date(2027, 2, 1), date(2027, 2, 2)),
        ("is_month_end", date(2024, 2, 29), date(2024, 2, 28)),
        ("is_quarter_start", date(2027, 4, 1), date(2027, 5, 1)),
        ("is_quarter_end", date(2027, 3, 31), date(2027, 2, 28)),
        ("is_half_year_start", date(2027, 7, 1), date(2027, 4, 1)),
        ("is_half_year_end", date(2027, 6, 30), date(2027, 3, 31)),
        ("is_year_start", date(2027, 1, 1), date(2027, 2, 1)),
        ("is_year_end", date(2027, 12, 31), date(2027, 11, 30)),
    ],
)
def test_identification(name, yes, no):
    predicate = getattr(c, name)
    assert predicate(yes) and not predicate(no)


def test_signed_calendar_arithmetic_and_distances():
    day = date(2027, 1, 31)
    assert c.add_days(day, -31) == date(2026, 12, 31)
    assert c.subtract_days(day, -1) == date(2027, 2, 1)
    assert c.add_weeks(day, -2) == date(2027, 1, 17)
    assert c.add_months(day, 1) == date(2027, 2, 28)
    assert c.add_months(day, -1) == date(2026, 12, 31)
    assert c.add_quarters(day, 1) == date(2027, 4, 30)
    assert c.add_half_years(day, 1) == date(2027, 7, 31)
    assert c.add_years(date(2024, 2, 29), 1, leap_day_policy="clamp") == date(
        2025, 2, 28
    )
    assert c.shift_date(day, months=1, days=1) == date(2027, 3, 1)
    assert (
        c.shift_date(
            day, years=1, half_years=-2, quarters=1, months=-3, weeks=1, days=-7
        )
        == day
    )
    assert c.calendar_day_distance(date(2024, 2, 28), date(2024, 3, 1)) == 2
    assert c.month_distance(date(2027, 1, 31), date(2027, 2, 1)) == 1
    assert c.quarter_distance(date(2027, 3, 31), date(2027, 4, 1)) == 1
    assert c.year_distance(date(2026, 12, 31), date(2027, 1, 1)) == 1
    for distance in (
        c.calendar_day_distance,
        c.month_distance,
        c.quarter_distance,
        c.year_distance,
    ):
        assert distance(day, date(2028, 6, 1)) == -distance(date(2028, 6, 1), day)


def test_month_policy_and_anchored_vs_repeated_schedule():
    jan = date(2027, 1, 31)
    assert c.monthly_schedule(jan, 4) == (
        jan,
        date(2027, 2, 28),
        date(2027, 3, 31),
        date(2027, 4, 30),
    )
    assert c.monthly_schedule(jan, 4, mode="repeated") == (
        jan,
        date(2027, 2, 28),
        date(2027, 3, 28),
        date(2027, 4, 28),
    )
    assert c.monthly_schedule(jan, 4, mode="repeated", end_of_month="preserve")[
        -1
    ] == date(2027, 4, 30)
    assert c.add_months(
        date(2027, 2, 28), 1, end_of_month=MonthEndPolicy("preserve")
    ) == date(2027, 3, 31)
    with pytest.raises(InvalidOffsetError):
        c.add_months(jan, 1, end_of_month="reject")
    with pytest.raises(ValueError):
        c.add_months(jan, 1, end_of_month="business_month_end")
    assert c.monthly_schedule(jan, 0) == ()
    assert c.monthly_schedule(jan, 2, step=-1) == (jan, date(2026, 12, 31))
    assert c.monthly_schedule(jan, 2, step=12)[-1] == date(2028, 1, 31)


def test_month_roundtrip_where_anchor_day_exists():
    for month in range(1, 13):
        original = date(2027, month, 15)
        for offset in (-25, -1, 0, 1, 25):
            shifted = c.add_months(original, offset, end_of_month="reject")
            assert c.add_months(shifted, -offset, end_of_month="reject") == original


def test_controlled_replacement():
    day = date(2024, 2, 29)
    assert c.replace_date_components(day, year=2025, invalid_day="clamp") == date(
        2025, 2, 28
    )
    assert c.replace_date_components(day, month=1, day=31) == date(2024, 1, 31)
    with pytest.raises(ValueError):
        c.replace_date_components(day, year=2025)
    with pytest.raises(ValueError):
        c.replace_date_components(day, day=0, invalid_day="clamp")


def test_period_ends_are_consistently_inclusive():
    day = date(2027, 5, 19)
    assert (c.start_of_week(day), c.end_of_week(day)) == (
        date(2027, 5, 17),
        date(2027, 5, 23),
    )
    assert (c.start_of_week(day, week_start=6), c.end_of_week(day, week_start=6)) == (
        date(2027, 5, 16),
        date(2027, 5, 22),
    )
    assert c.start_of_iso_week(date(2021, 1, 1)) == date(2020, 12, 28)
    assert c.end_of_iso_week(date(2021, 1, 1)) == date(2021, 1, 3)
    assert (c.start_of_month(day), c.end_of_month(day)) == (
        date(2027, 5, 1),
        date(2027, 5, 31),
    )
    assert (c.start_of_quarter(day), c.end_of_quarter(day)) == (
        date(2027, 4, 1),
        date(2027, 6, 30),
    )
    assert (c.start_of_half_year(day), c.end_of_half_year(day)) == (
        date(2027, 1, 1),
        date(2027, 6, 30),
    )
    assert (c.start_of_year(day), c.end_of_year(day)) == (
        date(2027, 1, 1),
        date(2027, 12, 31),
    )
    assert c.exclusive_end(c.end_of_month(day)) == date(2027, 6, 1)
    assert (
        c.end_of_year(date.max)
        == c.end_of_month(date.max)
        == c.end_of_quarter(date.max)
        == c.end_of_half_year(date.max)
        == date.max
    )


def test_custom_anchored_periods_without_drift():
    anchor = date(2027, 1, 31)
    assert c.start_of_custom_period(date(2027, 3, 30), anchor=anchor, months=1) == date(
        2027, 2, 28
    )
    assert c.end_of_custom_period(date(2027, 3, 30), anchor=anchor, months=1) == date(
        2027, 3, 30
    )
    assert c.start_of_custom_period(date(2027, 3, 31), anchor=anchor, months=1) == date(
        2027, 3, 31
    )
    assert c.start_of_custom_period(date(2026, 12, 1), anchor=anchor, months=1) == date(
        2026, 11, 30
    )
    assert c.end_of_custom_period(date(2026, 12, 1), anchor=anchor, months=1) == date(
        2026, 12, 30
    )
    assert c.start_of_custom_period(
        date(2027, 7, 1), anchor=date(2027, 4, 1), months=12
    ) == date(2027, 4, 1)


def test_date_bounds_and_explicit_saturation():
    for calculate in (
        lambda: c.add_days(date.max, 1),
        lambda: c.add_weeks(date.min, -1),
        lambda: c.add_months(date.min, -1),
        lambda: c.add_years(date.max, 1),
        lambda: c.exclusive_end(date.max),
        lambda: c.start_of_week(date.min, week_start=6),
    ):
        with pytest.raises(DateOverflowError):
            calculate()
    assert c.add_days(date.max, 10**100, overflow="clamp") == date.max
    assert (
        c.add_months(date.min, -(10**100), overflow=DateOverflowPolicy("clamp"))
        == date.min
    )
    assert c.add_months(date.max, 1, overflow="clamp") == date.max


@pytest.mark.parametrize(
    "calculate",
    [
        lambda: c.add_days(date(2027, 1, 1), True),
        lambda: c.is_leap_year(True),
        lambda: c.is_leap_year(0),
        lambda: c.get_days_in_month(2027, 13),
        lambda: c.get_days_in_month(date(2027, 1, 1), 2),
        lambda: c.get_days_in_quarter(2027, 5),
        lambda: c.get_days_in_quarter(date(2027, 1, 1), 1),
        lambda: c.add_months(date(2027, 1, 1), 0, overflow="ignore"),
        lambda: c.get_day(datetime(2027, 1, 1)),
        lambda: c.start_of_week(date(2027, 1, 1), week_start=7),
        lambda: c.monthly_schedule(date(2027, 1, 1), -1),
        lambda: c.monthly_schedule(date(2027, 1, 1), 100001),
        lambda: c.monthly_schedule(date(2027, 1, 1), 1, step=0),
        lambda: c.monthly_schedule(date(2027, 1, 1), 1, mode="guess"),
        lambda: c.start_of_custom_period(
            date(2027, 1, 1), anchor=date(2027, 1, 1), months=0
        ),
    ],
)
def test_invalid_inputs_are_rejected(calculate):
    with pytest.raises((TypeError, ValueError)):
        calculate()
