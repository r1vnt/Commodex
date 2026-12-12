"""Adjustment algorithms, bounded failures, historical versions and trace data."""

from datetime import UTC, date, datetime, time, timedelta

import pytest

from commodex.core.calendar import adjustments as a
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.enums import (
    BusinessDayConvention,
    CalendarStatus,
    SessionState,
)
from commodex.core.calendar.exceptions import (
    DateOutOfRangeError,
    InvalidDateRangeError,
    NoBusinessDayError,
)
from commodex.core.calendar.registry import CalendarRegistry
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.trading_days import TradingDayPolicy
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarOverride,
    CalendarProvenance,
    DateRange,
    UTCTimestamp,
    WeekMask,
    YearMonth,
)

D = date(2027, 1, 31)
PUB = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    "algorithm,expected",
    [
        ("unadjusted", D),
        ("following", date(2027, 2, 1)),
        ("modified_following", date(2027, 1, 29)),
        ("preceding", date(2027, 1, 29)),
        ("modified_preceding", date(2027, 1, 29)),
        ("nearest", date(2027, 2, 1)),
        ("half_month_modified_following", date(2027, 1, 29)),
        ("strict_following", date(2027, 2, 1)),
        ("strict_preceding", date(2027, 1, 29)),
        ("first_business_day", date(2027, 1, 1)),
        ("last_business_day", date(2027, 1, 29)),
        ("calendar_month_end", D),
        ("business_month_end", date(2027, 1, 29)),
    ],
)
def test_all_builtin_algorithms_and_requested_january_example(algorithm, expected):
    assert a.adjust_date(D, algorithm) == expected
    assert a.adjust_business_date(D, algorithm) == expected


def test_already_eligible_strict_displacement_and_enum_compatibility():
    friday = date(2027, 1, 29)
    for algorithm in (
        "following",
        "preceding",
        "modified_following",
        "modified_preceding",
        "nearest",
        "half_month_modified_following",
    ):
        assert a.adjust_date(friday, algorithm) == friday
    assert a.adjust_date(friday, "strict_following") == date(2027, 2, 1)
    assert a.adjust_date(friday, "strict_preceding") == date(2027, 1, 28)
    assert a.adjust_date(D, BusinessDayConvention.MODIFIED_FOLLOWING) == friday


def test_modified_preceding_and_nearest_tie_policy():
    assert a.adjust_date(date(2027, 5, 1), "modified_preceding") == date(2027, 5, 3)
    closed = date(2027, 1, 6)
    cal = BusinessDayCalendar(holidays=frozenset((closed,)))
    assert a.adjust_date(
        closed, "nearest", calendar=cal, tie_break="following"
    ) == date(2027, 1, 7)
    assert a.adjust_date(
        closed, "nearest", calendar=cal, tie_break="preceding"
    ) == date(2027, 1, 5)


def test_half_month_rule_never_escapes_its_permitted_half():
    cal = BusinessDayCalendar(holidays=frozenset((date(2027, 1, 15),)))
    assert a.adjust_date(
        date(2027, 1, 15), "half_month_modified_following", calendar=cal
    ) == date(2027, 1, 14)
    dates = frozenset(date(2027, 1, day) for day in range(16, 32))
    with pytest.raises(NoBusinessDayError):
        a.adjust_date(
            D,
            "half_month_modified_following",
            calendar=BusinessDayCalendar(closures=dates),
        )
    first_half = frozenset(date(2027, 1, day) for day in range(1, 16))
    with pytest.raises(NoBusinessDayError):
        a.adjust_date(
            date(2027, 1, 10),
            "half_month_modified_following",
            calendar=BusinessDayCalendar(closures=first_half),
        )


def test_closed_month_and_bounded_search_fail_explicitly():
    closures = frozenset(date(2027, 1, day) for day in range(1, 32))
    cal = BusinessDayCalendar(closures=closures)
    for algorithm in (
        "modified_following",
        "modified_preceding",
        "business_month_end",
        "first_business_day",
    ):
        with pytest.raises(NoBusinessDayError):
            a.adjust_date(D, algorithm, calendar=cal)
    assert a.adjust_date(D, "following", calendar=cal) == date(2027, 2, 1)
    empty = BusinessDayCalendar(weekmask=WeekMask.from_spec("0000000"))
    with pytest.raises(NoBusinessDayError):
        a.adjust_date(D, "nearest", calendar=empty, max_search_days=3)
    # The algorithm may not infer month crossing from an exhausted short search.
    with pytest.raises(NoBusinessDayError):
        a.adjust_date(
            date(2027, 1, 10), "modified_following", calendar=empty, max_search_days=1
        )


def test_calendar_coverage_and_date_domain_bounds():
    cal = BusinessDayCalendar(valid_from=date(2027, 1, 1), valid_to=D)
    with pytest.raises(DateOutOfRangeError):
        a.adjust_date(D, "following", calendar=cal)
    assert a.adjust_date(D, "modified_following", calendar=cal) == date(2027, 1, 29)
    with pytest.raises(NoBusinessDayError):
        a.adjust_date(date.max, "strict_following")
    assert a.adjust_date(date.max, "calendar_month_end") == date.max


def test_selected_period_boundaries_and_schedule_composition():
    day = date(2027, 5, 19)
    assert a.adjust_to_period_start(day) == date(2027, 5, 3)
    assert a.adjust_to_period_end(day) == date(2027, 5, 31)
    assert a.adjust_to_period_start(day, period=2027) == date(2027, 1, 1)
    assert a.adjust_to_period_end(day, period=YearMonth(2027, 6)) == date(2027, 6, 30)
    from commodex.core.calendar.calendar_days import monthly_schedule

    anchors = monthly_schedule(D, 3, end_of_month="preserve")
    assert a.adjust_date_sequence(anchors, "preceding") == (
        date(2027, 1, 29),
        date(2027, 2, 26),
        date(2027, 3, 31),
    )
    with pytest.raises(ValueError, match="schedule policy"):
        a.adjust_date(day, "preserve")


def test_custom_versioned_rules_are_explicit_bounded_and_validated():
    registry = a.AdjustmentRegistry()

    def third(day, context):
        assert context.parameters["offset"] == 2
        assert context.is_eligible(day)
        return day + timedelta(days=context.parameters["offset"])

    registry.register("desk.rule", third, version="1")
    trace = a.adjust_with_trace(
        date(2027, 1, 4),
        "custom",
        custom_registry=registry,
        custom_id="desk.rule",
        custom_version="1",
        parameters={"offset": 2},
    )
    assert trace.value == date(2027, 1, 6) and trace.custom_version == "1"
    assert trace.parameters == {"offset": 2}
    with pytest.raises(TypeError):
        trace.parameters["offset"] = 3
    with pytest.raises(ValueError):
        registry.register("desk.rule", third, version="1")
    with pytest.raises(ValueError):
        registry.snapshot().register("other", third, version="1")
    with pytest.raises(ValueError):
        a.adjust_date(
            D,
            "custom",
            custom_registry=registry,
            custom_id="desk.rule",
            custom_version="2",
        )
    registry.register("closed", lambda day, context: D, version="1")
    with pytest.raises(NoBusinessDayError):
        a.adjust_date(
            D,
            "custom",
            custom_registry=registry,
            custom_id="closed",
            custom_version="1",
        )
    registry.register("distant", lambda day, context: date(2028, 1, 1), version="1")
    with pytest.raises(NoBusinessDayError):
        a.adjust_date(
            D,
            "custom",
            custom_registry=registry,
            custom_id="distant",
            custom_version="1",
            max_search_days=2,
        )


def test_range_exclusive_boundaries_empty_collapse_and_inversion():
    span = DateRange(date(2027, 1, 30), date(2027, 2, 2))
    assert a.adjust_date_range(span) == DateRange(date(2027, 2, 1), date(2027, 2, 2))
    empty = a.adjust_date_range(DateRange.empty(D))
    assert empty.is_empty() and empty.start == date(2027, 2, 1)
    collapse = DateRange(date(2027, 1, 30), D)
    with pytest.raises(InvalidDateRangeError):
        a.adjust_date_range(collapse)
    assert a.adjust_date_range(collapse, allow_collapse=True).is_empty()
    with pytest.raises(InvalidDateRangeError):
        a.adjust_date_range(collapse, end_algorithm="preceding")
    with pytest.raises(InvalidDateRangeError):
        a.adjust_date_range(DateRange.empty(D), end_algorithm="preceding")
    result = a.adjust_date_range(span, return_trace=True)
    assert (
        isinstance(result, a.AdjustedRange)
        and result.start_trace.original == span.start
    )


def test_sequence_order_collisions_and_limits_are_explicit():
    assert a.adjust_date_sequence(iter((D, date(2027, 1, 29)))) == (
        date(2027, 2, 1),
        date(2027, 1, 29),
    )
    with pytest.raises(ValueError):
        a.adjust_date_sequence((D, date(2027, 1, 29)), ordering="nondecreasing")
    with pytest.raises(ValueError):
        a.adjust_date_sequence((D, date(2027, 1, 30)), collisions="raise")
    with pytest.raises(ValueError):
        a.adjust_date_sequence((D, D), max_dates=1)
    assert a.adjust_date_sequence(()) == ()


def test_point_in_time_registry_selection_is_resolved_for_each_candidate():
    registry = CalendarRegistry()
    registry.register_calendar(
        BusinessDayCalendar(),
        calendar_id="BUSINESS.TEST",
        version="1",
        published_at=PUB,
    )
    registry.register_calendar(
        BusinessDayCalendar(holidays=frozenset((date(2027, 2, 1),))),
        calendar_id="BUSINESS.TEST",
        version="2",
        published_at=PUB + timedelta(days=2),
        effective_from=D,
    )
    options = {"registry": registry, "calendar_id": "BUSINESS.TEST"}
    old = a.adjust_with_trace(D, as_of=PUB + timedelta(days=1), **options)
    new = a.adjust_with_trace(D, as_of=PUB + timedelta(days=3), **options)
    assert old.value == date(2027, 2, 1) and new.value == date(2027, 2, 2)
    assert {step.calendar_version for step in old.steps if step.calendar_version} == {
        "1"
    }
    assert {step.calendar_version for step in new.steps if step.calendar_version} == {
        "2"
    }
    assert new.registry_hash == registry.registry_hash()


def test_direct_definition_as_of_filters_unannounced_overrides():
    closure = CalendarOverride(
        date(2027, 2, 1),
        "Synthetic closure",
        published_at=UTCTimestamp(PUB + timedelta(days=2)),
    )
    cal = CalendarDefinition(
        "BUSINESS.TEST",
        "Synthetic",
        "business",
        "UTC",
        WeekMask.MON_FRI,
        (),
        (),
        (closure,),
        date(2020, 1, 1),
        None,
        "1",
        CalendarProvenance("Synthetic", published_at=UTCTimestamp(PUB)),
    )
    assert a.adjust_date(D, calendar=cal, as_of=PUB + timedelta(days=1)) == date(
        2027, 2, 1
    )
    assert a.adjust_date(D, calendar=cal, as_of=PUB + timedelta(days=3)) == date(
        2027, 2, 2
    )


def test_trading_adjustment_uses_session_qualification_and_retains_projection():
    source = CalendarProvenance(
        "Synthetic",
        source_version="1",
        published_at=UTCTimestamp(PUB),
        status=CalendarStatus.CONFIRMED,
    )
    cal = SessionCalendar(
        "TRADING.TEST",
        "UTC",
        (
            SessionSchedule(
                (
                    SessionTemplate(
                        "maintenance", time(9), time(10), state=SessionState.MAINTENANCE
                    ),
                    SessionTemplate(
                        "auction", time(10), time(11), state=SessionState.AUCTION
                    ),
                ),
                provenance=source,
            ),
        ),
    )
    with pytest.raises(NoBusinessDayError):
        a.adjust_trading_date(date(2027, 1, 4), calendar=cal, max_search_days=3)
    assert a.adjust_trading_date(
        date(2027, 1, 4),
        calendar=cal,
        trading_policy=TradingDayPolicy(auctions="include"),
    ) == date(2027, 1, 4)
    projected_source = CalendarProvenance(
        "Projected synthetic",
        published_at=UTCTimestamp(PUB),
        status=CalendarStatus.PROJECTED,
    )
    projected = SessionCalendar(
        "TRADING.TEST",
        "UTC",
        (
            SessionSchedule(
                (SessionTemplate("day", time(9), time(17)),),
                provenance=projected_source,
            ),
        ),
    )
    result = a.adjust_trading_date(
        date(2027, 1, 4),
        calendar=projected,
        trading_policy=TradingDayPolicy(allow_projected=True),
    )
    assert isinstance(result, a.AdjustmentTrace) and result.is_projected


def test_trace_records_modified_decision_and_roundtrips():
    trace = a.adjust_with_trace(D, "modified_following")
    assert trace.original == D and trace.value == date(2027, 1, 29)
    assert any("reversed_search" in step.decision for step in trace.steps)
    assert trace.steps[-1].decision == "selected"
    from commodex.core.calendar.serialisation import dumps, loads

    assert loads(dumps(trace)) == trace


@pytest.mark.parametrize(
    "options",
    [
        {"max_search_days": 0},
        {"max_search_days": True},
        {"tie_break": "guess"},
        {"eligibility": "unknown"},
        {"custom_id": "unregistered"},
        {"period": 2027},
    ],
)
def test_invalid_policies_are_rejected(options):
    with pytest.raises((TypeError, ValueError)):
        a.adjust_date(D, **options)
