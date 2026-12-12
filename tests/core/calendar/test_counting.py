"""Endpoint conventions and additive signed measures independent of offsets."""

from datetime import UTC, date, datetime, time, timedelta
from itertools import product

import pytest

from commodex.core.calendar import counting as c
from commodex.core.calendar.business_days import BusinessDayCalendar, add_business_days
from commodex.core.calendar.enums import CalendarStatus
from commodex.core.calendar.exceptions import DateOutOfRangeError
from commodex.core.calendar.holidays import HolidayCalendar, HolidayRule
from commodex.core.calendar.registry import CalendarRegistry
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
    WeekMask,
)

A, B = date(2026, 12, 7), date(2026, 12, 11)
PUB = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    "include_start,include_end,expected",
    [(True, False, 4), (False, True, 4), (True, True, 5), (False, False, 3)],
)
def test_requested_monday_friday_boundary_example(include_start, include_end, expected):
    options = {"include_start": include_start, "include_end": include_end}
    assert c.count_business_days(A, B, **options) == expected
    assert c.count_calendar_days(A, B, **options) == expected
    assert c.count_weekdays(A, B, **options) == expected
    assert c.count_weekends(A, B, **options) == 0
    assert c.count_open_days(A, B, **options) == expected
    assert c.count_closed_days(A, B, **options) == 0


def test_equal_endpoints_empty_ranges_and_maximum_date_are_exact():
    for start, end in product((False, True), repeat=2):
        expected = int(start and end)
        assert (
            c.count_calendar_days(A, A, include_start=start, include_end=end)
            == expected
        )
        assert (
            c.count_business_days(A, A, include_start=start, include_end=end)
            == expected
        )
    assert c.count_calendar_days(DateRange.empty(A)) == 0
    assert (
        c.count_calendar_days(date.min, date.max, include_end=True)
        == date.max.toordinal()
    )
    assert c.count_calendar_days(date.max, date.max, include_end=True) == 1
    assert (
        c.count_weekdays(
            date.max, date.max, weekmask=WeekMask.ALL_DAYS, include_end=True
        )
        == 1
    )
    assert (
        c.count_business_days(
            date.max,
            date.max,
            BusinessDayCalendar(weekmask=WeekMask.ALL_DAYS),
            include_end=True,
        )
        == 1
    )


def test_half_open_distances_are_antisymmetric_and_additive_for_all_orders():
    dates = [A + timedelta(days=offset) for offset in range(9)]
    cal = BusinessDayCalendar(holidays=frozenset((A + timedelta(days=2),)))
    for first, middle, last in product(dates, repeat=3):
        left = c.business_day_distance(first, last, cal)
        assert left == -c.business_day_distance(last, first, cal)
        assert left == c.business_day_distance(
            first, middle, cal
        ) + c.business_day_distance(middle, last, cal)
        assert c.calendar_day_distance(first, last) == (last - first).days
    # Double-inclusion counts do not have the signed measure's additivity.
    assert c.count_business_days(A, B, include_end=True) != c.count_business_days(
        A, A + timedelta(days=1), include_end=True
    ) + c.count_business_days(A + timedelta(days=1), B, include_end=True)
    with pytest.raises(ValueError, match="fixed half-open"):
        c.business_day_distance(A, B, cal, include_end=True)


def test_closed_anchor_offset_and_distance_are_distinct():
    saturday, monday = date(2026, 12, 12), date(2026, 12, 14)
    assert c.business_day_distance(saturday, monday) == 0
    assert add_business_days(saturday, 0) == saturday
    assert add_business_days(saturday, 1) == monday


def test_weekdays_weekends_use_explicit_working_weeks_not_holidays():
    end = A + timedelta(days=7)
    for mask in (
        WeekMask.MON_FRI,
        WeekMask.SUN_THU,
        WeekMask.MON_SAT,
        WeekMask.ALL_DAYS,
        WeekMask.from_spec("0000000"),
    ):
        assert c.count_weekdays(A, end, weekmask=mask) == sum(mask.days)
        assert (
            c.count_weekdays(A, end, weekmask=mask)
            + c.count_weekends(A, end, weekmask=mask)
            == 7
        )
    assert (
        c.count_business_days(A, end, BusinessDayCalendar(holidays=frozenset((A,))))
        == 4
    )
    assert c.count_weekdays(A, end) == 5


def source(status=CalendarStatus.CONFIRMED):
    return CalendarProvenance(
        "Synthetic schedule", published_at=UTCTimestamp(PUB), status=status
    )


def trading(status=CalendarStatus.CONFIRMED):
    closure = SessionOverride(
        "TRADING.TEST", A + timedelta(days=1), closed=True, provenance=source(status)
    )
    return SessionCalendar(
        "TRADING.TEST",
        "UTC",
        (
            SessionSchedule(
                (SessionTemplate("day", time(9), time(17)),), provenance=source(status)
            ),
        ),
        overrides=(closure,),
    )


def test_trading_counts_use_sessions_and_signed_additivity():
    cal = trading()
    assert c.count_trading_days(A, B, calendar=cal) == 3
    assert c.count_open_days(A, B, cal, eligibility="trading") == 3
    assert c.count_closed_days(A, B, cal, eligibility="trading") == 1
    for first, middle, last in product((A, A + timedelta(days=1), B), repeat=3):
        assert c.trading_day_distance(
            first, last, calendar=cal
        ) == c.trading_day_distance(
            first, middle, calendar=cal
        ) + c.trading_day_distance(middle, last, calendar=cal)
    result = c.count_trading_days(
        A,
        B,
        calendar=trading(CalendarStatus.PROJECTED),
        policy=TradingDayPolicy(allow_projected=True),
    )
    assert (
        isinstance(result, c.CountResult) and result.is_projected and result.value == 3
    )


def test_holidays_count_dates_not_notices_and_partial_holidays_are_explicit():
    cal = HolidayCalendar(
        "HOLIDAY.TEST",
        (
            HolidayRule("one", "One", month=12, day=8, provenance=source()),
            HolidayRule(
                "two",
                "Two notices on the same date",
                month=12,
                day=8,
                provenance=source(),
            ),
        ),
        provenance=source(),
    )
    assert c.count_holidays(A, B, calendar=cal) == 1
    audit = c.count_holidays(A, B, calendar=cal, return_result=True)
    assert (
        audit.value == 1 and audit.is_projected
    )  # Synthetic fixtures have no official verification.
    assert c.count_business_days(A, B, cal) == 3
    # A weekend alone does not become a holiday.
    assert (
        c.count_holidays(
            date(2026, 12, 12), date(2026, 12, 14), calendar=BusinessDayCalendar()
        )
        == 0
    )
    from commodex.core.calendar.types import CalendarDefinition
    from commodex.core.calendar.types import HolidayRule as DefinitionHolidayRule

    partial = CalendarDefinition(
        "BUSINESS.TEST",
        "Synthetic",
        "business",
        "UTC",
        WeekMask.MON_FRI,
        (
            DefinitionHolidayRule(
                "Half day", month=12, day=8, is_half_day=True, early_close=time(12)
            ),
        ),
        (),
        (),
        date(2020, 1, 1),
        None,
        "1",
        source(),
    )
    assert c.count_holidays(A, B, calendar=partial) == 1
    assert c.count_holidays(A, B, calendar=partial, include_partial=False) == 0


def test_exceptional_working_declarations_are_distinct_from_continuous_workweeks():
    saturday = date(2026, 12, 12)
    cal = BusinessDayCalendar(working_days=frozenset((saturday,)))
    assert (
        c.count_exceptional_working_days(A, saturday, calendar=cal, include_end=True)
        == 1
    )
    assert (
        c.count_exceptional_working_days(
            A,
            saturday,
            calendar=BusinessDayCalendar(weekmask=WeekMask.ALL_DAYS),
            include_end=True,
        )
        == 0
    )
    assert c.count_days_matching(A, B, lambda day: day.day % 2 == 0) == 2


def test_period_counts_define_touched_and_contained_units():
    start, end = date(2027, 1, 15), date(2027, 3, 10)
    assert c.count_periods(start, end) == 3
    assert c.count_periods(start, end, mode="contained") == 1
    assert (
        c.count_periods(
            date(2027, 1, 1), date(2028, 1, 1), "quarters", mode="contained"
        )
        == 4
    )
    assert (
        c.count_periods(
            date(2027, 1, 1), date(2028, 1, 1), "half_years", mode="contained"
        )
        == 2
    )
    assert (
        c.count_periods(date(2027, 1, 1), date(2028, 1, 1), "years", mode="contained")
        == 1
    )
    assert c.count_periods(A, A + timedelta(days=7), "weeks", mode="contained") == 1
    assert c.count_periods(A, B, "days") == 4
    assert (
        c.count_periods(
            date(9999, 1, 1), date.max, "years", include_end=True, mode="contained"
        )
        == 1
    )
    periods = (
        DateRange(date(2027, 1, 1), date(2027, 2, 1)),
        DateRange(date(2027, 2, 1), date(2027, 3, 1)),
    )
    assert c.count_periods(start, end, periods) == 2
    assert c.count_periods(start, end, periods, mode="contained") == 1
    with pytest.raises(ValueError):
        c.count_periods(start, end, (periods[0], periods[0]))


def test_historical_registry_context_is_used_for_each_date():
    registry = CalendarRegistry()
    registry.register_calendar(
        BusinessDayCalendar(),
        calendar_id="BUSINESS.TEST",
        version="1",
        published_at=PUB,
    )
    registry.register_calendar(
        BusinessDayCalendar(holidays=frozenset((A,))),
        calendar_id="BUSINESS.TEST",
        version="2",
        published_at=PUB + timedelta(days=2),
        effective_from=A,
    )
    options = {
        "registry": registry,
        "calendar_id": "BUSINESS.TEST",
        "return_result": True,
    }
    old = c.count_business_days(A, B, as_of=PUB + timedelta(days=1), **options)
    new = c.count_business_days(A, B, as_of=PUB + timedelta(days=3), **options)
    assert old.value == 4 and new.value == 3
    assert old.calendar_versions == (("BUSINESS.TEST", "1"),)
    assert new.calendar_versions == (("BUSINESS.TEST", "2"),)
    negative = c.business_day_distance(B, A, as_of=PUB + timedelta(days=3), **options)
    assert (
        negative.value == -3
        and negative.counted_start == A
        and negative.counted_end == B
    )
    from commodex.core.calendar.serialisation import dumps, loads

    assert loads(dumps(negative)) == negative


def test_failures_and_bounds_are_not_masked_as_zero_counts():
    def broken(day):
        raise RuntimeError("backend unavailable")

    with pytest.raises(RuntimeError, match="backend unavailable"):
        c.count_days_matching(A, B, broken)
    with pytest.raises(TypeError, match="actual bools"):
        c.count_days_matching(A, B, lambda day: 1)
    with pytest.raises(ValueError):
        c.count_business_days(A, B, max_days=2)
    with pytest.raises(DateOutOfRangeError):
        c.count_business_days(A, B, BusinessDayCalendar(valid_from=A, valid_to=A))
    with pytest.raises(TypeError):
        c.count_calendar_days(A, B, include_start=1)
    with pytest.raises(ValueError):
        c.count_calendar_days(B, A)
    with pytest.raises(TypeError):
        c.count_trading_days(A, B)
