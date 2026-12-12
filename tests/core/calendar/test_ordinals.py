"""Contractual ordinals against independent Gregorian grids and calendar engines."""

import calendar
from datetime import UTC, date, datetime, time

import pytest

from commodex.core.calendar import ordinals as o
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.date_rules import InvalidRuleDateError, NthWeekdayRule
from commodex.core.calendar.enums import CalendarStatus
from commodex.core.calendar.exceptions import DateOutOfRangeError, DateOverflowError
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionOverride,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.trading_days import TradingDayPolicy
from commodex.core.calendar.types import (
    CalendarProvenance,
    DateRange,
    UTCTimestamp,
    YearMonth,
    YearQuarter,
)

FEB = YearMonth(2027, 2)
PUB = datetime(2026, 1, 1, tzinfo=UTC)


def test_weekday_ordinals_against_independent_month_grids():
    for year in (1900, 2000, 2024, 2027, 2100, 2400):
        for month in range(1, 13):
            grid = calendar.monthcalendar(year, month)
            for weekday in range(7):
                expected = [
                    date(year, month, row[weekday]) for row in grid if row[weekday]
                ]
                assert o.first_weekday_of_month(year, month, weekday) == expected[0]
                assert o.last_weekday_of_month(year, month, weekday) == expected[-1]
                assert o.count_weekday_occurrences(
                    YearMonth(year, month), weekday=weekday
                ) == len(expected)
                for n, day in enumerate(expected, 1):
                    assert o.nth_weekday_of_month(year, month, weekday, n) == day
                    assert (
                        o.nth_last_weekday_of_month(year, month, weekday, n)
                        == expected[-n]
                    )
                    assert o.weekday_occurrence_in_month(day) == n


def test_requested_weekday_examples_and_quarter_year_ordinal_coverage():
    assert o.nth_weekday_of_month(2027, 3, weekday=2, n=3) == date(2027, 3, 17)
    assert o.nth_last_weekday_of_month(2027, 2, weekday="Friday", n=2) == date(
        2027, 2, 19
    )
    assert o.first_weekday_of_quarter(2027, 1, 2) == date(2027, 1, 6)
    assert o.last_weekday_of_quarter(2027, 1, 2) == date(2027, 3, 31)
    assert o.nth_weekday_of_quarter(2027, 1, 2, 10) == date(2027, 3, 10)
    assert o.first_weekday_of_year(2027, 4) == date(2027, 1, 1)
    assert o.last_weekday_of_year(2027, 4) == date(2027, 12, 31)
    assert o.nth_weekday_of_year(2027, 4, 53) == date(2027, 12, 31)
    assert o.weekday_occurrence_in_year(date(2027, 12, 31)) == 53
    assert o.weekday_occurrence_in_year(date(2024, 2, 29), "Thursday") == 9


def test_all_five_missing_ordinal_policies_are_explicit():
    with pytest.raises(o.InvalidOrdinalError):
        o.nth_weekday(FEB, "Monday", 5)
    assert o.nth_weekday(FEB, 0, 5, invalid="skip") is None
    assert o.nth_weekday(FEB, 0, 5, invalid="clamp") == date(2027, 2, 22)
    assert o.nth_weekday(FEB, 0, 5, invalid="roll_forward") == date(2027, 3, 1)
    assert o.nth_weekday(FEB, 0, 5, invalid="roll_backward") == date(2027, 1, 25)
    assert o.nth_weekday(FEB, 0, -5, invalid="clamp") == date(2027, 2, 1)
    assert o.nth_weekday(FEB, 0, -5, invalid="roll_forward") == date(2027, 3, 1)
    assert o.nth_weekday(FEB, 0, -5, invalid="roll_backward") == date(2027, 1, 25)
    assert o.nth_weekday(FEB, 0, 1, invalid="roll_backward") == date(2027, 2, 1)
    with pytest.raises(o.InvalidOrdinalError):
        o.nth_weekday(DateRange(date(2027, 2, 2), date(2027, 2, 3)), 0, invalid="clamp")


def test_count_endpoint_policies_and_calendar_year_boundaries():
    assert o.count_weekday_occurrences(date(2027, 1, 1), date(2027, 1, 8), 4) == 1
    assert (
        o.count_weekday_occurrences(
            date(2027, 1, 1), date(2027, 1, 8), 4, include_end=True
        )
        == 2
    )
    assert (
        o.count_weekday_occurrences(
            date(2027, 1, 1), date(2027, 1, 8), 4, include_start=False
        )
        == 0
    )
    assert o.count_weekday_occurrences(2027, weekday=4) == 53
    assert o.count_weekday_occurrences(YearQuarter(2027, 1), weekday=2) == 13
    assert o.count_weekday_occurrences(DateRange.empty(date.min), weekday=0) == 0
    assert o.count_weekday_occurrences(9999, weekday=date.max.weekday()) >= 52


def test_strict_relative_weekdays_and_inclusive_options():
    anchor = date(2027, 3, 17)
    assert o.weekday_before(anchor, "Friday") == date(2027, 3, 12)
    assert o.weekday_after(anchor, "Monday") == date(2027, 3, 22)
    assert o.weekday_before(anchor, "Wednesday") == date(2027, 3, 10)
    assert o.weekday_after(anchor, "Wednesday", 2) == date(2027, 3, 31)
    assert o.weekday_after(anchor, 2, include_anchor=True) == anchor
    assert o.weekday_before(anchor, 2, include_anchor=True) == anchor


def test_business_ordinals_predicate_intersections_and_relative_offsets():
    cal = BusinessDayCalendar(holidays=frozenset((date(2027, 1, 6),)))
    assert o.nth_business_day(YearMonth(2027, 1), 5, cal) == date(2027, 1, 8)
    assert o.nth_eligible_day(YearMonth(2027, 1), 2, weekday=2, calendar=cal) == date(
        2027, 1, 20
    )
    assert o.nth_eligible_day(
        YearMonth(2027, 1), 2, lambda day: day.day % 2 == 0
    ) == date(2027, 1, 4)
    assert o.nth_business_day_before(date(2027, 1, 18), 3) == date(2027, 1, 13)
    assert o.nth_business_day_after(date(2027, 1, 15), 5) == date(2027, 1, 22)
    assert o.nth_eligible_day(FEB, 5, weekday=0, invalid="skip") is None
    assert o.nth_eligible_day(FEB, 5, weekday=0, invalid="clamp") == date(2027, 2, 22)
    assert o.nth_eligible_day(FEB, -5, weekday=0, invalid="clamp") == date(2027, 2, 1)
    assert o.nth_eligible_day(FEB, 5, weekday=0, invalid="roll_forward") == date(
        2027, 3, 1
    )
    assert o.nth_eligible_day(FEB, 5, weekday=0, invalid="roll_backward") == date(
        2027, 1, 25
    )


def trading(status=CalendarStatus.CONFIRMED):
    source = CalendarProvenance(
        "Synthetic", published_at=UTCTimestamp(PUB), status=status
    )
    closure = SessionOverride(
        "TRADING.TEST", date(2027, 1, 4), closed=True, provenance=source
    )
    return SessionCalendar(
        "TRADING.TEST",
        "UTC",
        (
            SessionSchedule(
                (SessionTemplate("day", time(9), time(17)),), provenance=source
            ),
        ),
        overrides=(closure,),
    )


def test_trading_ordinals_use_sessions_and_preserve_projection_status():
    cal = trading()
    assert o.nth_trading_day(YearQuarter(2027, 1), 10, cal) == date(2027, 1, 15)
    assert o.nth_trading_day_after(date(2027, 1, 1), 1, cal) == date(2027, 1, 5)
    assert o.nth_trading_day_before(date(2027, 1, 5), 1, cal) == date(2027, 1, 1)
    projected = o.nth_trading_day(
        YearMonth(2027, 1),
        1,
        trading(CalendarStatus.PROJECTED),
        trading_policy=TradingDayPolicy(allow_projected=True),
    )
    assert isinstance(projected, o.OrdinalResult) and projected.is_projected
    assert projected.value == date(2027, 1, 1)
    with pytest.raises(TypeError, match="value"):
        bool(projected)


def test_conditional_weekday_is_not_the_nth_non_holiday_weekday():
    holiday = date(2027, 1, 15)
    cal = BusinessDayCalendar(holidays=frozenset((holiday,)))
    period = YearMonth(2027, 1)
    assert o.nth_eligible_day(period, 3, weekday=4, calendar=cal) == date(2027, 1, 22)
    with pytest.raises(o.InvalidOrdinalError):
        o.conditional_weekday_ordinal(period, 4, 3, calendar=cal)
    assert (
        o.conditional_weekday_ordinal(period, 4, 3, calendar=cal, if_closed="skip")
        is None
    )
    result = o.conditional_weekday_ordinal(
        period, 4, 3, calendar=cal, if_closed="adjust", return_trace=True
    )
    assert result.value == date(2027, 1, 14)
    assert any("closed_date_adjustment" in step.decision for step in result.steps)
    assert o.conditional_weekday_ordinal(period, 4, 2, calendar=cal) == date(2027, 1, 8)


def test_trace_serialisation_and_existing_rule_engine_integration():
    trace = o.nth_weekday(FEB, 0, 5, invalid="skip", return_trace=True)
    assert trace.value is None and trace.invalid_policy == "skip"
    eligible = o.nth_eligible_day(FEB, 2, weekday=0, return_trace=True)
    assert eligible.value == date(2027, 2, 8) and eligible.max_search_days == 366
    assert NthWeekdayRule(2, 3).evaluate(date(2027, 3, 1)) == date(2027, 3, 17)
    with pytest.raises(InvalidRuleDateError):
        NthWeekdayRule(0, 5).evaluate(date(2027, 2, 1))
    from commodex.core.calendar.serialisation import dumps, loads

    assert loads(dumps((trace, eligible))) == (trace, eligible)


def test_predicate_and_calendar_failures_are_not_suppressed_by_skip():
    def broken(day):
        raise RuntimeError("independent backend failure")

    with pytest.raises(RuntimeError, match="backend failure"):
        o.nth_eligible_day(FEB, 1, broken, invalid="skip")
    with pytest.raises(TypeError, match="actual bools"):
        o.nth_eligible_day(FEB, 1, lambda day: 1)
    limited = BusinessDayCalendar(
        valid_from=date(2027, 2, 1), valid_to=date(2027, 2, 2)
    )
    with pytest.raises(DateOutOfRangeError):
        o.nth_business_day(FEB, 10, limited, invalid="skip")


def test_search_budget_and_date_domain_bounds_are_protected():
    with pytest.raises(o.OrdinalSearchError):
        o.nth_eligible_day(FEB, 1, lambda day: False, invalid="skip", max_search_days=2)
    inspected = []

    def closed(day):
        inspected.append(day)
        return False

    with pytest.raises(o.OrdinalSearchError):
        o.nth_eligible_day(
            DateRange(date(2027, 2, 1), date(2027, 2, 3)),
            10**100,
            closed,
            invalid="roll_forward",
            max_search_days=5,
        )
    assert len(inspected) == 7
    for calculate in (
        lambda: o.weekday_before(date.min, date.min.weekday()),
        lambda: o.weekday_after(date.max, date.max.weekday()),
        lambda: o.nth_weekday(FEB, 0, 10**100, invalid="roll_forward"),
    ):
        with pytest.raises(DateOverflowError):
            calculate()


@pytest.mark.parametrize(
    "calculate",
    [
        lambda: o.nth_weekday(FEB, 0, True),
        lambda: o.nth_weekday(FEB, 0, 0),
        lambda: o.nth_weekday(FEB, 0, 1.5),
        lambda: o.nth_weekday(FEB, True),
        lambda: o.nth_weekday(FEB, 7),
        lambda: o.nth_weekday(FEB, 0, invalid="guess"),
        lambda: o.nth_last_weekday_of_month(2027, 2, 0, -1),
        lambda: o.weekday_occurrence_in_month(date(2027, 3, 17), 4),
        lambda: o.nth_eligible_day(FEB, 1, max_search_days=0),
        lambda: o.count_weekday_occurrences(date(2027, 2, 2), date(2027, 2, 1)),
        lambda: o.count_weekday_occurrences(FEB, include_end=1),
    ],
)
def test_invalid_ordinal_inputs_are_rejected(calculate):
    with pytest.raises((TypeError, ValueError)):
        calculate()
