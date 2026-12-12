"""Anchored recurrence, schedule stub geometry and unadjusted-date preservation."""

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from itertools import repeat

import pytest

from commodex.core.calendar import recurrence as r
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.date_rules import (
    CalendarDayOffsetRule,
    RuleCondition,
    RuleContext,
)
from commodex.core.calendar.enums import CalendarStatus
from commodex.core.calendar.exceptions import InvalidOffsetError
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionOverride,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.trading_days import TradingDayPolicy
from commodex.core.calendar.types import CalendarProvenance, UTCTimestamp

JAN = date(2027, 1, 31)
PUB = datetime(2026, 1, 1, tzinfo=UTC)


def test_monthly_grid_never_uses_previously_clamped_or_adjusted_dates():
    expected = (JAN, date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30))
    schedule = r.generate_monthly_schedule(
        JAN, date(2027, 4, 30), stub="none", return_metadata=True
    )
    assert schedule.unadjusted_dates == schedule.adjusted_dates == expected
    assert all(record.is_regular and not record.is_stub for record in schedule.dates)
    adjusted = r.generate_adjusted_schedule(schedule, "preceding")
    assert adjusted.unadjusted_dates == expected
    assert adjusted.adjusted_dates == (
        date(2027, 1, 29),
        date(2027, 2, 26),
        date(2027, 3, 31),
        date(2027, 4, 30),
    )
    again = r.generate_adjusted_schedule(adjusted, "following")
    assert again.unadjusted_dates == expected and again.adjusted_dates[:2] == (
        date(2027, 2, 1),
        date(2027, 3, 1),
    )
    assert again.recurrence == schedule.recurrence and again.stub == schedule.stub


def test_backward_end_of_month_anchor_is_explicit():
    result = r.generate_backward_schedule(
        JAN,
        date(2027, 4, 30),
        r.MonthlyRecurrence(end_of_month="preserve"),
        stub="none",
    )
    assert result == (JAN, date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30))
    assert r.generate_schedule(
        date(2027, 2, 28),
        date(2027, 3, 31),
        r.MonthlyRecurrence(invalid_date="raise", end_of_month="preserve"),
        stub="none",
    )[-1] == date(2027, 3, 31)


@pytest.mark.parametrize(
    "frequency,second",
    [
        ("daily", date(2027, 1, 2)),
        ("weekly", date(2027, 1, 8)),
        ("fortnightly", date(2027, 1, 15)),
        ("monthly", date(2027, 2, 1)),
        ("every_two_months", date(2027, 3, 1)),
        ("quarterly", date(2027, 4, 1)),
        ("every_four_months", date(2027, 5, 1)),
        ("semi-annually", date(2027, 7, 1)),
        ("annually", date(2028, 1, 1)),
    ],
)
def test_all_calendar_frequencies(frequency, second):
    assert r.generate_schedule(date(2027, 1, 1), second, frequency, stub="none") == (
        date(2027, 1, 1),
        second,
    )


def test_custom_intervals_and_named_helpers():
    assert r.generate_schedule(
        date(2027, 1, 1), date(2027, 1, 21), r.FixedIntervalRecurrence(10), stub="none"
    ) == (date(2027, 1, 1), date(2027, 1, 11), date(2027, 1, 21))
    assert (
        len(
            r.generate_schedule(
                date(2027, 1, 1),
                date(2027, 11, 1),
                r.FixedIntervalRecurrence(5, "months"),
                stub="none",
            )
        )
        == 3
    )
    assert len(r.generate_daily_schedule(date(2027, 1, 1), date(2027, 1, 3))) == 3
    assert len(r.generate_weekly_schedule(date(2027, 1, 1), date(2027, 1, 15))) == 3
    assert len(r.generate_quarterly_schedule(date(2027, 1, 1), date(2028, 1, 1))) == 5
    assert len(r.generate_annual_schedule(date(2027, 1, 1), date(2029, 1, 1))) == 3


def test_short_and_long_stub_geometry_in_both_directions():
    start, end = date(2027, 1, 15), date(2027, 5, 31)
    short_final = r.generate_forward_schedule(start, end, return_metadata=True)
    assert short_final.adjusted_dates == (
        start,
        date(2027, 2, 15),
        date(2027, 3, 15),
        date(2027, 4, 15),
        date(2027, 5, 15),
        end,
    )
    assert (
        short_final.dates[-1].is_stub
        and sum(record.is_stub for record in short_final.dates) == 1
    )
    long_final = r.generate_schedule(
        start, end, stub="long_final", return_metadata=True
    )
    assert (
        long_final.adjusted_dates[-2] == date(2027, 4, 15)
        and long_final.dates[-1].is_stub
    )
    short_initial = r.generate_backward_schedule(start, end, return_metadata=True)
    assert (
        short_initial.adjusted_dates[1] == date(2027, 1, 31)
        and short_initial.dates[1].is_stub
    )
    long_initial = r.generate_schedule(
        start, end, stub="long_initial", return_metadata=True
    )
    assert (
        long_initial.adjusted_dates[1] == date(2027, 2, 28)
        and long_initial.dates[1].is_stub
    )
    assert long_initial.dates[0].is_stub is False
    with pytest.raises(ValueError, match="exact boundary alignment"):
        r.generate_schedule(start, end, stub="none")
    with pytest.raises(ValueError, match="adjacent regular period"):
        r.generate_schedule(start, date(2027, 1, 20), stub="long_final")


def test_explicit_and_dual_stubs_are_regular_grid_constraints():
    start, end = date(2027, 1, 5), date(2027, 5, 20)
    first, last = date(2027, 2, 15), date(2027, 4, 15)
    dual = r.generate_schedule(
        start,
        end,
        stub="dual",
        first_regular_date=first,
        last_regular_date=last,
        return_metadata=True,
    )
    assert dual.adjusted_dates == (start, first, date(2027, 3, 15), last, end)
    assert [record.period_index for record in dual.dates if record.is_stub] == [1, 4]
    initial = r.generate_schedule(
        start, date(2027, 5, 15), stub="explicit_initial", first_regular_date=first
    )
    assert initial[:2] == (start, first)
    final = r.generate_schedule(
        date(2027, 1, 15), end, stub="explicit_final", last_regular_date=last
    )
    assert final[-2:] == (last, end)
    with pytest.raises(ValueError):
        r.generate_schedule(
            start,
            end,
            stub="dual",
            first_regular_date=first,
            last_regular_date=date(2027, 4, 16),
        )
    with pytest.raises(ValueError):
        r.generate_schedule(start, end, stub="dual", first_regular_date=first)


def test_missing_month_day_and_nth_weekday_policies():
    with pytest.raises(InvalidOffsetError):
        r.generate_monthly_schedule(JAN, date(2027, 4, 30), invalid_date="raise")
    skipped = r.generate_schedule(
        JAN,
        date(2027, 5, 31),
        r.MonthlyRecurrence(invalid_date="skip"),
        include_boundaries=False,
    )
    assert skipped == (JAN, date(2027, 3, 31), date(2027, 5, 31))
    leap = r.generate_schedule(
        date(2024, 2, 29),
        date(2028, 2, 29),
        r.AnnualRecurrence(invalid_date="skip"),
        include_boundaries=False,
    )
    assert leap == (date(2024, 2, 29), date(2028, 2, 29))
    assert r.generate_nth_weekday_schedule(
        date(2027, 1, 1), date(2027, 4, 30), 0, 5
    ) == (date(2027, 3, 29),)
    last = r.generate_schedule(
        date(2027, 1, 1),
        date(2027, 2, 28),
        r.LastWeekdayRecurrence(weekday=4),
        include_boundaries=False,
    )
    assert last == (date(2027, 1, 29), date(2027, 2, 26))
    ends = r.generate_schedule(
        JAN, date(2027, 4, 30), r.EndOfMonthRecurrence(), stub="none"
    )
    assert ends == (JAN, date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30))


def session_calendar(status=CalendarStatus.CONFIRMED):
    source = CalendarProvenance(
        "Synthetic schedule",
        source_version="1",
        published_at=UTCTimestamp(PUB),
        status=status,
    )
    closure = SessionOverride(
        "TRADING.TEST", date(2027, 1, 1), closed=True, provenance=source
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


def test_business_and_trading_recurrences_use_distinct_eligibility():
    start, end = date(2027, 1, 1), date(2027, 1, 10)
    business = BusinessDayCalendar(holidays=frozenset((date(2027, 1, 4),)))
    assert r.generate_business_day_schedule(start, end, calendar=business) == (
        start,
        date(2027, 1, 5),
        date(2027, 1, 6),
        date(2027, 1, 7),
        date(2027, 1, 8),
    )
    trading = session_calendar()
    assert r.generate_trading_day_schedule(start, end, calendar=trading) == tuple(
        date(2027, 1, day) for day in range(4, 9)
    )
    nth = r.generate_schedule(
        start,
        date(2027, 2, 28),
        r.NthTradingDayRecurrence(n=1),
        include_boundaries=False,
        calendar=trading,
    )
    assert nth == (date(2027, 1, 4), date(2027, 2, 1))
    assert r.generate_nth_business_day_schedule(
        start, date(2027, 2, 28), 2, calendar=business
    ) == (date(2027, 1, 5), date(2027, 2, 2))
    assert r.generate_schedule(
        start,
        date(2027, 2, 28),
        r.LastBusinessDayRecurrence(),
        include_boundaries=False,
        calendar=business,
    ) == (date(2027, 1, 29), date(2027, 2, 26))
    assert r.generate_schedule(
        start,
        date(2027, 2, 28),
        r.LastTradingDayRecurrence(),
        include_boundaries=False,
        calendar=trading,
    ) == (date(2027, 1, 29), date(2027, 2, 26))


def test_daily_eligible_grid_stops_at_coverage_without_searching_past_end():
    start, end = date(2027, 1, 4), date(2027, 1, 8)
    cal = BusinessDayCalendar(valid_from=start, valid_to=end)
    assert r.generate_schedule(
        start, end, "business_daily", calendar=cal, stub="none"
    ) == tuple(start + timedelta(days=i) for i in range(5))
    with pytest.raises(InvalidOffsetError):
        r.generate_schedule(
            date(2027, 1, 2), end, "business_daily", calendar=BusinessDayCalendar()
        )


def test_projected_trading_dates_always_retain_metadata():
    schedule = r.generate_trading_day_schedule(
        date(2027, 1, 4),
        date(2027, 1, 6),
        calendar=session_calendar(CalendarStatus.PROJECTED),
        policy=TradingDayPolicy(allow_projected=True),
    )
    assert isinstance(schedule, r.GeneratedSchedule) and schedule.is_projected
    assert all(item.calendar_id == "TRADING.TEST" for item in schedule.dates)


def test_rule_driven_composite_and_conditional_recurrence():
    start, end = date(2027, 1, 1), date(2027, 3, 31)
    rule = r.CustomDateRecurrence(
        rule=CalendarDayOffsetRule(2),
        base=r.MonthlyRecurrence(),
        max_displacement_days=2,
    )
    assert r.generate_schedule(start, end, rule, include_boundaries=False) == (
        date(2027, 1, 3),
        date(2027, 2, 3),
        date(2027, 3, 3),
    )
    with pytest.raises(ValueError, match="displacement bound"):
        r.generate_schedule(
            start, end, replace(rule, max_displacement_days=1), include_boundaries=False
        )
    a = r.CustomDateRecurrence((start, date(2027, 2, 1)))
    b = r.CustomDateRecurrence((date(2027, 2, 1), end))
    assert r.generate_schedule(
        start, end, r.CompositeRecurrence((a, b)), include_boundaries=False
    ) == (start, date(2027, 2, 1), end)
    assert r.generate_schedule(
        start,
        end,
        r.CompositeRecurrence((a, b), "intersection"),
        include_boundaries=False,
    ) == (date(2027, 2, 1),)
    conditional = r.ConditionalRecurrence(
        r.FixedIntervalRecurrence(), RuleCondition("weekday", 0)
    )
    dates = r.generate_schedule(
        start, date(2027, 1, 15), conditional, include_boundaries=False
    )
    assert dates == (date(2027, 1, 4), date(2027, 1, 11))


def test_adjustment_collisions_require_a_policy_and_preserve_original_dates():
    values = (date(2027, 1, 30), date(2027, 1, 31))
    with pytest.raises(ValueError, match="collisions"):
        r.generate_irregular_schedule(values, adjustment="following")
    result = r.generate_irregular_schedule(
        values, adjustment="following", collisions="preserve", return_metadata=True
    )
    assert (
        result.unadjusted_dates == values
        and result.adjusted_dates == (date(2027, 2, 1),) * 2
    )
    assert result.periods[0].is_empty()
    assert r.generate_irregular_schedule(()) == ()


def test_merge_comparison_and_safe_roundtrip():
    a = r.generate_monthly_schedule(JAN, date(2027, 3, 31), return_metadata=True)
    b = (date(2027, 2, 28), date(2027, 4, 30))
    assert r.merge_schedules(a, b) == (
        JAN,
        date(2027, 2, 28),
        date(2027, 3, 31),
        date(2027, 4, 30),
    )
    with pytest.raises(ValueError):
        r.merge_schedules(a, b, duplicates="raise")
    comparison = r.compare_schedules(a, b)
    assert comparison.added == (date(2027, 4, 30),) and comparison.shared == (
        date(2027, 2, 28),
    )
    from commodex.core.calendar.serialisation import dumps, loads

    assert loads(dumps(a)) == a


def test_recursion_resource_bounds_and_publication_context_are_explicit():
    with pytest.raises(ValueError):
        r.CustomDateRecurrence(repeat(JAN))
    with pytest.raises(ValueError):
        r.generate_daily_schedule(date(2027, 1, 1), date(2027, 1, 5), max_dates=2)
    with pytest.raises(ValueError, match="iteration limit"):
        r.generate_daily_schedule(date(2027, 1, 1), date(2027, 1, 5), max_iterations=1)
    cyclic = r.CompositeRecurrence((r.MonthlyRecurrence(),))
    object.__setattr__(cyclic, "rules", (cyclic,))
    with pytest.raises(ValueError, match="Recursive"):
        r.generate_schedule(JAN, date(2027, 2, 28), cyclic)
    with pytest.raises(ValueError, match="cutoffs disagree"):
        r.generate_schedule(
            JAN,
            date(2027, 2, 28),
            rule_context=RuleContext(as_of=UTCTimestamp(PUB)),
            as_of=PUB + timedelta(days=1),
        )


@pytest.mark.parametrize(
    "calculate",
    [
        lambda: r.FixedIntervalRecurrence(0),
        lambda: r.FixedIntervalRecurrence(True),
        lambda: r.MonthlyRecurrence(-1),
        lambda: r.NthWeekdayRecurrence(weekday=7),
        lambda: r.NthBusinessDayRecurrence(n=0),
        lambda: r.CustomDateRecurrence((JAN, JAN)),
        lambda: r.CompositeRecurrence(()),
        lambda: r.generate_schedule(JAN, date(2027, 1, 1)),
        lambda: r.generate_schedule(JAN, date(2027, 2, 28), stub="guess"),
    ],
)
def test_invalid_recurrences_and_bounds(calculate):
    with pytest.raises((TypeError, ValueError)):
        calculate()
