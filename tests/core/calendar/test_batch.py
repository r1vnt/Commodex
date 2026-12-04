"""Scalar equivalence, broadcasting, exactness and bounded calendar streaming."""
from datetime import date, datetime, time, timedelta, timezone

import pytest

from commodex.core.calendar import batch as b
from commodex.core.calendar import business_days as bd
from commodex.core.calendar import sessions, timezones
from commodex.core.calendar.date_rules import CalendarDayOffsetRule, FixedDateRule, RuleContext
from commodex.core.calendar.enums import CalendarStatus, CalendarType
from commodex.core.calendar.exceptions import BatchCalculationError, BatchInputError
from commodex.core.calendar.holidays import HolidayCalendar, HolidayRule
from commodex.core.calendar.policies import BatchErrorPolicy
from commodex.core.calendar.types import CalendarDefinition, CalendarProvenance, UTCTimestamp, WeekMask
from commodex.core.calendar.versioning import CalendarVersionHistory


D = date(2027, 1, 4)
PUB = datetime(2026, 1, 1, tzinfo=timezone.utc)


def calendar():
    source = CalendarProvenance("Synthetic", published_at=UTCTimestamp(PUB), status=CalendarStatus.CONFIRMED)
    return sessions.SessionCalendar("TRADING.TEST", "Europe/London", (sessions.SessionSchedule(
        (sessions.SessionTemplate("day", time(9), time(17)),), provenance=source),))


def test_required_business_operations_match_scalar():
    dates = [D, D + timedelta(days=5), D + timedelta(days=6)]
    cal = bd.BusinessDayCalendar(holidays=frozenset((D,)))
    assert b.is_business_day_batch(dates, cal) == [bd.is_business_day(day, cal) for day in dates]
    assert b.is_business_day_batch(tuple(dates)) == tuple(bd.is_business_day(day) for day in dates)
    assert b.is_business_day_batch(iter(dates)) == [bd.is_business_day(day) for day in dates]
    assert b.adjust_business_days_batch(dates, calendars=cal) == [bd.adjust_business_day(day, calendar=cal) for day in dates]
    assert b.add_business_days_batch(dates, [-2, 0, 3], cal) == [bd.add_business_days(day, n, cal) for day, n in zip(dates, [-2, 0, 3])]
    assert b.business_days_between_batch(D, dates, cal) == [bd.business_days_between(D, day, cal) for day in dates]


def test_mixed_calendars_and_multidimensional_broadcast():
    calendars = [bd.BusinessDayCalendar(), bd.BusinessDayCalendar(weekmask=WeekMask.ALL_DAYS)]
    weekend = D + timedelta(days=5)
    assert b.is_business_day_batch([weekend, weekend], calendars) == [False, True]
    result = b.add_business_days_batch([[D], [D + timedelta(days=1)]], [0, 1, 2])
    assert result == [[bd.add_business_days(day, n) for n in (0, 1, 2)] for day in (D, D + timedelta(days=1))]
    assert b.batch_map(lambda a, c: a + c, (1, 2), 3) == (4, 5)
    assert b.batch_map(lambda a: a + 1, 3) == 4
    assert b.batch_map(lambda a: a, []) == []
    with pytest.raises(BatchInputError):
        b.batch_map(lambda a, c: a, [1, 2], [1, 2, 3])
    with pytest.raises(BatchInputError):
        b.batch_map(lambda a: a, [[1], [2, 3]])


def test_partial_errors_missing_and_atomic_failure():
    values = [D, "invalid date", None, D + timedelta(days=5)]
    result = b.is_business_day_batch(values, error_policy=BatchErrorPolicy("collect"), missing="propagate")
    assert isinstance(result, b.BatchResult)
    assert result.values == [True, None, None, False]
    assert result.missing == (2,) and result.shape == (4,)
    assert result.errors[0].index == 1 and result.errors[0].position == (1,)
    assert isinstance(result.errors[0].error, TypeError) and not result.successful
    assert b.is_business_day_batch(values, error_policy="mask", missing="propagate") == result.values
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
    chunks = b.iter_batches(lambda a, n: 10 // (a - n), dates(), 2, chunk_size=3, error_policy="collect")
    first = next(chunks)
    assert consumed == [0, 1, 2]
    assert first.values == [-5, -10, None] and first.errors[0].index == 2
    rest = list(chunks)
    assert sum(len(chunk.values) for chunk in (first, *rest)) == 10
    assert consumed == list(range(10))
    assert list(b.iter_batches(lambda a: len(a), iter(((1, 2), (3,))), chunk_size=1))[0].values == [2]
    with pytest.raises(BatchInputError):
        list(b.iter_batches(lambda a, c: a, iter((1, 2)), iter((1,)), chunk_size=2))
    with pytest.raises(BatchInputError):
        list(b.iter_batches(lambda a: a, 1))


def test_parallel_order_and_scalar_equivalence():
    dates = [D + timedelta(days=i) for i in range(100)]
    assert b.is_business_day_batch(dates, workers=4, chunk_size=7) == b.is_business_day_batch(dates)
    result = b.batch_map(lambda n: 1 // n, [3, 0, 1, 0], workers=3, chunk_size=2, error_policy="collect")
    assert result.values == [0, None, 1, None]
    assert [issue.index for issue in result.errors] == [1, 3]


def test_precomputed_indexes_preserve_half_open_counting():
    from commodex.core.calendar.cache import BusinessDayIndex
    from commodex.core.calendar.types import DateRange
    end = D + timedelta(days=14)
    index = BusinessDayIndex("BUSINESS.TEST", "1", DateRange(D, end), bd.business_date_range(D, end), "a" * 64)
    dates = [D + timedelta(days=offset) for offset in range(14)]
    assert b.is_business_day_batch(dates, indexes=index) == b.is_business_day_batch(dates)
    assert b.business_days_between_batch(D, dates, indexes=index) == b.business_days_between_batch(D, dates)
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


@pytest.mark.parametrize("options", [{"chunk_size": 0}, {"workers": 0}, {"workers": True}, {"output": "guess"},
    {"error_policy": "ignore"}, {"missing": "guess"}])
def test_invalid_batch_options(options):
    with pytest.raises(BatchInputError):
        b.batch_map(lambda x: x, [1], **options)


def test_sessions_and_trade_dates_match_scalar():
    cal = calendar()
    dates = [D, D + timedelta(days=5)]
    actual = b.get_sessions_batch(dates, cal)
    assert actual == [sessions.get_session(cal, day) for day in dates]
    assert b.is_trading_day_batch(dates, cal) == [cal.is_trading_day(day) for day in dates]
    assert b.session_duration_batch(actual, missing="propagate") == [sessions.session_duration(actual[0]), None]
    stamps = [datetime.combine(D, time(hour), timezone.utc) for hour in (8, 10, 17)]
    assert b.trade_dates_for_timestamps_batch(stamps, cal) == [sessions.trade_date_for_timestamp(cal, stamp) for stamp in stamps]


def test_mixed_timezones_dst_and_exact_duration():
    locals_ = [datetime(2027, 3, 28, 0), datetime(2027, 3, 29, 0)]
    resolved = b.resolve_local_times_batch(locals_, "Europe/London")
    assert resolved == [timezones.localise(stamp, "Europe/London") for stamp in locals_]
    assert b.elapsed_duration_batch(resolved[:1], resolved[1:]) == [timedelta(hours=23)]
    assert b.delivery_duration_batch(resolved[:1], resolved[1:]) == [timedelta(hours=23)]
    stamps, zones = [PUB, PUB], ["Europe/London", "Asia/Tokyo"]
    assert b.convert_timezones_batch(stamps, zones) == [timezones.convert_timezone(stamp, zone) for stamp, zone in zip(stamps, zones)]
    ambiguous = b.resolve_local_times_batch([datetime(2027, 10, 31, 1, 30)], "Europe/London", error_policy="collect")
    assert len(ambiguous.errors) == 1


def test_rules_holidays_and_history():
    rules = [CalendarDayOffsetRule(1), FixedDateRule(D)]
    assert b.evaluate_date_rules_batch(D, rules) == [D + timedelta(days=1), D]
    assert b.evaluate_date_rules_batch(D, rules, contexts=RuleContext()) == [D + timedelta(days=1), D]
    cal = HolidayCalendar("BUSINESS.TEST", (HolidayRule("holiday", "Synthetic", "fixed", month=1, day=4),))
    assert len(b.get_holidays_batch([D], cal)[0]) == 1
    definition = CalendarDefinition("BUSINESS.TEST", "Synthetic", CalendarType.BUSINESS, "UTC", WeekMask.MON_FRI,
        (), (), (), date(2020, 1, 1), None, "1", CalendarProvenance("Synthetic", published_at=UTCTimestamp(PUB), status=CalendarStatus.CONFIRMED))
    history = CalendarVersionHistory(definition.calendar_id).append_version(definition, recorded_at=PUB)
    assert b.get_calendar_versions_batch(history, ["1"])[0].version_id == "1"
    snapshots = b.get_calendar_snapshots_batch(history, [PUB], effective_dates=[D])
    assert snapshots[0].version == "1" and snapshots[0].is_business_day(D)


def test_numpy_shape_broadcast_missing_and_precision():
    np = pytest.importorskip("numpy")
    dates = np.array([[D], [D + timedelta(days=5)]], dtype=object)
    result = b.is_business_day_batch(dates)
    assert result.shape == (2, 1) and result.tolist() == [[True], [False]]
    assert b.add_business_days_batch(dates, np.array([0, 1])).shape == (2, 2)
    assert b.is_business_day_batch(np.array(["2027-01-04", "NaT"], dtype="datetime64[D]"), missing="propagate").tolist() == [True, None]
    fine = np.array(["2027-01-04T00:00:00.000000001"], dtype="datetime64[ns]")
    with pytest.raises(BatchCalculationError):
        b.elapsed_duration_batch(fine, fine)
    assert b.batch_map(lambda n: n + 1, np.array(1)) == 2
    assert b.is_business_day_batch(np.empty((0, 2), dtype=object)).shape == (0, 2)


def test_pandas_labels_dataframe_index_and_no_alignment():
    pd = pytest.importorskip("pandas")
    dates = pd.Series([D, D + timedelta(days=5)], index=["a", "b"], name="dates")
    result = b.is_business_day_batch(dates)
    assert result.index.equals(dates.index) and result.name == "dates" and result.tolist() == [True, False]
    offsets = pd.Series([1, 2], index=["b", "a"])
    with pytest.raises(BatchInputError):
        b.add_business_days_batch(dates, offsets)
    frame = pd.DataFrame({"one": [D], "two": [D]}, index=["row"])
    converted = b.is_business_day_batch(frame)
    assert converted.index.equals(frame.index) and converted.columns.equals(frame.columns)
    stamps = pd.DatetimeIndex([PUB, PUB + timedelta(hours=1)], name="timestamps")
    durations_ = b.elapsed_duration_batch(stamps, PUB + timedelta(hours=2))
    assert isinstance(durations_, pd.Index) and durations_.name == "timestamps"
    assert list(durations_) == [timedelta(hours=2), timedelta(hours=1)]
    issue = b.is_business_day_batch(pd.Series(["bad"], index=["problem"]), error_policy="collect").errors[0]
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
    values = xr.DataArray(np.array([D, D + timedelta(days=5)], dtype=object), dims=["observation"], coords={"observation": [4, 7]})
    result = b.is_business_day_batch(values)
    assert result.dims == values.dims and result.coords.equals(values.coords)
    assert result.values.tolist() == [True, False]
    shifted = values.assign_coords(observation=[5, 8])
    with pytest.raises(BatchInputError):
        b.batch_map(lambda a, c: a, values, shifted)
