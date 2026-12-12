"""Scalar equivalence, broadcasting, exactness and bounded calendar streaming."""

from datetime import UTC, date, datetime, time, timedelta

import pytest

from commodex.core.calendar import batch as b
from commodex.core.calendar import business_days as bd
from commodex.core.calendar import sessions, timezones
from commodex.core.calendar.date_rules import (
    CalendarDayOffsetRule,
    FixedDateRule,
    RuleContext,
)
from commodex.core.calendar.enums import CalendarStatus, CalendarType
from commodex.core.calendar.exceptions import BatchCalculationError, BatchInputError
from commodex.core.calendar.holidays import HolidayCalendar, HolidayRule
from commodex.core.calendar.policies import BatchErrorPolicy
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    UTCTimestamp,
    WeekMask,
)
from commodex.core.calendar.versioning import CalendarVersionHistory

D = date(2027, 1, 4)
PUB = datetime(2026, 1, 1, tzinfo=UTC)


def calendar():
    source = CalendarProvenance(
        "Synthetic", published_at=UTCTimestamp(PUB), status=CalendarStatus.CONFIRMED
    )
    return sessions.SessionCalendar(
        "TRADING.TEST",
        "Europe/London",
        (
            sessions.SessionSchedule(
                (sessions.SessionTemplate("day", time(9), time(17)),), provenance=source
            ),
        ),
    )


def test_required_business_operations_match_scalar():
    dates = [D, D + timedelta(days=5), D + timedelta(days=6)]
    cal = bd.BusinessDayCalendar(holidays=frozenset((D,)))
    assert b.is_business_day_batch(dates, cal) == [
        bd.is_business_day(day, cal) for day in dates
    ]
    assert b.is_business_day_batch(tuple(dates)) == tuple(
        bd.is_business_day(day) for day in dates
    )
    assert b.is_business_day_batch(iter(dates)) == [
        bd.is_business_day(day) for day in dates
    ]
    assert b.adjust_business_days_batch(dates, calendars=cal) == [
        bd.adjust_business_day(day, calendar=cal) for day in dates
    ]
    assert b.add_business_days_batch(dates, [-2, 0, 3], cal) == [
        bd.add_business_days(day, n, cal) for day, n in zip(dates, [-2, 0, 3])
    ]
    assert b.business_days_between_batch(D, dates, cal) == [
        bd.business_days_between(D, day, cal) for day in dates
    ]


def test_mixed_calendars_and_multidimensional_broadcast():
    calendars = [
        bd.BusinessDayCalendar(),
        bd.BusinessDayCalendar(weekmask=WeekMask.ALL_DAYS),
    ]
    weekend = D + timedelta(days=5)
    assert b.is_business_day_batch([weekend, weekend], calendars) == [False, True]
    result = b.add_business_days_batch([[D], [D + timedelta(days=1)]], [0, 1, 2])
    assert result == [
        [bd.add_business_days(day, n) for n in (0, 1, 2)]
        for day in (D, D + timedelta(days=1))
    ]
    assert b.batch_map(lambda a, c: a + c, (1, 2), 3) == (4, 5)
    assert b.batch_map(lambda a: a + 1, 3) == 4
    assert b.batch_map(lambda a: a, []) == []
    with pytest.raises(BatchInputError):
        b.batch_map(lambda a, c: a, [1, 2], [1, 2, 3])
    with pytest.raises(BatchInputError):
        b.batch_map(lambda a: a, [[1], [2, 3]])


def test_partial_errors_missing_and_atomic_failure():
    values = [D, "invalid date", None, D + timedelta(days=5)]
    result = b.is_business_day_batch(
        values, error_policy=BatchErrorPolicy("collect"), missing="propagate"
    )
    assert isinstance(result, b.BatchResult)
    assert result.values == [True, None, None, False]
    assert result.missing == (2,) and result.shape == (4,)
    assert result.errors[0].index == 1 and result.errors[0].position == (1,)
    assert isinstance(result.errors[0].error, TypeError) and not result.successful
    assert (
        b.is_business_day_batch(values, error_policy="mask", missing="propagate")
        == result.values
    )
    with pytest.raises(BatchCalculationError) as caught:
        b.is_business_day_batch(values)
    assert caught.value.details["index"] == 1
    with pytest.raises(BatchCalculationError):
        b.is_business_day_batch([None])
    assert b.batch_map(lambda x: x, b.Scalar(None)) is None
    assert b.batch_map(lambda x: len(x), b.Scalar([1, 2])) == 2


def test_streaming_is_lazy_bounded_and_reports_global_positions():
    consumed = []

    def dates():
        for index in range(10):
            consumed.append(index)
            yield index

    chunks = b.iter_batches(
        lambda a, n: 10 // (a - n), dates(), 2, chunk_size=3, error_policy="collect"
    )
    first = next(chunks)
    assert consumed == [0, 1, 2]
    assert first.values == [-5, -10, None] and first.errors[0].index == 2
    rest = list(chunks)
    assert sum(len(chunk.values) for chunk in (first, *rest)) == 10
    assert consumed == list(range(10))
    assert next(
        iter(b.iter_batches(lambda a: len(a), iter(((1, 2), (3,))), chunk_size=1))
    ).values == [2]
    with pytest.raises(BatchInputError):
        list(b.iter_batches(lambda a, c: a, iter((1, 2)), iter((1,)), chunk_size=2))
    with pytest.raises(BatchInputError):
        list(b.iter_batches(lambda a: a, 1))


def test_parallel_order_and_scalar_equivalence():
    dates = [D + timedelta(days=i) for i in range(100)]
    assert b.is_business_day_batch(
        dates, workers=4, chunk_size=7
    ) == b.is_business_day_batch(dates)
    result = b.batch_map(
        lambda n: 1 // n, [3, 0, 1, 0], workers=3, chunk_size=2, error_policy="collect"
    )
    assert result.values == [0, None, 1, None]
    assert [issue.index for issue in result.errors] == [1, 3]


def test_precomputed_indexes_preserve_half_open_counting():
    from commodex.core.calendar.cache import BusinessDayIndex
    from commodex.core.calendar.types import DateRange

    end = D + timedelta(days=14)
    index = BusinessDayIndex(
        "BUSINESS.TEST",
        "1",
        DateRange(D, end),
        bd.business_date_range(D, end),
        "a" * 64,
    )
    dates = [D + timedelta(days=offset) for offset in range(14)]
    assert b.is_business_day_batch(dates, indexes=index) == b.is_business_day_batch(
        dates
    )
    assert b.business_days_between_batch(
        D, dates, indexes=index
    ) == b.business_days_between_batch(D, dates)
    with pytest.raises(BatchInputError):
        b.is_business_day_batch(dates, bd.BusinessDayCalendar(), indexes=index)
    with pytest.raises(BatchCalculationError):
        b.is_business_day_batch([end], indexes=index)


def test_streaming_failure_uses_global_position():
    chunks = b.iter_batches(lambda value: 1 // value, iter((1, 2, 0)), chunk_size=2)
    assert next(chunks).values == [1, 0]
    with pytest.raises(BatchCalculationError) as caught:
        next(chunks)
    assert caught.value.details["index"] == 2


@pytest.mark.parametrize(
    "options",
    [
        {"chunk_size": 0},
        {"workers": 0},
        {"workers": True},
        {"output": "guess"},
        {"error_policy": "ignore"},
        {"missing": "guess"},
    ],
)
def test_invalid_batch_options(options):
    with pytest.raises(BatchInputError):
        b.batch_map(lambda x: x, [1], **options)


def test_sessions_and_trade_dates_match_scalar():
    cal = calendar()
    dates = [D, D + timedelta(days=5)]
    actual = b.get_sessions_batch(dates, cal)
    assert actual == [sessions.get_session(cal, day) for day in dates]
    assert b.is_trading_day_batch(dates, cal) == [
        cal.is_trading_day(day) for day in dates
    ]
    assert b.session_duration_batch(actual, missing="propagate") == [
        sessions.session_duration(actual[0]),
        None,
    ]
    stamps = [datetime.combine(D, time(hour), UTC) for hour in (8, 10, 17)]
    assert b.trade_dates_for_timestamps_batch(stamps, cal) == [
        sessions.trade_date_for_timestamp(cal, stamp) for stamp in stamps
    ]


def test_mixed_timezones_dst_and_exact_duration():
    locals_ = [datetime(2027, 3, 28, 0), datetime(2027, 3, 29, 0)]
    resolved = b.resolve_local_times_batch(locals_, "Europe/London")
    assert resolved == [timezones.localise(stamp, "Europe/London") for stamp in locals_]
    assert b.elapsed_duration_batch(resolved[:1], resolved[1:]) == [timedelta(hours=23)]
    assert b.delivery_duration_batch(resolved[:1], resolved[1:]) == [
        timedelta(hours=23)
    ]
    stamps, zones = [PUB, PUB], ["Europe/London", "Asia/Tokyo"]
    assert b.convert_timezones_batch(stamps, zones) == [
        timezones.convert_timezone(stamp, zone) for stamp, zone in zip(stamps, zones)
    ]
    ambiguous = b.resolve_local_times_batch(
        [datetime(2027, 10, 31, 1, 30)], "Europe/London", error_policy="collect"
    )
    assert len(ambiguous.errors) == 1


def test_rules_holidays_and_history():
    rules = [CalendarDayOffsetRule(1), FixedDateRule(D)]
    assert b.evaluate_date_rules_batch(D, rules) == [D + timedelta(days=1), D]
    assert b.evaluate_date_rules_batch(D, rules, contexts=RuleContext()) == [
        D + timedelta(days=1),
        D,
    ]
    cal = HolidayCalendar(
        "BUSINESS.TEST", (HolidayRule("holiday", "Synthetic", "fixed", month=1, day=4),)
    )
    assert len(b.get_holidays_batch([D], cal)[0]) == 1
    definition = CalendarDefinition(
        "BUSINESS.TEST",
        "Synthetic",
        CalendarType.BUSINESS,
        "UTC",
        WeekMask.MON_FRI,
        (),
        (),
        (),
        date(2020, 1, 1),
        None,
        "1",
        CalendarProvenance(
            "Synthetic", published_at=UTCTimestamp(PUB), status=CalendarStatus.CONFIRMED
        ),
    )
    history = CalendarVersionHistory(definition.calendar_id).append_version(
        definition, recorded_at=PUB
    )
    assert b.get_calendar_versions_batch(history, ["1"])[0].version_id == "1"
    snapshots = b.get_calendar_snapshots_batch(history, [PUB], effective_dates=[D])
    assert snapshots[0].version == "1" and snapshots[0].is_business_day(D)


def test_numpy_shape_broadcast_missing_and_precision():
    np = pytest.importorskip("numpy")
    dates = np.array([[D], [D + timedelta(days=5)]], dtype=object)
    result = b.is_business_day_batch(dates)
    assert result.shape == (2, 1) and result.tolist() == [[True], [False]]
    assert b.add_business_days_batch(dates, np.array([0, 1])).shape == (2, 2)
    assert b.is_business_day_batch(
        np.array(["2027-01-04", "NaT"], dtype="datetime64[D]"), missing="propagate"
    ).tolist() == [True, None]
    fine = np.array(["2027-01-04T00:00:00.000000001"], dtype="datetime64[ns]")
    with pytest.raises(BatchCalculationError):
        b.elapsed_duration_batch(fine, fine)
    assert b.batch_map(lambda n: n + 1, np.array(1)) == 2
    assert b.is_business_day_batch(np.empty((0, 2), dtype=object)).shape == (0, 2)


def test_pandas_labels_dataframe_index_and_no_alignment():
    pd = pytest.importorskip("pandas")
    dates = pd.Series([D, D + timedelta(days=5)], index=["a", "b"], name="dates")
    result = b.is_business_day_batch(dates)
    assert (
        result.index.equals(dates.index)
        and result.name == "dates"
        and result.tolist() == [True, False]
    )
    offsets = pd.Series([1, 2], index=["b", "a"])
    with pytest.raises(BatchInputError):
        b.add_business_days_batch(dates, offsets)
    frame = pd.DataFrame({"one": [D], "two": [D]}, index=["row"])
    converted = b.is_business_day_batch(frame)
    assert converted.index.equals(frame.index) and converted.columns.equals(
        frame.columns
    )
    stamps = pd.DatetimeIndex([PUB, PUB + timedelta(hours=1)], name="timestamps")
    durations_ = b.elapsed_duration_batch(stamps, PUB + timedelta(hours=2))
    assert isinstance(durations_, pd.Index) and durations_.name == "timestamps"
    assert list(durations_) == [timedelta(hours=2), timedelta(hours=1)]
    issue = b.is_business_day_batch(
        pd.Series(["bad"], index=["problem"]), error_policy="collect"
    ).errors[0]
    assert issue.label == ("problem",)


def test_optional_arrow_polars_and_xarray():
    pa = pytest.importorskip("pyarrow")
    values = pa.array([D, D + timedelta(days=5)])
    assert b.is_business_day_batch(values).to_pylist() == [True, False]


def test_optional_polars():
    pl = pytest.importorskip("polars")
    values = pl.Series("dates", [D, D + timedelta(days=5)])
    assert b.is_business_day_batch(values).to_list() == [True, False]
    frame = pl.DataFrame({"dates": values})
    result = b.is_business_day_batch(frame)
    assert result.shape == frame.shape and result.columns == frame.columns


def test_optional_xarray():
    xr = pytest.importorskip("xarray")
    np = pytest.importorskip("numpy")
    values = xr.DataArray(
        np.array([D, D + timedelta(days=5)], dtype=object),
        dims=["observation"],
        coords={"observation": [4, 7]},
    )
    result = b.is_business_day_batch(values)
    assert result.dims == values.dims and result.coords.equals(values.coords)
    assert result.values.tolist() == [True, False]
    shifted = values.assign_coords(observation=[5, 8])
    with pytest.raises(BatchInputError):
        b.batch_map(lambda a, c: a, values, shifted)


# ---------------------------------------------------------------------------
# Comprehensive Verification of All 18 Required Batch Functions & Historical Batches
# ---------------------------------------------------------------------------


def test_all_18_required_batch_functions_exact_scalar_equivalence():
    from commodex.core.calendar import adjustments as adj
    from commodex.core.calendar import calendar_days as cd
    from commodex.core.calendar import counting as cnt
    from commodex.core.calendar import ordinals as ord_mod
    from commodex.core.calendar import trading_days as td
    from commodex.core.calendar.date_rules import BusinessDayOffsetRule, NthWeekdayRule
    from commodex.core.calendar.enums import EndOfMonthPolicy
    from commodex.core.calendar.types import YearMonth

    tcal = calendar()
    bcal = bd.BusinessDayCalendar(
        holidays=frozenset({date(2027, 1, 18), date(2027, 2, 15)})
    )
    dates = [date(2027, 1, 4), date(2027, 1, 18), date(2027, 1, 31), date(2028, 2, 29)]
    offsets = [-3, 0, 5, 1]

    # 1. is_business_day_batch
    assert b.is_business_day_batch(dates, bcal) == [
        bd.is_business_day(d, bcal) for d in dates
    ]

    # 2. is_trading_day_batch
    assert b.is_trading_day_batch(dates, tcal) == [
        td.is_trading_day(d, tcal) for d in dates
    ]

    # 3. is_calendar_day_batch
    assert b.is_calendar_day_batch(dates) == [
        cd.validate_civil_date(d) == d for d in dates
    ]
    mixed_inputs = [date(2027, 1, 4), datetime(2027, 1, 4, 12, 0, tzinfo=UTC), "bad"]
    collected = b.is_calendar_day_batch(mixed_inputs, error_policy="collect")
    assert collected.values == [True, None, None] and len(collected.errors) == 2

    # 4. add_calendar_days_batch (scalar+array, array+scalar, array+array)
    assert b.add_calendar_days_batch(dates[0], offsets) == [
        cd.add_days(dates[0], k) for k in offsets
    ]
    assert b.add_calendar_days_batch(dates, 10) == [cd.add_days(d, 10) for d in dates]
    assert b.add_calendar_days_batch(dates, offsets) == [
        cd.add_days(d, k) for d, k in zip(dates, offsets)
    ]

    # 5. add_calendar_months_batch
    assert b.add_calendar_months_batch(
        dates, offsets, end_of_month=EndOfMonthPolicy.PRESERVE
    ) == [
        cd.add_months(d, k, end_of_month=EndOfMonthPolicy.PRESERVE)
        for d, k in zip(dates, offsets)
    ]

    # 6. add_calendar_years_batch (explicit leap_day_policy for 2028-02-29 + 1 year)
    assert b.add_calendar_years_batch(dates, offsets, leap_day_policy="clamp") == [
        cd.add_years(d, k, leap_day_policy="clamp") for d, k in zip(dates, offsets)
    ]

    # 7. add_business_days_batch (scalar+array, array+scalar, array+array)
    assert b.add_business_days_batch(dates[0], offsets, bcal) == [
        bd.add_business_days(dates[0], k, bcal) for k in offsets
    ]
    assert b.add_business_days_batch(dates, 4, bcal) == [
        bd.add_business_days(d, 4, bcal) for d in dates
    ]
    assert b.add_business_days_batch(dates, offsets, bcal) == [
        bd.add_business_days(d, k, bcal) for d, k in zip(dates, offsets)
    ]

    # 8. add_trading_days_batch (scalar+array, array+scalar, array+array)
    assert b.add_trading_days_batch(dates[0], offsets, tcal) == [
        td.add_trading_days(dates[0], k, tcal) for k in offsets
    ]
    assert b.add_trading_days_batch(dates, 3, tcal) == [
        td.add_trading_days(d, 3, tcal) for d in dates
    ]
    assert b.add_trading_days_batch(dates, offsets, tcal) == [
        td.add_trading_days(d, k, tcal) for d, k in zip(dates, offsets)
    ]

    # 9. adjust_dates_batch (with mixed conventions)
    conventions = ["following", "preceding", "modified_following", "unadjusted"]
    assert b.adjust_dates_batch(dates, conventions, bcal) == [
        adj.adjust_date(d, conv, calendar=bcal) for d, conv in zip(dates, conventions)
    ]
    assert b.adjust_dates_batch(dates, "following", tcal, eligibility="trading") == [
        adj.adjust_date(d, "following", calendar=tcal, eligibility="trading")
        for d in dates
    ]

    # 10. business_day_distance_batch (including negative distances)
    ends = [date(2027, 1, 20), date(2027, 1, 4), date(2027, 2, 10), date(2028, 3, 5)]
    assert b.business_day_distance_batch(dates, ends, bcal) == [
        bd.business_day_distance(s, e, bcal) for s, e in zip(dates, ends)
    ]

    # 11. trading_day_distance_batch
    assert b.trading_day_distance_batch(dates, ends, tcal) == [
        td.trading_day_distance(s, e, tcal) for s, e in zip(dates, ends)
    ]

    # 12. count_business_days_batch
    ordered_starts = [min(s, e) for s, e in zip(dates, ends)]
    ordered_ends = [max(s, e) for s, e in zip(dates, ends)]
    assert b.count_business_days_batch(
        ordered_starts, ordered_ends, bcal, include_end=True
    ) == [
        cnt.count_business_days(s, e, calendar=bcal, include_end=True)
        for s, e in zip(ordered_starts, ordered_ends)
    ]

    # 13. count_trading_days_batch
    assert b.count_trading_days_batch(ordered_starts, ordered_ends, tcal) == [
        cnt.count_trading_days(s, e, calendar=tcal)
        for s, e in zip(ordered_starts, ordered_ends)
    ]

    # 14. nth_business_day_batch
    periods = [
        YearMonth(2027, 1),
        YearMonth(2027, 2),
        YearMonth(2027, 3),
        YearMonth(2028, 2),
    ]
    ords = [1, 5, -1, -2]
    assert b.nth_business_day_batch(periods, ords, bcal) == [
        bd.nth_business_day(p, n, bcal) for p, n in zip(periods, ords)
    ]

    # 15. nth_weekday_batch
    weekdays = [0, 2, 4, 0]
    wk_ords = [1, 4, -1, -2]
    assert b.nth_weekday_batch(periods, weekdays, wk_ords) == [
        ord_mod.nth_weekday(p, w, n) for p, w, n in zip(periods, weekdays, wk_ords)
    ]
    assert b.nth_weekday_batch(periods, weekdays, ords, invalid="clamp") == [
        ord_mod.nth_weekday(p, w, n, invalid="clamp")
        for p, w, n in zip(periods, weekdays, ords)
    ]

    # 16. month_end_batch
    assert b.month_end_batch(dates) == [cd.end_of_month(d) for d in dates]

    # 17. business_month_end_batch
    assert b.business_month_end_batch(dates, bcal) == [
        bd.last_business_day_of_month(d, calendar=bcal) for d in dates
    ]

    # 18. evaluate_date_rules_batch
    rules = [
        BusinessDayOffsetRule(2),
        NthWeekdayRule(4, -1),
        BusinessDayOffsetRule(-1),
        CalendarDayOffsetRule(10),
    ]
    assert b.evaluate_date_rules_batch(dates, rules, calendars=bcal) == [
        r.evaluate(d, calendar=bcal) for d, r in zip(dates, rules)
    ]


def test_mixed_historical_versions_and_as_of_broadcast_in_batches():
    from commodex.core.calendar import adjustments as adj
    from commodex.core.calendar import counting as cnt
    from commodex.core.calendar.date_rules import BusinessDayOffsetRule
    from commodex.core.calendar.enums import OverrideType
    from commodex.core.calendar.registry import CalendarRegistry
    from commodex.core.calendar.types import CalendarOverride, YearMonth

    t1 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    t_mid = datetime(2026, 12, 5, 18, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    t_after = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)

    reg = CalendarRegistry()
    reg.register_calendar(
        bd.BusinessDayCalendar(),
        calendar_id="BUSINESS.HIST",
        version="1.0",
        published_at=t1,
    )
    reg.register_calendar(
        bd.BusinessDayCalendar(
            holidays=frozenset({date(2026, 12, 24), date(2026, 12, 31)})
        ),
        calendar_id="BUSINESS.HIST",
        version="2.0",
        published_at=t2,
    )

    # Vectorised mixed as_of cutoffs on the same date!
    cutoffs = [t_mid, t_after]
    assert b.is_business_day_batch(
        date(2026, 12, 24), "BUSINESS.HIST", registry=reg, as_of=cutoffs
    ) == [True, False]

    assert b.add_business_days_batch(
        date(2026, 12, 23), 1, "BUSINESS.HIST", registry=reg, as_of=cutoffs, workers=2
    ) == [date(2026, 12, 24), date(2026, 12, 25)]

    assert b.adjust_dates_batch(
        date(2026, 12, 24), "following", "BUSINESS.HIST", registry=reg, as_of=cutoffs
    ) == [date(2026, 12, 24), date(2026, 12, 25)]

    assert b.count_business_days_batch(
        date(2026, 12, 23),
        date(2026, 12, 26),
        "BUSINESS.HIST",
        registry=reg,
        as_of=cutoffs,
    ) == [
        cnt.count_business_days(
            date(2026, 12, 23),
            date(2026, 12, 26),
            calendar="BUSINESS.HIST",
            registry=reg,
            as_of=c,
        )
        for c in cutoffs
    ]

    # Vectorised mixed explicit versions ("1.0" vs "2.0") in one batch!
    versions = ["1.0", "2.0"]
    assert b.business_month_end_batch(
        date(2026, 12, 15),
        "BUSINESS.HIST",
        registry=reg,
        versions=versions,
        as_of=t_after,
    ) == [date(2026, 12, 31), date(2026, 12, 30)]

    assert b.nth_business_day_batch(
        YearMonth(2026, 12),
        -1,
        "BUSINESS.HIST",
        registry=reg,
        versions=versions,
        as_of=t_after,
    ) == [date(2026, 12, 31), date(2026, 12, 30)]

    assert b.evaluate_date_rules_batch(
        date(2026, 12, 23),
        BusinessDayOffsetRule(1),
        calendars="BUSINESS.HIST",
        registry=reg,
        as_of=cutoffs,
    ) == [date(2026, 12, 24), date(2026, 12, 25)]

    # Mixed CalendarVersionHistory instances in a single batch
    def1 = CalendarDefinition(
        "BUSINESS.LEDGER",
        "Ledger",
        CalendarType.BUSINESS,
        "UTC",
        WeekMask.MON_FRI,
        (),
        (),
        (),
        date(2020, 1, 1),
        None,
        "1.0",
        CalendarProvenance(
            "Notice 1", published_at=UTCTimestamp(t1), status=CalendarStatus.CONFIRMED
        ),
    )
    def2 = CalendarDefinition(
        "BUSINESS.LEDGER",
        "Ledger",
        CalendarType.BUSINESS,
        "UTC",
        WeekMask.MON_FRI,
        (),
        (),
        (
            CalendarOverride(
                date(2026, 12, 24),
                "Closed",
                OverrideType.CLOSURE,
                published_at=UTCTimestamp(t2),
            ),
        ),
        date(2020, 1, 1),
        None,
        "2.0",
        CalendarProvenance(
            "Notice 2", published_at=UTCTimestamp(t2), status=CalendarStatus.CONFIRMED
        ),
    )
    history = (
        CalendarVersionHistory("BUSINESS.LEDGER")
        .append_version(def1, recorded_at=t1, published_at=t1)
        .append_version(def2, recorded_at=t2, published_at=t2)
    )
    assert b.add_business_days_batch(date(2026, 12, 23), 1, history, as_of=cutoffs) == [
        date(2026, 12, 24),
        date(2026, 12, 25),
    ]
    assert b.adjust_dates_batch(
        date(2026, 12, 24), "following", history, as_of=cutoffs
    ) == [
        adj.adjust_date(date(2026, 12, 24), "following", calendar=history, as_of=c)
        for c in cutoffs
    ]


def test_arrow_pandas_numpy_across_new_batch_functions():
    np = pytest.importorskip("numpy")
    pd = pytest.importorskip("pandas")
    pa = pytest.importorskip("pyarrow")

    # Arrow array preservation & missing propagation
    arrow_dates = pa.array([date(2027, 1, 15), None, date(2028, 2, 10)])
    month_ends = b.month_end_batch(arrow_dates, missing="propagate")
    assert isinstance(month_ends, pa.Array)
    assert month_ends.to_pylist() == [date(2027, 1, 31), None, date(2028, 2, 29)]

    shifted = b.add_calendar_months_batch(
        pa.array([date(2027, 1, 31), date(2027, 3, 31)]), [1, 1]
    )
    assert isinstance(shifted, pa.Array)
    assert shifted.to_pylist() == [date(2027, 2, 28), date(2027, 4, 30)]

    # Pandas Series index preservation across adjust_dates_batch & business_month_end_batch
    series = pd.Series(
        [date(2027, 1, 31), date(2027, 2, 28)], index=["jan", "feb"], name="expiry"
    )
    bme = b.business_month_end_batch(series)
    assert (
        isinstance(bme, pd.Series)
        and bme.index.equals(series.index)
        and bme.name == "expiry"
    )
    assert bme.tolist() == [date(2027, 1, 29), date(2027, 2, 26)]

    # NumPy 2D shape preservation across count_business_days_batch
    starts_2d = np.array(
        [[date(2027, 1, 4), date(2027, 1, 11)], [date(2027, 2, 1), date(2027, 2, 8)]],
        dtype=object,
    )
    counts_2d = b.count_business_days_batch(starts_2d, date(2027, 3, 1))
    assert isinstance(counts_2d, np.ndarray) and counts_2d.shape == (2, 2)


def test_all_11_contract_tenor_and_prompt_batch_functions():
    pd = pytest.importorskip("pandas")
    from commodex.core.calendar.contract_cycles import (
        ListingStatus,
        get_contract_cycle,
        resolve_cash_prompt,
        resolve_three_month_prompt,
    )
    from commodex.core.calendar.prompt_codes import YearResolutionPolicy
    from commodex.core.calendar.tenors import (
        Season,
        YearMonth,
        YearQuarter,
        generate_contract_strip,
    )

    # 1. encode_months_batch & 2. decode_months_batch
    assert b.encode_months_batch([1, 6, 12]) == ["F", "M", "Z"]
    assert b.decode_months_batch(["F", "M", "Z"]) == [1, 6, 12]
    enc_err = b.encode_months_batch([1, 13], error_policy="collect")
    assert enc_err.values == ["F", None] and len(enc_err.errors) == 1

    # 3. parse_prompt_codes_batch & 4. format_prompt_codes_batch (scalar vs series + mixed historical refs)
    ref1 = date(1995, 1, 1)
    ref2 = date(2025, 1, 1)
    parsed = b.parse_prompt_codes_batch(["Z7", "Z7"], reference_dates=[ref1, ref2])
    assert parsed == [YearMonth(1997, 12), YearMonth(2027, 12)]
    formatted = b.format_prompt_codes_batch(
        pd.Series([YearMonth(2027, 1), YearMonth(2027, 12)], index=["front", "back"]),
        year_digits=2,
    )
    assert isinstance(formatted, pd.Series) and formatted.tolist() == ["F27", "Z27"]

    # 5. resolve_contract_years_batch
    assert b.resolve_contract_years_batch(
        ["7", "28"],
        reference_dates=date(2025, 6, 1),
        policy=YearResolutionPolicy.FUTURE_ONLY,
    ) == [2027, 2028]

    # 6. resolve_relative_tenors_batch
    resolved_rels = b.resolve_relative_tenors_batch(
        ["M+1", "Q+1"],
        reference_dates=date(2027, 1, 15),
    )
    assert resolved_rels == [YearMonth(2027, 2), YearQuarter(2027, 2)]

    # 7. offset_tenors_batch
    assert b.offset_tenors_batch(
        [YearMonth(2027, 12), YearMonth(2027, 1)], [1, -1]
    ) == [
        YearMonth(2028, 1),
        YearMonth(2026, 12),
    ]

    # 8. generate_contract_chains_batch & 9. validate_contract_listings_batch
    corn = get_contract_cycle("CBOT.CORN.ZC")
    soya = get_contract_cycle("CBOT.SOYBEANS.ZS")
    chains = b.generate_contract_chains_batch([corn, soya], date(2026, 6, 1))
    assert (
        len(chains) == 2
        and YearMonth(2027, 1) not in chains[0]
        and YearMonth(2027, 1) in chains[1]
    )
    statuses = b.validate_contract_listings_batch(
        [corn, soya],
        YearMonth(2027, 1),
        reference_dates=date(2026, 6, 1),
        error_policy="collect",
    )
    assert statuses.values[0] is None and len(statuses.errors) == 1
    assert statuses.values[1] == ListingStatus.ACTIVE

    # 10. resolve_lme_prompts_batch
    ref_lme = date(2027, 3, 16)
    lme_res = b.resolve_lme_prompts_batch(
        [ref_lme, ref_lme], prompt_kinds=["CASH", "3M"], product_id="CAD"
    )
    assert lme_res == [
        resolve_cash_prompt(ref_lme, product_id="CAD"),
        resolve_three_month_prompt(ref_lme, product_id="CAD"),
    ]

    # 11. expand_contract_strips_batch
    s1 = generate_contract_strip([YearMonth(2027, 1), YearMonth(2027, 2)])
    s2 = Season(2027, "SUMMER")
    expanded = b.expand_contract_strips_batch([s1, s2], granularity="monthly")
    assert expanded[0] == (YearMonth(2027, 1), YearMonth(2027, 2))
    assert expanded[1] == tuple(YearMonth(2027, m) for m in range(4, 10))
