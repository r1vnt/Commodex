"""Composite voting, ordinary arithmetic and information-availability pins."""

from dataclasses import replace
from datetime import date, timedelta
from itertools import product

import pytest

from commodex.core.calendar import business_days as b
from commodex.core.calendar import composite_calendars as c
from commodex.core.calendar.exceptions import InvalidCalendarError, NoBusinessDayError
from commodex.core.calendar.types import UTCTimestamp

D = date(2027, 1, 4)
BASIS = c.CalendarDateBasis("UTC")
OLD = UTCTimestamp.from_iso("2026-01-01T00:00:00Z")
NEW = UTCTimestamp.from_iso("2026-06-01T00:00:00Z")
LATER = UTCTimestamp.from_iso("2026-07-01T00:00:00Z")


def joint(flags, operation="intersection", **options):
    components = tuple(
        c.CalendarComponent(
            f"BUSINESS.{position}",
            f"v{position}",
            b.BusinessDayCalendar(weekmask="1111111" if flag else "0000000"),
            published_at=OLD,
        )
        for position, flag in enumerate(flags)
    )
    return c.CompositeCalendar(
        "COMPOSITE.TEST", components, BASIS, operation=operation, **options
    )


@pytest.mark.parametrize("flags", tuple(product((False, True), repeat=4)))
def test_exclusive_is_exactly_one_not_odd_parity_and_majority_rejects_ties(flags):
    exclusive, majority = joint(flags, "exclusive"), joint(flags, "majority")
    assert exclusive.is_business_day(D) == (sum(flags) == 1)
    assert majority.is_business_day(D) == (sum(flags) > 2)
    for k in range(1, 5):
        assert joint(flags, "k_of_n", k=k).is_business_day(D) == (sum(flags) >= k)


@pytest.mark.parametrize("flags", tuple(product((False, True), repeat=2)))
def test_binary_set_algebra(flags):
    assert joint(flags, "intersection").is_business_day(D) == all(flags)
    assert joint(flags, "union").is_business_day(D) == any(flags)
    assert joint(flags, "difference").is_business_day(D) == (flags[0] and not flags[1])
    assert joint(flags, "symmetric_difference").is_business_day(D) == (
        flags[0] != flags[1]
    )


def arithmetic_calendar():
    a = c.CalendarComponent(
        "BUSINESS.A",
        "2026.1",
        b.BusinessDayCalendar(holidays=frozenset({D + timedelta(days=1)})),
        published_at=OLD,
    )
    z = c.CalendarComponent(
        "BUSINESS.Z",
        "2026.2",
        b.BusinessDayCalendar(holidays=frozenset({D + timedelta(days=2)})),
        published_at=OLD,
        recorded_at=NEW,
    )
    return c.CompositeCalendar("COMPOSITE.A_Z", (a, z), BASIS)


def test_standard_business_arithmetic_accepts_composites_without_an_adapter():
    calendar = arithmetic_calendar()
    assert b.is_business_day(D, calendar)
    assert b.add_business_days(D, 1, calendar) == D + timedelta(days=3)
    assert b.business_day_distance(D, D + timedelta(days=7), calendar) == 3
    assert b.adjust_business_day(
        D + timedelta(days=1), "following", calendar
    ) == D + timedelta(days=3)
    assert b.business_date_range(D, D + timedelta(days=7), calendar) == (
        D,
        D + timedelta(days=3),
        D + timedelta(days=4),
    )
    assert calendar.add_business_days(D, 1) == b.add_business_days(D, 1, calendar)
    assert calendar.business_day_distance(
        D, D + timedelta(days=7)
    ) == b.business_day_distance(D, D + timedelta(days=7), calendar)
    assert calendar.adjust_business_day(D + timedelta(days=1)) == D + timedelta(days=3)
    assert calendar.business_date_range(
        D, D + timedelta(days=7)
    ) == b.business_date_range(D, D + timedelta(days=7), calendar)
    with pytest.raises(NoBusinessDayError):
        joint((False, False), "union").add_business_days(D, 1, max_search_days=3)


def test_component_versions_publications_and_recorded_times_survive_arithmetic():
    calendar = arithmetic_calendar()
    before = c.calendar_fingerprint(calendar)
    with pytest.raises(InvalidCalendarError, match="available"):
        calendar.add_business_days(D, 1, as_of=OLD)
    assert calendar.add_business_days(D, 1, as_of=NEW) == D + timedelta(days=3)
    result = c.evaluate_date(calendar, D, as_of=NEW)
    assert [(part.calendar_id, part.version) for part in result.components] == [
        ("BUSINESS.A", "2026.1"),
        ("BUSINESS.Z", "2026.2"),
    ]
    assert result.components[0].published_at == OLD
    assert (
        result.components[1].published_at == OLD
        and result.components[1].recorded_at == NEW
    )
    assert result.components[1].available_at == NEW and result.as_of == NEW
    assert c.calendar_fingerprint(calendar) == before
    pinned = calendar._at(NEW)
    assert b.add_business_days(D, 1, pinned) == D + timedelta(days=3)
    with pytest.raises(InvalidCalendarError, match="cutoff"):
        pinned.is_business_day(D, as_of=LATER)


def test_eager_union_does_not_hide_an_unavailable_component():
    calendar = joint((True, True), "union")
    later = replace(calendar.components[1], published_at=NEW)
    calendar = replace(calendar, components=(calendar.components[0], later))
    with pytest.raises(InvalidCalendarError, match="available"):
        calendar.is_business_day(D, as_of=OLD)


def test_nested_snapshots_preserve_cutoffs_and_wrapper_information_dates():
    inner = joint((True, False), "union")._at(NEW)
    wrapper = c.CalendarComponent(
        inner.calendar_id, inner.version, inner, published_at=NEW, recorded_at=LATER
    )
    root = c.CompositeCalendar("COMPOSITE.ROOT", (wrapper,), BASIS)
    # An unpinned parent inherits the nested pin, rather than reverting to current data.
    with pytest.raises(InvalidCalendarError, match="available"):
        root.is_business_day(D)
    root = replace(root, components=(replace(wrapper, recorded_at=NEW),))
    result = c.evaluate_date(root, D)
    assert result.as_of == NEW and result.components[0].recorded_at == NEW
    assert result.components[0].components[0].published_at == OLD
    with pytest.raises(InvalidCalendarError, match="cutoff"):
        root._at(LATER)


def test_registered_custom_predicates_are_explicit_pinned_and_isolated():
    registry = c.CompositePredicateRegistry()
    registry.register(
        "one_or_three",
        lambda flags: sum(flags) in (1, 3),
        version="1",
        published_at=OLD,
    )
    base = joint((True, True, True))
    calendar = c.combine_calendars(
        "COMPOSITE.CUSTOM",
        base.components,
        date_basis=BASIS,
        operation="custom",
        predicate_registry=registry,
        predicate_id="one_or_three",
        predicate_version="1",
    )
    assert calendar.is_business_day(D, as_of=OLD)
    registry.register(
        "one_or_three", lambda flags: False, version="2", published_at=NEW
    )
    assert calendar.is_business_day(D, as_of=NEW)
    with pytest.raises(InvalidCalendarError):
        registry.register("one_or_three", lambda flags: True, version="1")
    with pytest.raises(InvalidCalendarError):
        c.CompositePredicateRegistry().resolve("one_or_three", "1")
    with pytest.raises(InvalidCalendarError):
        registry.resolve("one_or_three", "missing")
    with pytest.raises(InvalidCalendarError):
        replace(calendar, predicate_version="2")
    with pytest.raises(InvalidCalendarError):
        calendar.is_business_day(D, as_of=UTCTimestamp.from_iso("2025-01-01T00:00:00Z"))


def test_composites_and_availability_traces_round_trip_through_safe_codec():
    from commodex.core.calendar.serialisation import ExtensionBinding, dumps, loads

    calendar = arithmetic_calendar()._at(NEW)
    restored = loads(dumps(calendar))
    assert restored == calendar
    assert restored.add_business_days(D, 1) == calendar.add_business_days(D, 1)
    result = c.evaluate_date(calendar, D)
    assert loads(dumps(result)) == result
    registry = c.CompositePredicateRegistry()
    callback = lambda flags: any(flags)
    registration = registry.register("any", callback, version="1")
    custom = replace(
        calendar,
        operation="custom",
        predicate=registration,
        predicate_id="any",
        predicate_version="1",
    )
    binding = ExtensionBinding("composite.any", "1", callback)
    assert loads(
        dumps(custom, bindings=(binding,)), bindings=(binding,)
    ).is_business_day(D)


def test_indexing_composite_calendar_retains_component_definitions():
    from commodex.core.calendar.date_index import (
        build_business_day_index,
        verify_date_index,
    )

    calendar = arithmetic_calendar()._at(NEW)
    index = build_business_day_index(D, D + timedelta(days=7), calendar)
    assert index.eligible_dates == calendar.business_date_range(
        D, D + timedelta(days=7)
    )
    assert verify_date_index(index, calendar=calendar)
    changed = replace(
        calendar,
        components=(
            replace(calendar.components[0], version="new"),
            calendar.components[1],
        ),
    )
    with pytest.raises(ValueError):
        verify_date_index(index, calendar=changed)
