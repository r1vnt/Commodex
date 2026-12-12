"""All 128 recurring masks, publication-time isolation and dated precedence."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta, timezone
from itertools import repeat

import pytest

from commodex.core.calendar import weekmasks as w
from commodex.core.calendar.business_days import (
    add_business_days,
    is_business_day,
    next_business_day,
)
from commodex.core.calendar.exceptions import (
    ConflictingOverrideError,
    DateOutOfRangeError,
    HistoricalDataUnavailableError,
    NoBusinessDayError,
)
from commodex.core.calendar.types import CalendarOverride, WeekMask

D = date(2027, 1, 4)
PUB = datetime(2026, 1, 1, tzinfo=UTC)


def version(label="1", mask=WeekMask.MON_FRI, **changes):
    values = dict(
        weekmask_id="WEEK.TEST",
        **dict(zip(w.WEEKDAYS, mask.days)),
        effective_from=date(2020, 1, 1),
        effective_to=None,
        published_at=PUB,
        version=label,
    )
    values.update(changes)
    return w.WeekMaskVersion(**values)


def bits(mask):
    return sum(int(flag) << index for index, flag in enumerate(mask.days))


def test_all_128_configurations_and_set_algebra_exhaustively():
    masks = [
        w.create_weekmask(*(bool(value & (1 << day)) for day in range(7)))
        for value in range(128)
    ]
    assert len(set(masks)) == 128
    for value, mask in enumerate(masks):
        assert bits(w.parse_weekmask(mask.to_bitstring())) == value
        assert w.validate_weekmask(mask) == mask
        assert bits(w.invert_weekmask(mask)) == 127 ^ value
        assert w.count_working_weekdays(mask) == value.bit_count()
        for day in range(7):
            assert w.is_working_weekday(day, mask) == bool(value & (1 << day))
            assert w.is_non_working_weekday(day, mask) != w.is_working_weekday(
                day, mask
            )
        for other, second in enumerate(masks):
            assert bits(w.combine_weekmasks(mask, second)) == value | other
            assert bits(w.intersect_weekmasks(mask, second)) == value & other


def test_creation_parsing_named_weeks_and_explicit_all_closed_default():
    assert w.create_weekmask() == w.PRESETS["ALL_CLOSED"]
    assert w.create_weekmask(monday=True, saturday=True).to_bitstring() == "1000010"
    assert w.parse_weekmask("Sun Thu Mon Tue Wed") == WeekMask.SUN_THU
    assert w.parse_weekmask("mon-fri") == WeekMask.MON_FRI
    assert w.parse_weekmask("MON_SAT") == WeekMask.MON_SAT
    assert w.parse_weekmask("weekend only").to_bitstring() == "0000011"
    assert w.parse_weekmask("all days") == WeekMask.ALL_DAYS
    flags = dict(zip(w.WEEKDAYS, WeekMask.MON_FRI.days))
    assert w.parse_weekmask(flags) == WeekMask.MON_FRI
    assert w.parse_weekmask(iter((1, 1, 1, 1, 1, 0, 0))) == WeekMask.MON_FRI
    assert (
        w.combine_weekmasks([WeekMask.MON_FRI, w.PRESETS["WEEKEND_ONLY"]])
        == WeekMask.ALL_DAYS
    )
    assert (
        w.intersect_weekmasks([WeekMask.MON_FRI, w.PRESETS["WEEKEND_ONLY"]])
        == w.create_weekmask()
    )
    assert w.combine_weekmasks([1, 1, 1, 1, 1, 0, 0]) == WeekMask.MON_FRI
    assert w.is_working_weekday("Monday", WeekMask.MON_FRI)
    assert not w.is_working_weekday(D + timedelta(days=5), WeekMask.MON_FRI)


def test_efficient_date_counts_match_independent_day_enumeration():
    start, end = date(2023, 12, 15), date(2025, 3, 2)
    for mask in w.PRESETS.values():
        expected = sum(
            mask.days[(start + timedelta(days=offset)).weekday()]
            for offset in range((end - start).days)
        )
        assert w.count_working_weekdays(mask, start, end) == expected
        assert w.count_working_weekdays(mask, start, start) == 0
    with pytest.raises(ValueError):
        w.count_working_weekdays(WeekMask.MON_FRI, end, start)


def test_history_distinguishes_effective_and_publication_dates():
    original = version()
    changed = version(
        "2",
        WeekMask.SUN_THU,
        effective_from=date(2027, 1, 1),
        published_at=PUB + timedelta(days=10),
    )
    history = w.WeekMaskHistory((original, changed))
    assert w.get_weekmask(history, D) == WeekMask.SUN_THU
    assert w.get_weekmask_as_of(history, D, PUB + timedelta(days=5)) == WeekMask.MON_FRI
    assert (
        w.get_weekmask_as_of(history, D, PUB + timedelta(days=10), return_version=True)
        == changed
    )
    assert (
        w.get_weekmask_as_of(history, date(2026, 12, 31), PUB + timedelta(days=20))
        == WeekMask.MON_FRI
    )
    assert w.get_weekmask(history, D, version="1") == WeekMask.MON_FRI
    assert w.get_weekmask(original, D, return_version=True) == original
    assert w.parse_weekmask(changed) == WeekMask.SUN_THU


def test_unpublished_and_naive_timestamps_do_not_bypass_historical_lookup():
    unknown = version(published_at=None)
    with pytest.raises(HistoricalDataUnavailableError):
        w.get_weekmask_as_of(unknown, D, PUB)
    assert (
        w.get_weekmask_as_of(
            unknown, D, PUB, include_unpublished=True, return_version=True
        ).published_at
        is None
    )
    with pytest.raises(ValueError):
        w.get_weekmask_as_of(unknown, D, None)
    with pytest.raises(ValueError):
        w.get_weekmask_as_of(unknown, D, datetime(2026, 1, 1))


def test_version_conflicts_duplicate_protection_and_registry_isolation():
    first, second = version(), version("second", WeekMask.SUN_THU)
    history = w.WeekMaskHistory((first, second))
    with pytest.raises(ConflictingOverrideError):
        w.get_weekmask(history, D)
    assert w.get_weekmask(history, D, version="second") == WeekMask.SUN_THU
    registry, other = w.WeekMaskRegistry(), w.WeekMaskRegistry()
    registry.register(first)
    snapshot = registry.snapshot()
    with pytest.raises(ValueError):
        registry.register(first)
    assert registry.snapshot() == snapshot and not other.snapshot().records
    registry.register(
        version("2", WeekMask.ALL_DAYS, published_at=PUB + timedelta(days=1))
    )
    assert w.get_weekmask(snapshot, D) == WeekMask.MON_FRI
    assert w.get_weekmask(registry, D) == WeekMask.ALL_DAYS
    multiple = w.WeekMaskHistory((first, version(weekmask_id="WEEK.OTHER")))
    with pytest.raises(ValueError):
        w.get_weekmask(multiple, D)
    assert w.get_weekmask(multiple, D, weekmask_id="WEEK.OTHER") == WeekMask.MON_FRI


def test_half_open_coverage_and_utc_normalisation():
    closed = version(effective_to=D)
    with pytest.raises(HistoricalDataUnavailableError):
        w.get_weekmask(closed, D)
    with pytest.raises(DateOutOfRangeError):
        w.is_working_weekday(D, closed)
    assert w.count_working_weekdays(closed, date(2027, 1, 1), D) == 1
    with pytest.raises(DateOutOfRangeError):
        w.count_working_weekdays(closed, date(2027, 1, 1), D + timedelta(days=1))
    local = PUB.astimezone(timezone(timedelta(hours=5)))
    assert version(published_at=local).published_at == PUB
    with pytest.raises(FrozenInstanceError):
        closed.version = "overwrite"


def test_requested_wednesday_closure_and_saturday_reopening_are_dated_only():
    wed, sat = D + timedelta(days=2), D + timedelta(days=5)
    overrides = (
        w.WorkingDayOverride(wed, False, "wed.close", PUB),
        w.WorkingDayOverride(sat, True, "sat.open", PUB),
    )
    mask = WeekMask.MON_FRI
    assert not w.apply_weekmask_override(mask, wed, overrides)
    assert w.apply_weekmask_override(mask, sat, overrides)
    assert w.apply_weekmask_override(mask, sat + timedelta(days=7), overrides) is False
    assert mask.to_bitstring() == "1111100"
    decision = w.apply_weekmask_override(mask, sat, overrides, return_details=True)
    assert (
        decision.eligible
        and not decision.recurring_eligible
        and decision.applied_overrides == ("sat.open",)
    )
    assert decision.weekmask == mask
    with pytest.raises(TypeError, match="other calendar layers"):
        w.apply_weekmask_override(
            mask, wed, (CalendarOverride(wed, "not a working-week record"),)
        )


def test_override_conflicts_require_explicit_precedence_and_reject_ties():
    opening = w.WorkingDayOverride(D, True, "open", PUB, priority=2)
    closure = w.WorkingDayOverride(
        D, False, "close", PUB + timedelta(days=1), priority=1
    )
    for precedence in ("override", "recurring"):
        with pytest.raises(ConflictingOverrideError):
            w.apply_weekmask_override(
                WeekMask.MON_FRI,
                D,
                (opening, closure),
                policy=w.WeekMaskOverridePolicy(precedence),
            )
    priority = w.WeekMaskOverridePolicy(conflicts="priority")
    assert w.apply_weekmask_override(
        WeekMask.MON_FRI, D, (opening, closure), policy=priority
    )
    latest = w.WeekMaskOverridePolicy(conflicts="latest_publication")
    assert not w.apply_weekmask_override(
        WeekMask.MON_FRI, D, (opening, closure), policy=latest
    )
    with pytest.raises(ConflictingOverrideError):
        w.apply_weekmask_override(
            WeekMask.MON_FRI,
            D,
            (opening, replace(closure, priority=2)),
            policy=priority,
        )
    with pytest.raises(ConflictingOverrideError):
        w.apply_weekmask_override(
            WeekMask.MON_FRI,
            D,
            (opening, replace(closure, published_at=None)),
            policy=latest,
        )
    recurring = w.apply_weekmask_override(
        WeekMask.MON_FRI,
        D,
        closure,
        policy=w.WeekMaskOverridePolicy("recurring"),
        return_details=True,
    )
    assert recurring.eligible and recurring.rejected_overrides == ("close",)
    with pytest.raises(ConflictingOverrideError):
        w.apply_weekmask_override(
            WeekMask.MON_FRI,
            D,
            closure,
            policy=w.WeekMaskOverridePolicy("reject_conflict"),
        )


def test_unannounced_overrides_are_not_used_in_backtests():
    future = w.WorkingDayOverride(D, False, "later", PUB + timedelta(days=2))
    assert w.apply_weekmask_override(version(), D, future, as_of=PUB)
    assert not w.apply_weekmask_override(
        version(), D, future, as_of=PUB + timedelta(days=2)
    )
    with pytest.raises(HistoricalDataUnavailableError):
        w.apply_weekmask_override(version(published_at=None), D, as_of=PUB)


def test_calendar_adapter_integrates_history_exceptions_and_bounded_search():
    original = version()
    changed = version(
        "2", WeekMask.ALL_DAYS, effective_from=D, published_at=PUB + timedelta(days=1)
    )
    closure = w.WorkingDayOverride(D, False, "close", PUB)
    cal = w.WeekMaskCalendar(
        "BUSINESS.TEST",
        w.WeekMaskHistory((original, changed)),
        "WEEK.TEST",
        (closure,),
        as_of=PUB,
    )
    assert not is_business_day(D, cal)
    assert next_business_day(D, cal) == D + timedelta(days=1)
    assert add_business_days(D, 5, cal) == D + timedelta(days=7)
    assert not cal.is_holiday(D)  # Working-week exceptions remain a distinct layer.
    assert cal.weekmask_for_date(D) == WeekMask.MON_FRI
    assert cal.explain(D).weekmask_version == "1"
    closed = w.WeekMaskCalendar(
        "BUSINESS.CLOSED",
        w.WeekMaskHistory((version(mask=w.create_weekmask()),)),
        "WEEK.TEST",
    )
    with pytest.raises(NoBusinessDayError):
        next_business_day(D, closed, max_search_days=3)
    reopened = replace(
        closed,
        overrides=(w.WorkingDayOverride(D + timedelta(days=1), True, "exception"),),
    )
    assert next_business_day(D, reopened, max_search_days=3) == D + timedelta(days=1)


def test_version_comparison_and_safe_serialisation():
    before, after = (
        version(),
        version(
            "2",
            WeekMask.SUN_THU,
            effective_from=D,
            published_at=PUB + timedelta(days=1),
        ),
    )
    comparison = w.compare_weekmask_versions(before, after)
    assert comparison.opened_weekdays == (6,) and comparison.closed_weekdays == (4,)
    assert comparison.effective_window_changed and comparison.publication_changed
    from commodex.core.calendar.serialisation import dumps, loads

    assert loads(dumps((before, w.WeekMaskHistory((before, after)), comparison))) == (
        before,
        w.WeekMaskHistory((before, after)),
        comparison,
    )


@pytest.mark.parametrize(
    "calculate",
    [
        lambda: w.parse_weekmask("not weekdays"),
        lambda: w.parse_weekmask([True] * 6),
        lambda: w.parse_weekmask([True] * 6 + [1.0]),
        lambda: w.parse_weekmask(repeat(True)),
        lambda: w.create_weekmask(True, monday=True),
        lambda: w.create_weekmask(monday=1),
        lambda: w.parse_weekmask({"monday": True}),
        lambda: w.create_weekmask(funday=True),
        lambda: w.is_working_weekday(True, WeekMask.MON_FRI),
        lambda: w.is_working_weekday(7, WeekMask.MON_FRI),
        lambda: w.combine_weekmasks([]),
        lambda: version(monday=1),
        lambda: version(effective_to=date(2020, 1, 1)),
        lambda: w.WorkingDayOverride(D, True, "x", priority=True),
        lambda: w.WeekMaskOverridePolicy("guess"),
        lambda: w.apply_weekmask_override(
            WeekMask.MON_FRI,
            D,
            (w.WorkingDayOverride(D, True, "x"), w.WorkingDayOverride(D, False, "x")),
        ),
    ],
)
def test_invalid_inputs_are_rejected_without_unbounded_iteration(calculate):
    with pytest.raises((TypeError, ValueError)):
        calculate()
