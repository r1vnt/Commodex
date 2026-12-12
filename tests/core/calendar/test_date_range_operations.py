"""Date-only range algebra, eligible-date selections and observation alignment."""

import itertools
from datetime import date, datetime, time, timedelta

import pytest

from commodex.core.calendar import intervals as i
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.exceptions import (
    IncompatibleIntervalError,
    UnconfirmedCalendarError,
)
from commodex.core.calendar.types import DateRange, IntervalSet

MON = date(2026, 12, 7)
FRI = date(2026, 12, 11)
END = date(2026, 12, 14)


@pytest.mark.parametrize(
    "include_start,include_end,count",
    [(True, False, 4), (False, True, 4), (True, True, 5), (False, False, 3)],
)
def test_four_endpoint_conventions(include_start, include_end, count):
    dates = i.date_range(MON, FRI, include_start=include_start, include_end=include_end)
    assert len(dates) == count
    assert (MON in dates) == include_start
    assert (FRI in dates) == include_end


def test_equal_endpoints_maximum_date_and_bounded_generation():
    assert i.date_range(MON, MON) == ()
    assert i.date_range(date.max, date.max, include_end=True) == (date.max,)
    assert i.date_range(DateRange(MON, FRI)) == i.date_range(MON, FRI)
    with pytest.raises(ValueError):
        i.date_range(MON, END, max_days=3)
    with pytest.raises(TypeError):
        i.date_range(datetime(2026, 12, 7), END)


def test_weekmask_business_holiday_and_exceptional_date_filters():
    closed = MON + timedelta(days=1)
    saturday = MON + timedelta(days=5)
    cal = BusinessDayCalendar(
        holidays=frozenset({closed}),
        working_days=frozenset({saturday}),
        closures=frozenset({FRI}),
    )
    assert i.business_date_range(MON, END, cal) == (
        MON,
        MON + timedelta(days=2),
        MON + timedelta(days=3),
        saturday,
    )
    # This calendar explicitly classifies emergency closures as holidays.
    assert i.holiday_date_range(MON, END, cal) == (closed, FRI)
    assert i.weekend_date_range(MON, END) == (saturday, saturday + timedelta(days=1))
    assert i.weekday_date_range(MON, END, weekmask="1111111") == i.date_range(MON, END)
    assert i.weekday_date_range(MON, END, weekmask="0000000") == ()
    assert i.filter_date_range(MON, END, filter="exceptional_open", calendar=cal) == (
        saturday,
    )
    assert i.filter_date_range(MON, END, filter="exceptional_closed", calendar=cal) == (
        FRI,
    )


@pytest.mark.parametrize(
    "name,expected",
    [
        ("month_starts", (date(2027, 1, 1), date(2027, 2, 1))),
        ("month_ends", (date(2026, 12, 31), date(2027, 1, 31))),
        ("quarter_ends", (date(2026, 12, 31),)),
        ("year_ends", (date(2026, 12, 31),)),
        ("business_month_ends", (date(2026, 12, 31), date(2027, 1, 29))),
    ],
)
def test_period_boundary_filters(name, expected):
    assert (
        i.filter_date_range(date(2026, 12, 30), date(2027, 2, 2), filter=name)
        == expected
    )


def test_business_month_end_can_inspect_dates_outside_selection_window():
    assert i.filter_date_range(
        date(2027, 1, 29), date(2027, 1, 30), filter="business_month_ends"
    ) == (date(2027, 1, 29),)
    assert (
        i.filter_date_range(MON, MON + timedelta(days=1), filter="business_month_ends")
        == ()
    )


def test_custom_filters_are_strict_and_exceptions_propagate():
    assert i.filter_date_range(
        MON, END, filter="specific_weekdays", weekdays=(0, 4)
    ) == (MON, FRI)
    assert i.filter_date_range(
        MON, END, filter="custom", predicate=lambda d: d.day % 2 == 0
    ) == (date(2026, 12, 8), date(2026, 12, 10), date(2026, 12, 12))
    with pytest.raises(TypeError):
        i.filter_date_range(MON, END, filter="custom", predicate=lambda d: 1)
    with pytest.raises(ValueError):
        i.filter_date_range(MON, END, filter="unknown")
    with pytest.raises(ValueError):
        i.filter_date_range(MON, END, filter="specific_weekdays", weekdays=(True,))
    with pytest.raises(TypeError):
        i.holiday_date_range(MON, END)

    def broken(day):
        raise RuntimeError("predicate failed")

    with pytest.raises(RuntimeError, match="predicate failed"):
        i.filter_date_range(MON, END, predicate=broken)


@pytest.mark.parametrize(
    "generator",
    [
        i.weekly_date_ranges,
        i.monthly_date_ranges,
        i.quarterly_date_ranges,
        i.annual_date_ranges,
    ],
)
def test_period_buckets_are_clipped_and_exhaustive(generator):
    span = DateRange(date(2026, 12, 9), date(2027, 5, 3))
    pieces = generator(span)
    assert pieces[0].start == span.start and pieces[-1].end == span.end
    assert all(a.end == b.start for a, b in itertools.pairwise(pieces))
    assert sum(piece.calendar_days() for piece in pieces) == span.calendar_days()
    assert generator(DateRange(MON, MON)) == ()


def test_weekly_alignment_and_terminal_year():
    assert i.weekly_date_ranges(MON, END, week_start=6) == (
        DateRange(MON, date(2026, 12, 13)),
        DateRange(date(2026, 12, 13), END),
    )
    assert i.annual_date_ranges(date(9999, 12, 30), date.max) == (
        DateRange(date(9999, 12, 30), date.max),
    )


def test_date_set_algebra_preserves_gaps_and_conservation():
    a, b = DateRange(MON, MON + timedelta(days=2)), DateRange(FRI, END)
    combined = i.union_date_ranges(a, b)
    assert isinstance(combined, IntervalSet) and combined.intervals == (a, b)
    domain = DateRange(MON, END)
    missing = i.date_range_complement(combined, domain)
    assert missing.intervals == (DateRange(a.end, b.start),)
    assert i.date_range_gaps((a, b)) == missing
    assert i.union_date_ranges(combined, missing).intervals == (domain,)
    assert i.intersect_date_ranges(a, b).is_empty()
    assert i.subtract_date_ranges(domain, a).intervals == (DateRange(a.end, END),)
    assert i.normalise_date_ranges((b, a, a)) == combined
    assert i.merge_date_ranges((a, DateRange(a.end, FRI), b)).intervals == (domain,)
    assert i.shift_date_range(a, 1) == DateRange(
        MON + timedelta(days=1), a.end + timedelta(days=1)
    )
    assert i.clip_date_range(domain, a) == a
    pieces = i.split_date_range(domain, (FRI, MON, FRI))
    assert pieces == (DateRange(MON, FRI), DateRange(FRI, END))
    assert sum(x.calendar_days() for x in i.partition_date_range(domain, 2)) == 7
    with pytest.raises(IncompatibleIntervalError):
        i.normalise_date_ranges((object(),))


def test_comparisons_detect_duplicates_order_and_missing_observations():
    observed = (FRI, MON, MON)
    expected = (MON, MON + timedelta(days=1), FRI)
    result = i.compare_date_sequences(expected, observed)
    assert result["actual_duplicates"] == (MON,) and not result["same_order"]
    assert i.find_common_dates(expected, observed) == (MON, FRI)
    assert i.find_missing_dates(expected, observed) == (MON + timedelta(days=1),)
    assert i.find_removed_dates(expected, observed) == i.find_missing_dates(
        expected, observed
    )
    assert i.find_added_dates((MON,), observed) == (FRI,)
    assert i.find_date_discontinuities((FRI, MON, MON)) == ((FRI, MON), (MON, MON))


def test_sequence_alignment_and_reindexing_preserve_position_information():
    assert i.align_date_sequences((FRI, MON), (MON, END)) == (
        (MON, 1, 0),
        (FRI, 0, None),
        (END, None, 1),
    )
    assert i.align_date_sequences((FRI, MON), (MON, END), how="inner") == ((MON, 1, 0),)
    assert i.reindex_date_sequence(
        (FRI, MON), (MON, END, FRI), ("friday", "monday")
    ) == ("monday", None, "friday")
    assert i.reindex_date_sequence((FRI, MON), (MON, END)) == (1, None)
    with pytest.raises(ValueError):
        i.align_date_sequences((MON, MON), ())
    with pytest.raises(ValueError):
        i.reindex_date_sequence((MON,), (FRI,), ())


def test_consecutive_runs_do_not_bridge_weekends_and_keep_metadata():
    assert i.find_consecutive_business_days(MON, END) == (
        i.date_range(MON, date(2026, 12, 12)),
    )
    assert i.find_consecutive_closed_days(MON, END) == (
        (date(2026, 12, 12), date(2026, 12, 13)),
    )
    runs, metadata = i.find_consecutive_closed_days(MON, END, return_result=True)
    assert metadata.value == sum(map(len, runs)) == 2
    result = i.business_date_range(MON, END, return_result=True)
    assert result.metadata.value == len(result.dates) == 5
    with pytest.raises(TypeError):
        bool(result)
    from commodex.core.calendar.serialisation import dumps, loads

    assert loads(dumps(result)) == result


def test_product_session_filter_and_projection_metadata():
    from commodex.core.calendar.sessions import (
        SessionCalendar,
        SessionSchedule,
        SessionTemplate,
    )
    from commodex.core.calendar.trading_days import TradingDayPolicy

    product = SessionCalendar(
        "TRADING.RANGE",
        "UTC",
        (SessionSchedule((SessionTemplate("day", time(9), time(17)),)),),
    )
    with pytest.raises(UnconfirmedCalendarError):
        i.trading_date_range(MON, END, product)
    selected = i.trading_date_range(
        MON, END, product, policy=TradingDayPolicy(allow_projected=True)
    )
    assert isinstance(selected, i.DateSequenceResult) and selected.metadata.is_projected
    assert selected.dates == i.weekday_date_range(MON, END)
    projected = i.filter_date_range(MON, END, filter="projected", calendar=product)
    assert projected.metadata.is_projected


def test_unknown_confirmation_is_not_inferred_from_a_working_week():
    with pytest.raises(ValueError, match="evidence"):
        i.filter_date_range(
            MON, END, filter="confirmed", calendar=BusinessDayCalendar()
        )
