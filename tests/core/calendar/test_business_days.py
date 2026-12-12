"""Business arithmetic against independent day enumeration and explicit roll cases."""

from dataclasses import FrozenInstanceError
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from commodex.core.calendar import business_days as b
from commodex.core.calendar.enums import BusinessDayConvention as C
from commodex.core.calendar.enums import EndOfMonthPolicy as E
from commodex.core.calendar.exceptions import (
    DateOutOfRangeError,
    DateOverflowError,
    InvalidOffsetError,
    NoBusinessDayError,
)
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarOverride,
    CalendarProvenance,
    CalendarSnapshot,
    DateRange,
    UTCTimestamp,
    WeekMask,
    YearMonth,
    YearQuarter,
)

JAN31 = date(2026, 1, 31)


@pytest.mark.parametrize(
    "convention,expected",
    [
        (C.UNADJUSTED, JAN31),
        (C.FOLLOWING, date(2026, 2, 2)),
        (C.MODIFIED_FOLLOWING, date(2026, 1, 30)),
        (C.PRECEDING, date(2026, 1, 30)),
        (C.MODIFIED_PRECEDING, date(2026, 1, 30)),
        (C.NEAREST, date(2026, 1, 30)),
    ],
)
def test_requested_january_adjustment_example(convention, expected):
    assert b.adjust_business_day(JAN31, convention) == expected
    assert b.adjust_business_day(date(2026, 1, 30), convention) == date(2026, 1, 30)


def test_modified_preceding_half_month_and_nearest_tie_contracts():
    assert b.adjust_business_day(date(2026, 2, 1), C.MODIFIED_PRECEDING) == date(
        2026, 2, 2
    )
    assert b.adjust_business_day(
        date(2026, 2, 15), C.HALF_MONTH_MODIFIED_FOLLOWING
    ) == date(2026, 2, 13)
    assert b.adjust_business_day(
        date(2026, 2, 14), C.HALF_MONTH_MODIFIED_FOLLOWING
    ) == date(2026, 2, 13)
    assert b.adjust_business_day(
        date(2026, 2, 21), C.HALF_MONTH_MODIFIED_FOLLOWING
    ) == date(2026, 2, 23)
    assert b.adjust_business_day(date(2026, 2, 7), C.MODIFIED_FOLLOWING) == date(
        2026, 2, 9
    )
    assert b.adjust_business_day(date(2026, 2, 8), C.MODIFIED_PRECEDING) == date(
        2026, 2, 6
    )
    holiday = date(2026, 1, 7)
    assert b.nearest_business_day(holiday, holidays=[holiday]) == date(2026, 1, 8)
    assert b.nearest_business_day(
        holiday, holidays=[holiday], tie_break="preceding"
    ) == date(2026, 1, 6)
    assert b.nearest_business_day(date(2026, 1, 8)) == date(2026, 1, 8)
    for function in (b.nearest_business_day, b.adjust_business_day):
        with pytest.raises(ValueError):
            function(holiday, tie_break="arbitrary")


def test_working_week_history_and_exceptional_working_weekends():
    calendar = b.BusinessDayCalendar(
        weekmask=WeekMask.SUN_THU,
        weekmask_changes=[(date(2026, 1, 1), WeekMask.MON_FRI)],
        holidays=[date(2026, 1, 5)],
        working_days=[date(2026, 1, 3), date(2026, 1, 5)],
        closures=[date(2026, 1, 6)],
    )
    assert calendar.weekmask_for_date(date(2025, 12, 31)) == WeekMask.SUN_THU
    assert calendar.weekmask_for_date(date(2026, 1, 1)) == WeekMask.MON_FRI
    assert b.is_weekend(date(2025, 12, 26), calendar)
    assert not b.is_weekend(date(2025, 12, 28), calendar)
    assert not b.is_business_day(date(2025, 12, 26), calendar)
    assert b.is_business_day(date(2025, 12, 28), calendar)
    assert b.is_weekend(date(2026, 1, 3), calendar)
    assert b.is_business_day(date(2026, 1, 3), calendar)
    assert b.is_business_day(date(2026, 1, 5), calendar)
    assert not b.is_holiday(date(2026, 1, 5), calendar)
    assert b.is_holiday(date(2026, 1, 6), calendar)
    assert not b.is_business_day(date(2026, 1, 6), calendar)
    assert not b.is_weekend(date(2026, 1, 6), calendar)
    with pytest.raises(FrozenInstanceError):
        calendar.holidays = frozenset()
    assert b.next_business_day(date(2026, 1, 2), calendar) == date(2026, 1, 3)
    assert b.next_business_day(date(2026, 1, 3), calendar) == date(2026, 1, 5)
    assert b.next_business_day(date(2026, 1, 5), calendar) == date(2026, 1, 7)
    assert calendar.adjust(date(2026, 1, 6)) == date(2026, 1, 7)
    assert calendar.offset(date(2026, 1, 5), 1) == date(2026, 1, 7)


def test_rule_overlays_are_explicit_and_dont_infer_holidays_from_weekends():
    day = date(2026, 1, 5)
    assert not b.is_holiday(JAN31)
    assert b.is_holiday(day, holidays=[day])
    assert b.is_holiday(day, closures=[day])
    assert not b.is_holiday(day, holidays=[day], working_days=[day])
    assert not b.is_business_day(day, holidays=[day])
    assert not b.is_business_day(day, closures=[day])
    assert b.is_business_day(JAN31, working_days=[JAN31])
    assert not b.is_holiday(JAN31, working_days=[JAN31])
    assert b.is_weekend(day, weekmask="0000000")
    assert b.is_business_day(day, calendar=lambda d: d.day == 5)
    with pytest.raises(TypeError, match="effective weekmask"):
        b.is_weekend(day, calendar=lambda d: True)
    with pytest.raises(TypeError, match="Holiday classification"):
        b.is_holiday(day, calendar=lambda d: False)
    source = SimpleNamespace(
        weekmask=WeekMask.MON_FRI,
        is_business_day=lambda d: True,
        is_holiday=lambda d: False,
    )
    assert not b.is_weekend(day, source)
    assert not b.is_holiday(day, source)
    assert b.is_weekend(
        JAN31,
        calendar=SimpleNamespace(definition=source, is_business_day=lambda d: False),
    )


def test_offsets_do_not_pre_roll_and_zero_policy_is_explicit():
    assert b.next_business_day(JAN31) == date(2026, 2, 2)
    assert b.previous_business_day(JAN31) == date(2026, 1, 30)
    assert b.next_or_same_business_day(date(2026, 2, 2)) == date(2026, 2, 2)
    assert b.previous_or_same_business_day(date(2026, 1, 30)) == date(2026, 1, 30)
    assert b.add_business_days(JAN31, 1) == date(2026, 2, 2)
    assert b.add_business_days(JAN31, -1) == date(2026, 1, 30)
    assert b.subtract_business_days(JAN31, 1) == date(2026, 1, 30)
    assert b.subtract_business_days(JAN31, -1) == date(2026, 2, 2)
    assert b.add_business_days(JAN31, 0) == JAN31
    assert b.add_business_days(JAN31, 0, zero_policy="following") == date(2026, 2, 2)
    assert b.add_business_days(JAN31, 0, zero_policy=C.MODIFIED_FOLLOWING) == date(
        2026, 1, 30
    )
    with pytest.raises(NoBusinessDayError, match="Zero offset"):
        b.add_business_days(JAN31, 0, zero_policy="raise")
    assert b.add_business_days(date(2026, 1, 30), 0, zero_policy="raise") == date(
        2026, 1, 30
    )
    holidays = [date(2026, 2, day) for day in (2, 3, 4, 5, 6)]
    assert b.add_business_days(JAN31, 1, holidays=iter(holidays)) == date(2026, 2, 9)


@settings(max_examples=60, deadline=None)
@given(
    offset=st.integers(-100, 100),
    extra_closed=st.sets(st.integers(0, 365), max_size=15),
)
def test_offsets_match_independent_scalar_enumeration(offset, extra_closed):
    anchor = date(2026, 7, 1)
    holidays = {date(2026, 1, 1) + timedelta(days=n) for n in extra_closed}
    expected, remaining = anchor, abs(offset)
    while remaining:
        expected += timedelta(days=1 if offset > 0 else -1)
        if expected.weekday() < 5 and expected not in holidays:
            remaining -= 1
    assert b.add_business_days(anchor, offset, holidays=holidays) == expected


@pytest.mark.parametrize("include_start", [False, True])
@pytest.mark.parametrize("include_end", [False, True])
def test_ranges_and_counts_share_inclusion_semantics(include_start, include_end):
    start, end = date(2026, 1, 5), date(2026, 1, 9)
    dates = tuple(
        date.fromordinal(n)
        for n in range(
            start.toordinal() + (not include_start), end.toordinal() + include_end
        )
    )
    options = {"include_start": include_start, "include_end": include_end}
    assert b.business_date_range(start, end, **options) == dates
    assert b.business_days_between(start, end, **options) == len(dates)
    assert b.business_date_range(DateRange(start, end), **options) == dates
    assert b.business_day_distance(start, end) == 4
    assert b.business_day_distance(end, start) == -4
    with pytest.raises(ValueError, match="fixed half-open"):
        b.business_day_distance(start, end, **options)
    assert b.business_days_between(start, start, **options) == int(
        include_start and include_end
    )


def test_default_half_open_and_boundaries_do_not_overflow():
    assert b.business_days_between(date(2026, 1, 5), date(2026, 1, 12)) == 5
    assert b.business_day_distance(JAN31, date(2026, 2, 2)) == 0
    assert b.business_day_distance(JAN31, JAN31) == 0
    with pytest.raises(ValueError, match="fixed half-open"):
        b.business_day_distance(date(2026, 1, 5), date(2026, 1, 5), include_end=True)
    assert b.business_date_range(
        date.max, date.max, include_end=True, weekmask=WeekMask.ALL_DAYS
    ) == (date.max,)
    assert b.business_date_range(date.min, date.min) == ()
    assert (
        b.previous_or_same_business_day(date.min, weekmask=WeekMask.ALL_DAYS)
        == date.min
    )
    assert b.next_or_same_business_day(date.max, weekmask=WeekMask.ALL_DAYS) == date.max
    for function, anchor in [
        (b.next_business_day, date.max),
        (b.previous_business_day, date.min),
    ]:
        with pytest.raises(NoBusinessDayError):
            function(anchor, max_search_days=10)
    assert b.nearest_business_day(date.min, closures=[date.min]) == date(1, 1, 2)
    assert b.nearest_business_day(date.max, closures=[date.max]) < date.max


def test_empty_calendars_stop_at_declared_search_bound():
    calls = []

    def closed(day):
        calls.append(day)
        return False

    for operation in (
        b.next_business_day,
        b.previous_business_day,
        b.nearest_business_day,
    ):
        calls.clear()
        with pytest.raises(NoBusinessDayError):
            operation(JAN31, calendar=closed, max_search_days=3)
        assert len(calls) <= 7
    assert (
        b.business_days_between(date(2026, 1, 1), date(2026, 2, 1), weekmask="0000000")
        == 0
    )
    with pytest.raises(NoBusinessDayError):
        b.first_business_day(YearMonth(2026, 1), weekmask="0000000")
    with pytest.raises(NoBusinessDayError):
        b.adjust_business_day(
            date(2026, 1, 5),
            C.MODIFIED_FOLLOWING,
            weekmask="0000000",
            max_search_days=2,
        )
    with pytest.raises(NoBusinessDayError):
        b.adjust_business_day(JAN31, C.MODIFIED_FOLLOWING, weekmask="0000000")


def test_calendar_validity_bounds_and_source_failures_are_respected():
    calendar = b.BusinessDayCalendar(valid_from=date(2026, 1, 1), valid_to=JAN31)
    assert b.business_days_between(date(2026, 1, 1), date(2026, 2, 1), calendar) == 22
    assert b.adjust_business_day(JAN31, C.MODIFIED_FOLLOWING, calendar) == date(
        2026, 1, 30
    )
    with pytest.raises(NoBusinessDayError):
        b.next_business_day(JAN31, calendar)
    with pytest.raises(DateOutOfRangeError):
        b.is_business_day(date(2025, 12, 31), calendar)
    with pytest.raises(DateOutOfRangeError):
        calendar.is_holiday(date(2026, 2, 1))
    partial = b.BusinessDayCalendar(
        weekmask="0000000", valid_from=date(2026, 1, 1), valid_to=date(2026, 1, 15)
    )
    with pytest.raises(NoBusinessDayError, match="coverage ends"):
        b.adjust_business_day(date(2026, 1, 5), C.MODIFIED_FOLLOWING, partial)

    def fail(day):
        raise RuntimeError("calendar source unavailable")

    with pytest.raises(RuntimeError, match="source unavailable"):
        b.next_business_day(JAN31, calendar=fail)


def test_period_selectors_support_months_quarters_years_and_reverse_ordinals():
    assert b.first_business_day_of_month(2026, 1) == date(2026, 1, 1)
    assert b.last_business_day_of_month(JAN31) == date(2026, 1, 30)
    assert b.nth_business_day_of_month(YearMonth(2026, 1), n=3) == date(2026, 1, 5)
    assert b.nth_business_day_of_month(2026, 1, n=-2) == date(2026, 1, 29)
    assert b.first_business_day_of_quarter(2026, 1) == date(2026, 1, 1)
    assert b.last_business_day_of_quarter(YearQuarter(2026, 1)) == date(2026, 3, 31)
    assert b.nth_business_day_of_quarter(YearMonth(2026, 2), n=3) == date(2026, 1, 5)
    assert b.first_business_day_of_year(2026) == date(2026, 1, 1)
    assert b.last_business_day_of_year(JAN31) == date(2026, 12, 31)
    assert b.nth_business_day_of_year(YearQuarter(2026, 2), n=3) == date(2026, 1, 5)
    assert b.first_business_day(DateRange(date(2026, 1, 3), date(2026, 1, 7))) == date(
        2026, 1, 5
    )
    assert (
        b.last_business_day(YearMonth(9999, 12), weekmask=WeekMask.ALL_DAYS) == date.max
    )
    for period in (YearMonth(2026, 1), DateRange.empty()):
        with pytest.raises(NoBusinessDayError):
            b.nth_business_day(period, 100)
    with pytest.raises(InvalidOffsetError):
        b.nth_business_day(2026, 0)


def test_calendar_and_business_period_end_classifications():
    assert b.is_month_end(JAN31) and not b.is_business_month_end(JAN31)
    assert b.is_business_month_end(date(2026, 1, 30))
    assert not b.is_business_month_end(date(2026, 1, 29))
    assert b.is_quarter_end(date(2026, 3, 31)) and not b.is_quarter_end(JAN31)
    assert b.is_business_quarter_end(date(2026, 3, 31))
    assert not b.is_business_quarter_end(date(2026, 3, 28))
    assert not b.is_business_quarter_end(date(2026, 1, 30))
    assert b.is_year_end(date(2026, 12, 31)) and not b.is_year_end(JAN31)
    assert b.is_business_year_end(date(2026, 12, 31))
    assert not b.is_business_year_end(date(2026, 12, 26))
    assert not b.is_business_year_end(JAN31)


def test_calendar_relative_offsets_define_month_end_preservation():
    assert b.add_calendar_months(JAN31, 1) == date(2026, 2, 28)
    assert b.add_calendar_months(date(2026, 2, 28), 1) == date(2026, 3, 28)
    assert b.add_calendar_months(date(2026, 2, 28), 1, end_of_month=E.PRESERVE) == date(
        2026, 3, 31
    )
    assert b.add_calendar_months(
        date(2026, 1, 30), 1, end_of_month=E.BUSINESS_MONTH_END
    ) == date(2026, 2, 27)
    assert b.add_calendar_months(
        date(2026, 1, 29), 1, end_of_month=E.BUSINESS_MONTH_END
    ) == date(2026, 2, 28)
    assert b.add_calendar_months(JAN31, 1, end_of_month=E.BUSINESS_MONTH_END) == date(
        2026, 2, 28
    )
    assert b.add_calendar_months(JAN31, 1, convention=C.MODIFIED_FOLLOWING) == date(
        2026, 2, 27
    )
    assert b.add_calendar_months(date(2026, 1, 15), -1) == date(2025, 12, 15)
    assert b.add_calendar_quarters(JAN31, 1) == date(2026, 4, 30)
    assert b.add_calendar_quarters(JAN31, -1) == date(2025, 10, 31)
    assert b.add_calendar_years(date(2024, 2, 29), 1) == date(2025, 2, 28)
    assert b.add_calendar_years(date(2024, 2, 29), 4, end_of_month=E.REJECT) == date(
        2028, 2, 29
    )
    with pytest.raises(InvalidOffsetError):
        b.add_calendar_months(JAN31, 1, end_of_month=E.REJECT)
    for day, offset in [(date.min, -1), (date.max, 1)]:
        with pytest.raises(DateOverflowError):
            b.add_calendar_months(day, offset)
    assert b.add_calendar_months(date.max, 0) == date.max
    holidays = (value for value in [date(2026, 1, 30), date(2026, 2, 27)])
    assert b.add_calendar_months(
        date(2026, 1, 29), 1, end_of_month=E.BUSINESS_MONTH_END, holidays=holidays
    ) == date(2026, 2, 26)
    assert b.is_business_month_end(
        date(2026, 1, 29), holidays=iter([date(2026, 1, 30)])
    )


@pytest.mark.parametrize("bad", [True, 1.5, "1"])
def test_numeric_parameters_require_actual_integers(bad):
    for operation in (
        b.add_business_days,
        b.subtract_business_days,
        b.add_calendar_months,
        b.add_calendar_quarters,
        b.add_calendar_years,
    ):
        with pytest.raises(TypeError):
            operation(JAN31, bad)
    with pytest.raises(TypeError):
        b.next_business_day(JAN31, max_search_days=bad)


def test_invalid_configuration_and_parameters_are_rejected():
    for operation in (
        b.is_business_day,
        b.is_holiday,
        b.is_weekend,
        b.is_month_end,
        b.is_year_end,
    ):
        with pytest.raises(TypeError):
            operation(datetime(2026, 1, 1))
    for options in (
        {"working_days": [JAN31], "closures": [JAN31]},
        {"weekmask_changes": [(JAN31, WeekMask.MON_FRI), (JAN31, WeekMask.ALL_DAYS)]},
        {"valid_from": date(2027, 1, 1), "valid_to": JAN31},
    ):
        with pytest.raises(ValueError):
            b.BusinessDayCalendar(**options)
    with pytest.raises(ValueError):
        b.is_business_day(
            JAN31, calendar=b.BusinessDayCalendar(), weekmask=WeekMask.ALL_DAYS
        )
    with pytest.raises(TypeError):
        b.is_business_day(JAN31, calendar=object())
    with pytest.raises(TypeError):
        b.is_business_day(
            JAN31,
            calendar=SimpleNamespace(valid_to=False, is_business_day=lambda day: True),
        )
    with pytest.raises(ValueError):
        b.is_business_day(
            JAN31, calendar=SimpleNamespace(valid_from=date(2027, 1, 1), valid_to=JAN31)
        )
    with pytest.raises(InvalidOffsetError):
        b.next_business_day(JAN31, max_search_days=0)
    with pytest.raises(TypeError):
        b.next_business_day(JAN31, include_start=1)
    with pytest.raises(InvalidOffsetError):
        b.add_business_days(JAN31, 10**20)
    with pytest.raises(ValueError):
        b.add_business_days(JAN31, 0, zero_policy="guess")
    with pytest.raises(TypeError):
        b.business_days_between(JAN31, JAN31, include_end=1)
    with pytest.raises(ValueError):
        b.business_days_between(date(2026, 2, 1), JAN31)
    with pytest.raises(TypeError):
        b.business_date_range(DateRange(JAN31, date(2026, 2, 1)), date(2026, 2, 2))
    with pytest.raises(ValueError):
        b.first_business_day_of_month(JAN31, 2)
    with pytest.raises(ValueError):
        b.first_business_day_of_quarter(JAN31, 2)


def test_versioned_definition_and_snapshot_overrides_preserve_point_in_time_rules():
    closure = CalendarOverride(
        date(2026, 1, 7),
        "synthetic emergency closure",
        published_at=UTCTimestamp.from_iso("2026-01-06T12:00:00Z"),
    )
    reopening = CalendarOverride(
        date(2026, 1, 10),
        "synthetic working weekend",
        override_type="reopening",
        published_at=UTCTimestamp.from_iso("2026-01-09T12:00:00Z"),
    )
    definition = CalendarDefinition(
        calendar_id="SYNTHETIC_BUSINESS",
        name="Synthetic test calendar",
        calendar_type="business",
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=(),
        session_templates=(),
        overrides=(closure, reopening),
        valid_from=date(2026, 1, 1),
        valid_to=None,
        version="test-1",
        provenance=CalendarProvenance(
            "synthetic test data", verification_status="synthetic"
        ),
    )
    old = CalendarSnapshot(
        definition,
        UTCTimestamp.from_iso("2026-01-05T12:00:00Z"),
        (),
        "synthetic-snapshot",
    )
    assert b.is_business_day(date(2026, 1, 7), old)
    assert not b.is_business_day(date(2026, 1, 7), definition)
    assert b.is_holiday(date(2026, 1, 7), definition)
    assert not b.is_holiday(date(2026, 1, 7), old)
    assert not b.is_weekend(date(2026, 1, 7), old)
    assert b.is_weekend(date(2026, 1, 10), definition)
    assert b.is_business_day(date(2026, 1, 10), definition)
    assert b.next_business_day(date(2026, 1, 9), definition) == date(2026, 1, 10)
    assert b.next_business_day(date(2026, 1, 9), old) == date(2026, 1, 12)
    from commodex.core.calendar.durations import business_day_count
    from commodex.core.calendar.protocols import BusinessCalendarProtocol

    assert isinstance(b.BusinessDayCalendar(), BusinessCalendarProtocol)
    span = DateRange(date(2026, 1, 5), date(2026, 1, 12))
    assert (
        business_day_count(span, calendar=definition)
        == b.business_days_between(span, calendar=definition)
        == 5
    )
