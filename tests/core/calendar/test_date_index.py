"""Prefix-sum invariants and equivalence to scalar calendar arithmetic."""

from dataclasses import FrozenInstanceError, replace
from datetime import date, time, timedelta

import pytest

from commodex.core.calendar import date_index as d
from commodex.core.calendar.business_days import (
    BusinessDayCalendar,
    add_business_days,
    business_days_between,
)
from commodex.core.calendar.enums import CalendarStatus
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionOverride,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.trading_days import TradingDayPolicy
from commodex.core.calendar.types import CalendarProvenance, DateRange, UTCTimestamp

START = date(2026, 12, 7)
END = date(2026, 12, 14)
WED = date(2026, 12, 9)
SAT = date(2026, 12, 12)
CAL = BusinessDayCalendar(holidays=frozenset({WED}))


def test_requested_prefix_sums_and_constant_time_ordinal_mapping():
    index = d.build_business_day_index(START, END, CAL)
    assert index.prefix_sums == (0, 1, 2, 2, 3, 4, 4, 4)
    assert index.eligible_dates == (
        START,
        date(2026, 12, 8),
        date(2026, 12, 10),
        date(2026, 12, 11),
    )
    for position, day in enumerate(index.eligible_dates):
        assert d.get_date_ordinal(index, day) == position
        assert d.get_date_from_ordinal(index, position) == day
    assert d.get_date_ordinal(index, WED, eligible=False) == 2
    assert d.get_date_from_ordinal(index, 2, eligible=False) == WED
    assert index.is_business_day(START) and not index.is_business_day(WED)
    assert d.verify_date_index(index, calendar=CAL)


def test_all_interior_counts_match_scalar_and_satisfy_additivity():
    index = d.build_business_day_index(START, END, CAL)
    for left in range(8):
        for right in range(left, 8):
            a, b = START + timedelta(days=left), START + timedelta(days=right)
            assert d.count_indexed_days(index, a, b) == business_days_between(a, b, CAL)
            for middle in range(left, right + 1):
                m = START + timedelta(days=middle)
                assert index.count(a, b) == index.count(a, m) + index.count(m, b)
    assert index.count(END, END, include_start=False) == 0
    assert index.count(START, date(2026, 12, 11), include_end=True) == 4
    assert (
        index.count(START, date(2026, 12, 11), include_start=False, include_end=True)
        == 3
    )


def test_eligible_offsets_are_scalar_equivalents_without_repeated_scans():
    index = d.build_business_day_index(START, END, CAL)
    for position, day in enumerate(index.eligible_dates):
        for target, expected in enumerate(index.eligible_dates):
            offset = target - position
            assert (
                index.offset(day, offset)
                == expected
                == add_business_days(day, offset, CAL)
            )
    assert index.offset(WED, 1) == date(2026, 12, 10)
    assert index.offset(WED, -1) == date(2026, 12, 8)
    assert index.offset(WED, 1, anchor_treatment="adjust") == date(2026, 12, 11)
    assert index.offset(WED, 0) == WED
    assert index.offset(WED, 0, zero_policy="nearest", tie_break="preceding") == date(
        2026, 12, 8
    )
    assert index.offset(WED, 0, zero_policy="nearest") == date(2026, 12, 10)
    with pytest.raises(d.DateIndexError):
        index.offset(WED, 1, anchor_treatment="reject")
    with pytest.raises(d.DateIndexError):
        index.offset(WED, 0, zero_policy="raise")
    with pytest.raises(TypeError):
        index.offset(START, True)


def test_navigation_is_strict_unless_include_start_is_explicit():
    index = d.build_business_day_index(START, END, CAL)
    assert d.find_next_eligible_date(index, START) == date(2026, 12, 8)
    assert d.find_next_eligible_date(index, START, include_start=True) == START
    assert d.find_previous_eligible_date(index, WED) == date(2026, 12, 8)
    assert d.find_previous_eligible_date(
        index, date(2026, 12, 11), include_start=True
    ) == date(2026, 12, 11)
    with pytest.raises(d.DateIndexError):
        d.find_previous_eligible_date(index, START)
    with pytest.raises(d.DateIndexError):
        d.find_next_eligible_date(index, SAT)
    with pytest.raises(d.DateIndexError):
        index.count(START, END, include_end=True)
    with pytest.raises(d.DateIndexError):
        index.offset(START, 10000000)


def test_indexes_are_owned_immutable_and_integrity_checked():
    index = d.build_business_day_index(START, END, CAL)
    with pytest.raises(FrozenInstanceError):
        index.calendar_version = "changed"
    with pytest.raises(TypeError):
        index.ordinal_positions[START] = 2
    with pytest.raises(d.DateIndexError):
        replace(index, content_hash="0" * 64)
    with pytest.raises(d.DateIndexError):
        replace(index, ordinal_positions={START: 1})
    with pytest.raises(d.DateIndexError):
        replace(index, eligible_dates=tuple(reversed(index.eligible_dates)))
    changed = replace(CAL, holidays=frozenset())
    with pytest.raises(d.DateIndexError, match="changed"):
        d.verify_date_index(index, calendar=changed)
    invalid = d.invalidate_date_index(index, reason="New published holiday")
    assert (
        index.is_valid
        and not invalid.is_valid
        and invalid.content_hash != index.content_hash
    )
    with pytest.raises(d.DateIndexError, match="invalidated"):
        invalid.count(START, END)
    with pytest.raises(d.DateIndexError):
        d.verify_date_index(invalid)


def test_slice_merge_and_extend_preserve_pins_and_do_not_invent_gaps():
    index = d.build_business_day_index(START, END, CAL)
    middle = d.slice_date_index(index, date(2026, 12, 8), SAT)
    assert middle.eligible_dates == index.eligible_dates[1:]
    assert middle.source_hash == index.source_hash and middle.as_of == index.as_of
    left, right = (
        d.slice_date_index(index, START, WED),
        d.slice_date_index(index, WED, END),
    )
    assert d.merge_date_indexes((right, left, middle)) == index
    extended = d.extend_date_index(index, date(2026, 12, 1), date(2026, 12, 20), CAL)
    assert d.slice_date_index(extended, START, END) == index
    with pytest.raises(d.DateIndexError):
        d.merge_date_indexes((left, d.slice_date_index(index, SAT, END)))
    with pytest.raises(d.DateIndexError):
        d.merge_date_indexes((index, d.build_business_day_index(START, END)))
    comparison = d.compare_date_indexes(index, d.build_business_day_index(START, END))
    assert comparison["second_only"] == (WED,) and not comparison["same_source"]


def test_calendar_and_all_closed_indexes_handle_empty_coverage():
    index = d.build_calendar_day_index(DateRange(START, END))
    assert index.count(START, END) == 7 and index.offset(START, 6) == END - timedelta(
        days=1
    )
    assert d.slice_date_index(index, END, END).eligible_dates == ()
    assert d.build_calendar_day_index(START, START).prefix_sums == (0,)
    closed = d.build_business_day_index(
        START, END, BusinessDayCalendar(weekmask="0000000")
    )
    assert closed.count(START, END) == 0
    with pytest.raises(d.DateIndexError):
        d.find_next_eligible_date(closed, START)
    terminal = d.build_calendar_day_index(date(9999, 12, 30), date.max)
    assert terminal.eligible_dates == (date(9999, 12, 30),)
    with pytest.raises(d.DateIndexError):
        d.build_calendar_day_index(START, END, max_days=1)


def test_safe_persistence_reconstructs_derived_maps_and_prefixes():
    from commodex.core.calendar.serialisation import dumps, loads

    index = d.build_business_day_index(START, END, CAL)
    restored = loads(dumps(index))
    assert restored == index and restored.prefix_sums == index.prefix_sums
    assert d.verify_date_index(restored, calendar=CAL)


def test_published_queries_and_batch_calls_do_not_revisit_scalar_calendars(monkeypatch):
    index = d.build_business_day_index(START, END, CAL)
    from commodex.core.calendar import batch

    def forbidden(*args, **kwargs):
        raise AssertionError("Scalar calendar was evaluated after index construction")

    monkeypatch.setattr(BusinessDayCalendar, "is_business_day", forbidden)
    assert index.count(START, END) == 4
    assert index.offset(START, 3) == date(2026, 12, 11)
    assert index.date_range(START, END) == index.eligible_dates
    assert batch.is_business_day_batch([START, WED], indexes=index) == [True, False]
    assert batch.business_days_between_batch(START, [WED, END], indexes=index) == [2, 4]


def test_verification_detects_corrupted_derived_prefixes():
    index = d.build_business_day_index(START, END, CAL)
    # Simulate an out-of-band corruptor bypassing the frozen dataclass contract.
    object.__setattr__(index, "_prefix", (0,) * 8)
    with pytest.raises(d.DateIndexError, match="corrupted"):
        d.verify_date_index(index)


def test_trading_indexes_are_session_based_and_preserve_publication_cutoffs():
    old, new = (
        UTCTimestamp.from_iso("2026-01-01T00:00:00Z"),
        UTCTimestamp.from_iso("2026-06-01T00:00:00Z"),
    )
    source = CalendarProvenance(
        "Synthetic schedule", published_at=old, status=CalendarStatus.CONFIRMED
    )
    later = replace(source, published_at=new)
    product = SessionCalendar(
        "TRADING.INDEX",
        "UTC",
        (
            SessionSchedule(
                (SessionTemplate("day", time(9), time(17)),), provenance=source
            ),
        ),
        overrides=(
            SessionOverride("TRADING.INDEX", WED, closed=True, provenance=later),
        ),
    )
    before = d.build_trading_day_index(START, END, product, as_of=old)
    after = d.build_trading_day_index(START, END, product, as_of=new)
    assert before.count(START, END) == 5 and after.count(START, END) == 4
    assert before.content_hash != after.content_hash
    with pytest.raises(d.DateIndexError):
        d.merge_date_indexes((before, after))
    projected = replace(
        product,
        schedules=(
            replace(
                product.schedules[0],
                provenance=replace(source, status=CalendarStatus.PROJECTED),
            ),
        ),
        overrides=(),
    )
    research = d.build_trading_day_index(
        START, END, projected, policy=TradingDayPolicy(allow_projected=True)
    )
    assert research.is_projected and research.policy.allow_projected


def test_registry_changes_require_explicit_revalidation_and_rebuild():
    from commodex.core.calendar.holidays import HolidayCalendar
    from commodex.core.calendar.registry import CalendarRegistry

    registry = CalendarRegistry()
    registry.register_calendar(HolidayCalendar("BUSINESS.INDEX"), version="1")
    index = d.build_business_day_index(
        START, END, registry=registry, calendar_id="BUSINESS.INDEX"
    )
    assert index.calendar_version == "1" and d.verify_date_index(
        index, registry=registry
    )
    registry.register_alias("DESK.INDEX", "BUSINESS.INDEX")
    with pytest.raises(d.DateIndexError):
        d.verify_date_index(index, registry=registry)
    assert (
        index.count(START, END) == 5
    )  # Published historical snapshot remains immutable.
