"""Leap-day policies, proleptic civil dates and distinct calendar-data horizons."""

from datetime import date

import pytest

from commodex.core.calendar import calendar_days as c
from commodex.core.calendar import constants, validation
from commodex.core.calendar import recurrence as r
from commodex.core.calendar.enums import CalendarStatus, VerificationStatus
from commodex.core.calendar.exceptions import (
    CalendarCoverageError,
    DateOutOfRangeError,
    DateOverflowError,
    InvalidOffsetError,
    UnconfirmedCalendarError,
)
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    DateRange,
    WeekMask,
)

LEAP = date(2028, 2, 29)


@pytest.mark.parametrize(
    "year,leap,days",
    [
        (1900, False, 365),
        (1996, True, 366),
        (2000, True, 366),
        (2024, True, 366),
        (2026, False, 365),
        (2028, True, 366),
        (2100, False, 365),
        (2200, False, 365),
        (2300, False, 365),
        (2400, True, 366),
    ],
)
def test_requested_gregorian_century_examples(year, leap, days):
    assert c.is_leap_year(year) is leap
    assert c.get_days_in_year(year) == days
    assert c.get_days_in_month(year, 2) == (29 if leap else 28)


def test_leap_formula_over_entire_supported_civil_domain():
    for year in range(1, 10000):
        expected = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
        assert c.is_leap_year(year) is expected


@pytest.mark.parametrize(
    "policy,expected",
    [
        ("clamp", date(2029, 2, 28)),
        ("roll_forward", date(2029, 3, 1)),
        ("preserve", date(2029, 2, 28)),
        ("preserve_month_end", date(2029, 2, 28)),
        ("skip", None),
        ("skip_recurrence", None),
    ],
)
def test_explicit_leap_day_displacement_policies(policy, expected):
    assert c.add_years(LEAP, 1, leap_day_policy=policy) == expected
    assert c.shift_date(LEAP, years=1, leap_day_policy=policy) == expected


def test_absent_leap_day_rejects_without_an_explicit_policy():
    for calculate in (
        lambda: c.add_years(LEAP, 1),
        lambda: c.shift_date(LEAP, years=1),
        lambda: c.add_years(LEAP, 1, leap_day_policy="reject"),
    ):
        with pytest.raises(InvalidOffsetError):
            calculate()
    assert c.add_years(LEAP, 1, end_of_month="clamp") == date(2029, 2, 28)
    assert c.add_years(LEAP, 4) == date(2032, 2, 29)
    assert c.add_years(date(2028, 2, 28), 1) == date(2029, 2, 28)
    assert c.add_years(date(2027, 2, 28), 1, leap_day_policy="preserve") == LEAP
    assert c.add_years(LEAP, -1, leap_day_policy="roll_forward") == date(2027, 3, 1)


def test_annual_recurrence_roll_and_skip_do_not_change_the_original_anchor():
    with pytest.raises(InvalidOffsetError):
        r.generate_annual_schedule(LEAP, date(2032, 2, 29))
    skipped = r.generate_annual_schedule(
        LEAP, date(2032, 2, 29), invalid_date="skip", include_boundaries=False
    )
    assert skipped == (LEAP, date(2032, 2, 29))
    rolled = r.generate_annual_schedule(
        LEAP, date(2032, 2, 29), invalid_date="roll_forward", include_boundaries=False
    )
    assert rolled == (
        LEAP,
        date(2029, 3, 1),
        date(2030, 3, 1),
        date(2031, 3, 1),
        date(2032, 2, 29),
    )
    backward = r.generate_backward_schedule(
        date(2029, 3, 1),
        date(2032, 2, 29),
        r.AnnualRecurrence(invalid_date="roll_forward"),
        stub="none",
    )
    assert backward == rolled[1:]
    preserved = r.generate_annual_schedule(
        LEAP, date(2032, 2, 29), end_of_month="preserve", include_boundaries=False
    )
    assert preserved[1] == date(2029, 2, 28) and preserved[-1] == date(2032, 2, 29)


def test_month_quarter_half_year_and_year_boundaries():
    for year in (1900, 2000, 2027, 2028, 2100, 2400):
        for month in range(1, 13):
            first = date(year, month, 1)
            last = c.end_of_month(first)
            assert c.get_day(last) == c.get_days_in_month(first)
            assert c.is_month_end(last) and c.is_month_start(first)
            assert c.is_quarter_end(last) == (month in (3, 6, 9, 12))
            assert c.is_half_year_end(last) == (month in (6, 12))
            assert c.is_year_end(last) == (month == 12)
    assert c.add_days(date(2028, 2, 28), 1) == LEAP
    assert c.add_days(LEAP, 1) == date(2028, 3, 1)
    assert c.add_days(date(2029, 2, 28), 1) == date(2029, 3, 1)
    assert c.add_days(date(2028, 12, 31), 1) == date(2029, 1, 1)
    assert (
        c.get_iso_week_year(date(2021, 1, 1)) == 2020
        and c.get_iso_week(date(2021, 1, 1)) == 53
    )


def test_civil_dates_are_proleptic_and_do_not_silently_follow_regional_reforms():
    assert (
        constants.CIVIL_CALENDAR_SYSTEM
        == c.CIVIL_CALENDAR_SYSTEM
        == "proleptic_gregorian"
    )
    assert constants.MIN_CIVIL_YEAR == 1 and constants.MAX_CIVIL_YEAR == 9999
    assert c.validate_civil_date(date.min) == date.min
    assert c.validate_civil_date(date.max) == date.max
    assert c.validate_civil_date(date(1500, 2, 28)) == date(1500, 2, 28)
    assert not c.is_valid_date(1500, 2, 29)  # Do not reinterpret as Julian.
    assert c.add_days(date(1582, 10, 4), 1) == date(1582, 10, 5)
    assert c.add_days(date(1752, 9, 2), 1) == date(1752, 9, 3)
    # Legacy calendar-data validation starts later; that does not change dates.
    assert constants.MIN_SUPPORTED_DATE == date(1583, 1, 1)
    with pytest.raises(DateOutOfRangeError):
        validation.validate_date(date(1500, 2, 28))
    assert validation.validate_date(date(1500, 2, 28), min_date=date.min) == date(
        1500, 2, 28
    )


def fixture_calendar(status=CalendarStatus.CONFIRMED):
    # Synthetic policy-branch inputs, not evidence of independently verified schedules.
    return CalendarDefinition(
        "BUSINESS.SYNTHETIC",
        "Synthetic coverage fixture",
        "business",
        "UTC",
        WeekMask.MON_FRI,
        (),
        (),
        (),
        date(2010, 1, 1),
        date(2035, 12, 31),
        "1",
        CalendarProvenance(
            "Synthetic validation metadata",
            status=status,
            verification_status=VerificationStatus.INDEPENDENTLY_VERIFIED,
        ),
    )


def test_calendar_coverage_is_independent_of_representable_civil_dates():
    cal = fixture_calendar()
    confirmed = DateRange(date(2027, 1, 1), date(2029, 1, 1))
    assert (
        validation.validate_date(
            LEAP, calendar=cal, confirmed_range=confirmed, require_confirmed=True
        )
        == LEAP
    )
    assert c.validate_civil_date(date(2030, 1, 1)) == date(2030, 1, 1)
    with pytest.raises(CalendarCoverageError):
        validation.validate_date(
            date(2030, 1, 1),
            calendar=cal,
            confirmed_range=confirmed,
            require_confirmed=True,
        )
    with pytest.raises(DateOutOfRangeError):
        validation.validate_date(date(2009, 12, 31), calendar=cal)
    with pytest.raises(DateOutOfRangeError):
        validation.validate_date(date(2036, 1, 1), calendar=cal)
    with pytest.raises(UnconfirmedCalendarError):
        validation.validate_date(
            LEAP,
            calendar=fixture_calendar(CalendarStatus.PROJECTED),
            require_confirmed=True,
        )
    assert (
        validation.validate_date(
            LEAP,
            calendar=fixture_calendar(CalendarStatus.PROJECTED),
            require_confirmed=True,
            policy="research",
        )
        == LEAP
    )


def test_underflow_overflow_are_not_converted_to_skipped_recurrences():
    for calculate in (
        lambda: c.add_days(date.min, -1),
        lambda: c.add_days(date.max, 1),
        lambda: c.add_years(date.max, 1, leap_day_policy="skip"),
        lambda: c.add_years(date.min, -1, leap_day_policy="roll_forward"),
    ):
        with pytest.raises(DateOverflowError):
            calculate()
    assert (
        c.add_years(LEAP, 10**30, leap_day_policy="roll_forward", overflow="clamp")
        == date.max
    )
    assert (
        c.end_of_year(date.max)
        == c.end_of_quarter(date.max)
        == c.end_of_half_year(date.max)
        == date.max
    )


@pytest.mark.parametrize(
    "calculate",
    [
        lambda: c.add_years(LEAP, True),
        lambda: c.add_years(LEAP, 1.5),
        lambda: c.add_years(LEAP, 1, leap_day_policy="guess"),
        lambda: c.add_years(LEAP, 1, leap_day_policy="clamp", end_of_month="preserve"),
        lambda: c.shift_date(LEAP, months=1, leap_day_policy="skip"),
        lambda: c.shift_date(LEAP, years=1, leap_day_policy="skip", days=True),
        lambda: c.validate_civil_date(LEAP, minimum=date(2030, 1, 1)),
        lambda: c.validate_civil_date(LEAP, minimum=date.max, maximum=date.min),
        lambda: r.AnnualRecurrence(invalid_date="roll_forward", end_of_month="reject"),
    ],
)
def test_invalid_boundary_policy_inputs_are_rejected(calculate):
    with pytest.raises((TypeError, ValueError)):
        calculate()
