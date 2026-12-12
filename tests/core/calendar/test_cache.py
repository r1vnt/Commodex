"""Cache correctness: isolation, immutable ownership, boundedness and concurrency."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, time, timedelta
from threading import Event

import pytest

from commodex.core.calendar import cache as c
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.date_rules import CalendarDayOffsetRule, RuleContext
from commodex.core.calendar.enums import CalendarStatus, CalendarType
from commodex.core.calendar.exceptions import ReferenceDataIntegrityError
from commodex.core.calendar.registry import CalendarRegistry
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarOverride,
    CalendarProvenance,
    DateRange,
    UTCTimestamp,
    WeekMask,
)
from commodex.core.calendar.versioning import CalendarVersionHistory

D = date(2027, 1, 4)
PUB = datetime(2026, 1, 1, tzinfo=UTC)


def key(**changes):
    values = {
        "calendar_id": "BUSINESS.TEST",
        "calendar_version": "1",
        "timezone_version": "test-tz-1",
        "date_range": DateRange(D, D + timedelta(days=7)),
        "calculation_policy": "strict",
        "as_of": PUB,
        "registry_hash": "a" * 64,
    }
    values.update(changes)
    return c.CacheKey(**values)


def registry():
    result = CalendarRegistry()
    result.register_calendar(
        BusinessDayCalendar(),
        calendar_id="BUSINESS.TEST",
        version="1",
        published_at=PUB,
    )
    return result


def definition(version="1", **changes):
    values = {
        "calendar_id": "BUSINESS.TEST",
        "name": "Synthetic calendar",
        "calendar_type": CalendarType.BUSINESS,
        "timezone": "UTC",
        "weekmask": WeekMask.MON_FRI,
        "holiday_rules": (),
        "session_templates": (),
        "overrides": (),
        "valid_from": date(2020, 1, 1),
        "valid_to": None,
        "version": version,
        "provenance": CalendarProvenance(
            "Synthetic", published_at=UTCTimestamp(PUB), status=CalendarStatus.CONFIRMED
        ),
    }
    values.update(changes)
    return CalendarDefinition(**values)


def test_lru_ownership_and_statistics():
    with c.ScheduleCache(max_entries=2) as cache:
        source = {"dates": [D]}
        first = cache.get_or_compute(key(), lambda: source)
        source["dates"].append(D + timedelta(days=1))
        assert first["dates"] == (D,)
        with pytest.raises(TypeError):
            first["x"] = 1
        cache.get_or_compute(key(calendar_version="2"), lambda: 2)
        assert (
            cache.get_or_compute(key(), lambda: pytest.fail("unexpected reload"))
            is first
        )
        cache.get_or_compute(key(calendar_version="3"), lambda: 3)
        stats = c.cache_statistics(cache=cache)
        assert (stats.entries, stats.hits, stats.loads, stats.evictions) == (2, 1, 3, 1)
        assert cache.get_or_compute(key(calendar_version="2"), lambda: 20) == 20
        with pytest.raises(FrozenInstanceError):
            stats.hits = 99
    with pytest.raises(RuntimeError):
        cache.cache_statistics()


@pytest.mark.parametrize(
    "field,value",
    [
        ("calendar_version", "2"),
        ("timezone_version", "test-tz-2"),
        ("registry_hash", "b" * 64),
        ("as_of", PUB + timedelta(days=1)),
        ("recorded_as_of", PUB + timedelta(days=2)),
        ("history_hash", "c" * 64),
        ("calculation_policy", "research"),
        ("desk", "DESK_A"),
        ("provider_versions", (("official", "2"),)),
        ("parameters", {"permission": "entry"}),
        ("date_range", DateRange(D, D + timedelta(days=2))),
        ("kind", "holidays"),
    ],
)
def test_context_dimensions_do_not_collide(field, value):
    assert key().fingerprint() != key(**{field: value}).fingerprint()
    with c.ScheduleCache() as cache:
        assert cache.get_or_compute(key(), lambda: 1) == 1
        assert cache.get_or_compute(key(**{field: value}), lambda: 2) == 2


def test_batch_and_selective_invalidation():
    cache = c.ScheduleCache()
    first = key(provider_versions=(("provider:official", "1"),))
    second = key(calendar_version="2", provider_versions=(("adapter:other", "2"),))
    assert cache.get_many(
        (
            (first, lambda: 1),
            (first, lambda: pytest.fail("duplicate")),
            (second, lambda: 2),
        )
    ) == (1, 1, 2)
    assert c.invalidate_provider("official", cache=cache, version="2") == 0
    assert c.invalidate_provider("official", cache=cache) == 1
    assert c.invalidate_version("BUSINESS.TEST", "2", cache=cache) == 1
    cache.get_or_compute(key(), lambda: 1)
    assert c.invalidate_calendar("business.test", cache=cache) == 1
    assert c.clear_cache(cache=cache) == 0
    cache.close()


def test_single_flight_and_invalidation_during_load():
    cache = c.ScheduleCache()
    entered, release = Event(), Event()

    def loader():
        entered.set()
        assert release.wait(5)
        return "old"

    with ThreadPoolExecutor(max_workers=2) as pool:
        old = pool.submit(cache.get_or_compute, key(), loader)
        assert entered.wait(5)
        cache.invalidate_calendar("BUSINESS.TEST")
        assert cache.get_or_compute(key(), lambda: "new") == "new"
        release.set()
        assert old.result(timeout=5) == "old"
    assert (
        cache.get_or_compute(key(), lambda: pytest.fail("stale replacement")) == "new"
    )
    assert cache.cache_statistics().loads == 2


def test_shared_flight_wait_and_error():
    cache = c.ScheduleCache()
    entered, release, requested = Event(), Event(), Event()

    def loader():
        entered.set()
        assert release.wait(5)
        return 7

    def follower():
        requested.set()
        return cache.get_or_compute(key(), lambda: 99)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(cache.get_or_compute, key(), loader)
        assert entered.wait(5)
        second = pool.submit(follower)
        assert requested.wait(5)
        release.set()
        assert first.result(timeout=5) == second.result(timeout=5) == 7
    # Scheduling may make the second request a hit rather than a waiter.
    stats = cache.cache_statistics()
    assert stats.loads == 1 and stats.hits + stats.waits == 1
    with pytest.raises(RuntimeError, match="Recursive"):
        cache.get_or_compute(
            key(calendar_version="recursive"),
            lambda: cache.get_or_compute(key(calendar_version="recursive"), lambda: 0),
        )
    assert cache.cache_statistics().load_errors == 1
    assert cache.get_or_compute(key(calendar_version="recursive"), lambda: 9) == 9


def test_persistent_reopen_invalidate_and_corruption(tmp_path):
    path = tmp_path / "cache.sqlite"
    with c.ScheduleCache(persistent_path=path) as cache:
        cache.get_or_compute(key(), lambda: {"date": D})
    with c.ScheduleCache(persistent_path=path) as cache:
        assert (
            cache.get_or_compute(key(), lambda: pytest.fail("disk miss"))["date"] == D
        )
        assert cache.cache_statistics().persistent_entries == 1
        assert cache.invalidate_version("BUSINESS.TEST", "1") == 1
        cache.get_or_compute(key(), lambda: "valid")
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE calendar_cache SET value_json='corrupt'")
    with c.ScheduleCache(persistent_path=path) as cache:
        with pytest.raises(ReferenceDataIntegrityError):
            cache.get_or_compute(key(), lambda: "silently replace")
        assert cache.cache_statistics().corruptions == 1
        assert cache.get_or_compute(key(), lambda: "recovered") == "recovered"


@pytest.mark.parametrize(
    "options", [{"max_entries": 0}, {"max_bytes": 0}, {"max_bytes": 1}]
)
def test_disabled_or_oversized_values_are_not_retained(options):
    with c.ScheduleCache(**options) as cache:
        assert cache.get_or_compute(key(), lambda: [1]) == (1,)
        assert cache.cache_statistics().entries == 0


def test_unknown_timezone_release_bypasses_intraday_cache():
    with c.ScheduleCache() as cache:
        unpinned = key(kind="session", timezone_version=None)
        assert cache.get_or_compute(unpinned, lambda: 1) == 1
        assert cache.get_or_compute(unpinned, lambda: 2) == 2
        assert cache.cache_statistics().bypasses == 2


def test_wait_timeout_is_bounded_and_owner_can_finish():
    entered, release = Event(), Event()
    cache = c.ScheduleCache(wait_timeout=0.01)

    def loader():
        entered.set()
        assert release.wait(5)
        return 1

    with ThreadPoolExecutor(max_workers=1) as pool:
        owner = pool.submit(cache.get_or_compute, key(), loader)
        assert entered.wait(5)
        try:
            with pytest.raises(TimeoutError):
                cache.get_or_compute(key(), lambda: 99)
        finally:
            release.set()
        assert owner.result(timeout=5) == 1


def test_disabled_cache_still_owns_returned_data():
    with c.ScheduleCache(max_entries=0) as cache:
        data = [1]
        value = cache.get_or_compute(key(), lambda: data)
        data.append(2)
        assert value == (1,)


@pytest.mark.parametrize(
    "changes",
    [
        {"registry_hash": "bad"},
        {"as_of": None, "recorded_as_of": PUB},
        {"parameters": []},
        {"provider_versions": (("provider", ""),)},
        {"calculation_policy": []},
    ],
)
def test_invalid_cache_context(changes):
    with pytest.raises((TypeError, ValueError)):
        key(**changes)


@pytest.mark.parametrize(
    "options",
    [
        {"max_entries": -1},
        {"max_entries": True},
        {"max_bytes": -1},
        {"wait_timeout": 0},
    ],
)
def test_invalid_capacities(options):
    with pytest.raises(ValueError):
        c.ScheduleCache(**options)


def test_high_level_registry_index_calendar_and_rule():
    reg, cache = registry(), c.ScheduleCache()
    options = {"cache": cache, "registry": reg, "timezone_version": "test-tz-1"}
    view = c.get_cached_calendar("BUSINESS.TEST", **options)
    assert view.version == "1" and view.is_business_day(D)
    index = c.get_cached_business_day_index(
        "BUSINESS.TEST", D, D + timedelta(days=7), **options
    )
    assert index.count(D, D + timedelta(days=7)) == 5
    assert index.contains(D) and not index.contains(D + timedelta(days=5))
    with pytest.raises(ValueError):
        index.contains(D - timedelta(days=1))
    with pytest.raises(ValueError):
        index.count(D, D + timedelta(days=8))
    assert (
        c.get_cached_holidays("BUSINESS.TEST", D, D + timedelta(days=7), **options)
        == ()
    )
    assert c.get_cached_date_rule(
        "BUSINESS.TEST", CalendarDayOffsetRule(2), D, **options
    ) == D + timedelta(days=2)
    context = RuleContext(as_of=UTCTimestamp(PUB))
    assert c.get_cached_date_rule(
        "BUSINESS.TEST", CalendarDayOffsetRule(1), D, rule_context=context, **options
    ) == D + timedelta(days=1)
    with pytest.raises(ValueError, match="cutoffs"):
        c.get_cached_date_rule(
            "BUSINESS.TEST",
            CalendarDayOffsetRule(1),
            D,
            rule_context=context,
            as_of=PUB + timedelta(days=1),
            **options,
        )


def test_session_and_schedule_cache():
    source = CalendarProvenance(
        "Synthetic", published_at=UTCTimestamp(PUB), status=CalendarStatus.CONFIRMED
    )
    cal = SessionCalendar(
        "TRADING.TEST",
        "UTC",
        (
            SessionSchedule(
                (SessionTemplate("day", time(9), time(17)),), provenance=source
            ),
        ),
    )
    reg = CalendarRegistry()
    reg.register_calendar(
        cal, calendar_id="TRADING.TEST", version="1", published_at=PUB
    )
    with c.ScheduleCache() as cache:
        options = {"cache": cache, "registry": reg, "timezone_version": "test-tz-1"}
        session = c.get_cached_session("TRADING.TEST", D, **options)
        assert session.trade_date.value == D
        assert (
            len(
                c.get_cached_schedule(
                    "TRADING.TEST", D, D + timedelta(days=7), **options
                )
            )
            == 5
        )
        assert (
            c.get_cached_session("TRADING.TEST", D + timedelta(days=5), **options)
            is None
        )


def test_history_information_and_recorded_cutoffs_are_independent():
    first = definition()
    second = definition(
        "2",
        overrides=(
            CalendarOverride(
                D,
                "Synthetic closure",
                published_at=UTCTimestamp(PUB + timedelta(days=2)),
            ),
        ),
    )
    history = CalendarVersionHistory("BUSINESS.TEST").append_version(
        first, recorded_at=PUB
    )
    history = history.append_version(
        second,
        published_at=PUB + timedelta(days=2),
        recorded_at=PUB + timedelta(days=4),
    )
    with c.ScheduleCache() as cache:
        options = {
            "cache": cache,
            "history": history,
            "on_date": D,
            "timezone_version": "test-tz-1",
        }
        old = c.get_cached_calendar(
            "BUSINESS.TEST", as_of=PUB + timedelta(days=3), **options
        )
        backfilled = c.get_cached_calendar(
            "BUSINESS.TEST",
            as_of=PUB + timedelta(days=3),
            recorded_as_of=PUB + timedelta(days=5),
            **options,
        )
        future_hidden = c.get_cached_calendar(
            "BUSINESS.TEST",
            as_of=PUB + timedelta(days=1),
            recorded_as_of=PUB + timedelta(days=5),
            **options,
        )
        assert old.version == future_hidden.version == "1" and old.is_business_day(D)
        assert backfilled.version == "2" and not backfilled.is_business_day(D)
        assert cache.cache_statistics().entries == 3


def test_range_resolves_effective_versions_per_date():
    reg = CalendarRegistry()
    reg.register_calendar(
        BusinessDayCalendar(),
        calendar_id="BUSINESS.TEST",
        version="1",
        published_at=PUB,
        effective_from=D,
        effective_to=D + timedelta(days=2),
    )
    reg.register_calendar(
        BusinessDayCalendar(weekmask=WeekMask.from_spec("0000000")),
        calendar_id="BUSINESS.TEST",
        version="2",
        published_at=PUB + timedelta(days=1),
        effective_from=D + timedelta(days=2),
    )
    with c.ScheduleCache() as cache:
        index = c.get_cached_business_day_index(
            "BUSINESS.TEST", D, D + timedelta(days=5), cache=cache, registry=reg
        )
        assert index.dates == (D, D + timedelta(days=1))
