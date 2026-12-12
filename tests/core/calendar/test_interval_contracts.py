"""All interval operations: independent finite-set oracles and temporal boundaries."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from commodex.core.calendar import intervals as i
from commodex.core.calendar.exceptions import (
    IncompatibleIntervalError,
    InvalidDateRangeError,
    InvalidDurationError,
    InvalidIntervalError,
    InvalidOffsetError,
)
from commodex.core.calendar.timezones import local_day_bounds, localise
from commodex.core.calendar.types import (
    CalendarDayOffset,
    DateRange,
    IntervalSet,
    TimeInterval,
    UTCTimestamp,
)

D = date(2026, 1, 1)
T = datetime(2026, 1, 1, tzinfo=UTC)


def point(n, kind):
    return (
        D + timedelta(days=n)
        if kind == "date"
        else UTCTimestamp(T + timedelta(minutes=n))
    )


def interval(a, b, kind="date"):
    return (DateRange if kind == "date" else TimeInterval)(
        point(a, kind), point(b, kind)
    )


def model(pairs, kind):
    return IntervalSet(interval(min(a, b), max(a, b), kind) for a, b in pairs)


def members(intervals, kind):
    return {n for n in range(20) if i.contains(intervals, point(n, kind))}


@pytest.mark.parametrize("kind", ["date", "time"])
@settings(max_examples=60, deadline=None)
@given(
    left=st.lists(st.tuples(st.integers(0, 20), st.integers(0, 20)), max_size=8),
    right=st.lists(st.tuples(st.integers(0, 20), st.integers(0, 20)), max_size=8),
)
def test_set_arithmetic_matches_independent_discrete_membership(kind, left, right):
    a, b = model(left, kind), model(right, kind)
    oracle_a = {n for x, y in left for n in range(min(x, y), max(x, y))}
    oracle_b = {n for x, y in right for n in range(min(x, y), max(x, y))}
    assert members(i.union(a, b), kind) == oracle_a | oracle_b
    assert members(i.intersection(a, b), kind) == oracle_a & oracle_b
    assert members(i.difference(a, b), kind) == oracle_a - oracle_b
    assert members(i.symmetric_difference(a, b), kind) == oracle_a ^ oracle_b
    assert i.contains(a, b) == (oracle_b <= oracle_a)
    assert i.overlaps(a, b) == bool(oracle_a & oracle_b)
    domain = interval(0, 20, kind)
    assert members(i.complement(a, domain), kind) == set(range(20)) - oracle_a
    assert members(i.find_gaps(a, domain=domain), kind) == set(range(20)) - oracle_a
    assert i.normalise_intervals(reversed(a.intervals)) == a
    assert i.normalise_intervals(a) is a
    assert i.union(a, a) == a


@pytest.mark.parametrize("kind", ["date", "time"])
def test_half_open_endpoints_empty_sets_adjacency_and_disjoint_unions(kind):
    a, b, gap = interval(0, 2, kind), interval(4, 6, kind), interval(2, 4, kind)
    assert i.contains(a, point(0, kind)) and not i.contains(a, point(2, kind))
    assert i.is_adjacent(a, gap) and not i.overlaps(a, gap)
    assert i.is_adjacent(IntervalSet([a]), IntervalSet([gap]))
    assert not i.is_adjacent(IntervalSet(), a)
    assert not i.is_adjacent(IntervalSet([a]), a)
    assert i.union(a, b).intervals == (a, b)
    assert i.find_gaps([a, b]).intervals == (gap,)
    assert i.find_gaps([]).is_empty()
    assert i.find_gaps([a]).is_empty()
    assert i.contains(IntervalSet(), interval(10, 10, kind))
    assert i.intersection(IntervalSet(), a, b).is_empty()
    assert i.clip_interval(a, b).is_empty()
    assert i.clip_interval(b, a).is_empty()
    assert i.clip_interval(IntervalSet([a, b]), gap).is_empty()


@pytest.mark.parametrize("kind", ["date", "time"])
def test_splitting_partitioning_and_transformations_preserve_exact_extent(kind):
    span = interval(0, 10, kind)
    cuts = [
        point(0, kind),
        point(4, kind),
        point(4, kind),
        point(10, kind),
        point(20, kind),
    ]
    assert i.split_interval(span, cuts) == (interval(0, 4, kind), interval(4, 10, kind))
    cut_window = interval(2, 6, kind)
    assert i.split_interval(span, cut_window) == i.split_interval(
        span, IntervalSet([cut_window])
    )
    assert i.split_interval(span, [IntervalSet([cut_window])]) == i.split_interval(
        span, cut_window
    )
    assert i.split_interval(IntervalSet([span]), point(5, kind)) == (
        interval(0, 5, kind),
        interval(5, 10, kind),
    )
    step = CalendarDayOffset(3) if kind == "date" else timedelta(minutes=3)
    parts = i.partition(span, step)
    assert parts == tuple(
        interval(a, b, kind) for a, b in [(0, 3), (3, 6), (6, 9), (9, 10)]
    )
    assert i.normalise_intervals(parts).intervals == (span,)
    with pytest.raises(InvalidDurationError):
        i.partition(span, step, exact_multiple=True)
    assert i.partition(span, [point(5, kind)]) == (
        interval(0, 5, kind),
        interval(5, 10, kind),
    )
    delta = 2 if kind == "date" else timedelta(minutes=2)
    assert i.shift_interval(span, delta) == interval(2, 12, kind)
    assert i.shift_interval(IntervalSet([span]), delta).intervals == (
        interval(2, 12, kind),
    )
    assert i.expand_interval(span, delta) == interval(-2, 12, kind)
    assert i.contract_interval(i.expand_interval(span, delta), delta) == span
    assert i.contract_interval(IntervalSet([span]), delta).intervals == (
        interval(2, 8, kind),
    )
    assert i.expand_interval(IntervalSet([span]), delta).intervals == (
        interval(-2, 12, kind),
    )
    assert i.coverage_fraction(interval(0, 5, kind), span) == Decimal(".5")
    assert i.coverage_fraction(interval(11, 12, kind), span) == 0


@pytest.mark.parametrize("kind", ["date", "time"])
def test_empty_intervals_remain_empty_and_exact_contraction_is_valid(kind):
    empty = interval(5, 5, kind)
    delta = 1 if kind == "date" else timedelta(minutes=1)
    assert i.align_intervals(empty, "month" if kind == "date" else "hour") == empty
    assert i.expand_interval(empty, delta) == empty
    assert i.contract_interval(empty, delta, empty_if_inverted=False) == empty
    assert (
        i.contract_interval(interval(4, 6, kind), delta, empty_if_inverted=False)
        == empty
    )
    assert i.partition(empty, delta) == ()
    assert i.resample_intervals(IntervalSet(), "day") == ()
    for operation in (i.shift_interval, i.expand_interval, i.contract_interval):
        assert operation(IntervalSet(), delta).is_empty()
    with pytest.raises(InvalidDurationError):
        i.coverage_fraction(empty, empty)


def test_large_dates_and_long_timestamp_spans_retain_microseconds_without_overflow():
    near_limit = DateRange(date.max - timedelta(days=1), date.max)
    assert i.partition(near_limit, 10**30) == (near_limit,)
    assert i.contract_interval(near_limit, 10**30).is_empty()
    start = UTCTimestamp(datetime(2000, 1, 1, tzinfo=UTC))
    century = timedelta(days=36525)
    span = TimeInterval(start, start + century * 3 + timedelta(microseconds=1))
    with pytest.raises(InvalidDurationError):
        i.partition(span, century, exact_multiple=True)
    assert i.partition(span, century)[-1].duration == timedelta(microseconds=1)
    stamp = UTCTimestamp(datetime(2500, 1, 1, microsecond=1, tzinfo=UTC))
    tiny = TimeInterval(stamp, stamp + timedelta(microseconds=1))
    assert i.align_intervals(tiny, timedelta(microseconds=1)) == tiny
    assert i.contract_interval(tiny, timedelta.max).is_empty()
    near_time_limit = TimeInterval(
        datetime.max.replace(tzinfo=UTC) - timedelta(microseconds=1),
        datetime.max.replace(tzinfo=UTC),
    )
    assert i.partition(near_time_limit, timedelta(days=1)) == (near_time_limit,)
    before_epoch = TimeInterval(
        datetime(1969, 12, 31, 23, 59, 59, 999999, tzinfo=UTC),
        datetime(1970, 1, 1, tzinfo=UTC),
    )
    assert (
        i.align_intervals(
            before_epoch, timedelta(microseconds=2)
        ).start.value.microsecond
        == 999998
    )


@pytest.mark.parametrize("frequency", ["day", "week", "month", "quarter", "year"])
@pytest.mark.parametrize("direction", ["enclose", "interior", "floor", "ceil"])
def test_date_alignment_and_calendar_resampling_reconstruct_extent(
    frequency, direction
):
    target = DateRange(date(2025, 12, 18), date(2026, 3, 12))
    aligned = i.align_intervals(target, frequency, direction=direction, week_start=6)
    if direction == "enclose":
        assert i.contains(aligned, target)
    elif direction == "interior":
        assert i.contains(target, aligned)
    pieces = i.resample_intervals(target, frequency, mode="intersect", week_start=6)
    assert i.normalise_intervals(pieces).intervals == (target,)


@pytest.mark.parametrize("direction", ["enclose", "interior", "floor", "ceil"])
def test_time_alignment_normalises_frequency_and_keeps_empty_interior(direction):
    target = TimeInterval(T + timedelta(minutes=10), T + timedelta(minutes=20))
    result = i.align_intervals(target, " HOUR ", direction=direction)
    if direction == "enclose":
        assert result == TimeInterval(T, T + timedelta(hours=1))
    else:
        assert result.is_empty()


def test_resampling_retains_holes_and_distinguishes_cover_from_contained():
    span = IntervalSet([interval(1, 3, "time"), interval(7, 9, "time")])
    assert i.resample_intervals(span, timedelta(minutes=5), mode="contained") == ()
    assert i.resample_intervals(span, timedelta(minutes=5), mode="cover") == (
        interval(0, 5, "time"),
        interval(5, 10, "time"),
    )
    assert i.resample_intervals(span, timedelta(minutes=5)) == span.intervals
    assert i.resample_intervals(interval(0, 5), 2) == (
        interval(0, 2),
        interval(2, 4),
        interval(4, 5),
    )


@pytest.mark.parametrize(
    "day,hours", [(date(2026, 3, 29), 23), (date(2026, 10, 25), 25)]
)
def test_dst_local_day_buckets_conserve_elapsed_time(day, hours):
    full_day = local_day_bounds(day, "Europe/London")
    assert full_day.duration == timedelta(hours=hours)
    pieces = i.resample_intervals(full_day, "half_hour")
    assert len(pieces) == hours * 2
    assert sum((p.duration for p in pieces), timedelta()) == full_day.duration
    assert i.resample_intervals(
        full_day, "local_day", tz="Europe/London", mode="contained"
    ) == (full_day,)


def test_weekday_coverage_and_skipped_civil_day_do_not_invent_time():
    reference = DateRange(date(2026, 1, 5), date(2026, 1, 12))
    covered = DateRange(date(2026, 1, 5), date(2026, 1, 7))
    assert i.coverage_fraction(
        covered, reference, business_calendar=lambda d: d.weekday() < 5
    ) == Decimal(".4")
    with pytest.raises(InvalidDurationError):
        i.coverage_fraction(reference, reference, business_calendar=lambda d: False)
    skipped = TimeInterval(
        localise(datetime(2011, 12, 29), "Pacific/Apia"),
        localise(datetime(2012, 1, 1), "Pacific/Apia"),
    )
    days = i.resample_intervals(
        skipped, "local_day", tz="Pacific/Apia", mode="contained"
    )
    assert len(days) == 2 and sum((p.duration for p in days), timedelta()) == timedelta(
        days=2
    )


@pytest.mark.parametrize("invalid", [True, -1, 7, 0.5])
def test_week_start_rejects_invalid_values(invalid):
    with pytest.raises(InvalidOffsetError):
        i.align_intervals(interval(0, 1), "week", week_start=invalid)


def test_invalid_parameters_cannot_hide_behind_empty_or_single_interval_inputs():
    date_interval, time_interval = interval(0, 1), interval(0, 1, "time")
    with pytest.raises(InvalidDurationError):
        i.merge_intervals([date_interval], bridge_gaps_up_to=-1)
    with pytest.raises(InvalidDurationError):
        i.merge_intervals([], bridge_gaps_up_to=timedelta(days=-1))
    with pytest.raises(InvalidOffsetError):
        i.align_intervals(date_interval, "day", day_start=time(0, tzinfo=UTC))
    with pytest.raises(IncompatibleIntervalError):
        i.coverage_fraction(
            time_interval, time_interval, business_calendar=lambda d: True
        )
    with pytest.raises(InvalidDurationError):
        i.partition(date_interval, 0)
    with pytest.raises(InvalidDurationError):
        i.partition(time_interval, timedelta())
    with pytest.raises(IncompatibleIntervalError):
        i.normalise_intervals("2026-01-01")
    with pytest.raises(IncompatibleIntervalError):
        i.union(date_interval, time_interval)
    with pytest.raises(InvalidIntervalError):
        i.resample_intervals(date_interval, "day", mode="invalid")


@pytest.mark.parametrize("kind", ["date", "time"])
def test_gap_bridging_is_explicit_validated_and_threshold_inclusive(kind):
    pieces = [interval(0, 2, kind), interval(3, 5, kind), interval(8, 10, kind)]
    one = 1 if kind == "date" else timedelta(minutes=1)
    assert i.merge_intervals(pieces, bridge_gaps_up_to=one).intervals == (
        interval(0, 5, kind),
        pieces[-1],
    )
    assert i.merge_intervals([pieces[0]], bridge_gaps_up_to=one).intervals == (
        pieces[0],
    )
    assert i.merge_intervals([], bridge_gaps_up_to=one).is_empty()
    assert i.clip_interval(interval(0, 5, kind), interval(2, 8, kind)) == interval(
        2, 5, kind
    )
    assert i.split_interval(interval(0, 10, kind), [interval(2, 4, kind)]) == (
        interval(0, 2, kind),
        interval(2, 4, kind),
        interval(4, 10, kind),
    )


@pytest.mark.parametrize(
    "operation", [i.shift_interval, i.expand_interval, i.contract_interval]
)
def test_transformations_reject_non_intervals(operation):
    with pytest.raises(IncompatibleIntervalError):
        operation(object(), 1)


@pytest.mark.parametrize("operation", [i.expand_interval, i.contract_interval])
def test_transformations_validate_temporal_offset_kind_and_sign(operation):
    with pytest.raises(InvalidOffsetError):
        operation(interval(0, 1), True)
    with pytest.raises(InvalidDurationError):
        operation(interval(0, 1, "time"), 1)
    with pytest.raises(InvalidDurationError):
        operation(interval(0, 1, "time"), timedelta(minutes=-1))


def test_remaining_invalid_argument_contracts():
    with pytest.raises(IncompatibleIntervalError):
        i.union(object(), interval(0, 1))
    with pytest.raises(IncompatibleIntervalError):
        i.resample_intervals(object(), "day")
    with pytest.raises(IncompatibleIntervalError):
        i.contains(object(), point(0, "date"))
    with pytest.raises(IncompatibleIntervalError):
        i.contains(interval(0, 1), point(0, "time"))
    with pytest.raises(IncompatibleIntervalError):
        i.split_interval(interval(0, 1), "invalid")
    with pytest.raises(IncompatibleIntervalError):
        i.partition(IntervalSet(), 1)
    with pytest.raises(InvalidOffsetError):
        i.shift_interval(interval(0, 1), timedelta(days=1))
    with pytest.raises(InvalidDurationError):
        i.shift_interval(interval(0, 1, "time"), 1)
    with pytest.raises(InvalidIntervalError):
        i.contract_interval(
            interval(0, 1, "time"), timedelta(days=1), empty_if_inverted=False
        )
    with pytest.raises(InvalidIntervalError):
        i.align_intervals(interval(0, 1), "day", direction="invalid")
    with pytest.raises(InvalidDateRangeError):
        i.align_intervals(interval(0, 1), timedelta(days=1))
    with pytest.raises(InvalidDateRangeError):
        i.align_intervals(interval(0, 1), "invalid")
    with pytest.raises(InvalidDateRangeError):
        i._step_date_grid(D, "invalid")
    with pytest.raises(InvalidDateRangeError):
        i.resample_intervals(interval(0, 1), timedelta(days=1))
    with pytest.raises(InvalidDurationError):
        i.align_intervals(interval(0, 1, "time"), "invalid")
    with pytest.raises(InvalidDurationError):
        i.resample_intervals(interval(0, 1, "time"), "invalid")
    with pytest.raises(IncompatibleIntervalError):
        i.align_intervals(object(), "day")


def test_alignment_inside_a_single_month_and_on_existing_clock_boundaries():
    tiny = DateRange(date(2026, 1, 10), date(2026, 1, 15))
    assert i.align_intervals(tiny, "month", direction="interior").is_empty()
    aligned = TimeInterval(T, T + timedelta(hours=2))
    assert i.align_intervals(aligned, "hour", direction="interior") == aligned
    gas_window = TimeInterval(T + timedelta(hours=7), T + timedelta(hours=8))
    assert i.align_intervals(
        gas_window, "local_day", day_start=time(6)
    ) == TimeInterval(T + timedelta(hours=6), T + timedelta(days=1, hours=6))
    skipped_boundary = TimeInterval(
        localise(datetime(2011, 12, 31, 3), "Pacific/Apia"),
        localise(datetime(2011, 12, 31, 4), "Pacific/Apia"),
    )
    aligned_skip = i.align_intervals(
        skipped_boundary, "local_day", tz="Pacific/Apia", day_start=time(6)
    )
    assert aligned_skip.start == localise(datetime(2011, 12, 29, 6), "Pacific/Apia")
    assert aligned_skip.end == localise(datetime(2011, 12, 31, 6), "Pacific/Apia")
    assert i.resample_intervals(
        aligned_skip,
        "local_day",
        tz="Pacific/Apia",
        day_start=time(6),
        mode="contained",
    ) == (aligned_skip,)
    assert i.resample_intervals(
        IntervalSet([interval(1, 3, "time"), interval(12, 14, "time")]),
        timedelta(minutes=5),
        mode="cover",
    ) == (interval(0, 5, "time"), interval(10, 15, "time"))
