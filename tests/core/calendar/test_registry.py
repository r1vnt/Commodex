"""Calendar registry isolation, historical snapshots, atomicity and concurrency."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from threading import Event
from types import MappingProxyType
from zoneinfo import ZoneInfo

import pytest

from commodex.core.calendar import registry as r
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.composite_calendars import (
    CalendarComponent,
    CalendarDateBasis,
    CompositeCalendar,
)
from commodex.core.calendar.enums import (
    CalendarStatus,
    CalendarType,
    VerificationStatus,
)
from commodex.core.calendar.exceptions import (
    CalendarFrozenError,
    CalendarVersionMismatchError,
    DuplicateCalendarError,
    HistoricalDataUnavailableError,
    InvalidCalendarError,
    InvalidHolidayRuleError,
    ReferenceDataIntegrityError,
    UnknownCalendarError,
)
from commodex.core.calendar.holidays import HolidayCalendar, HolidayRule
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionOverride,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarOverride,
    CalendarProvenance,
    Holiday,
    UTCTimestamp,
    WeekMask,
)

D = date(2027, 1, 4)
PUB = datetime(2026, 1, 1, tzinfo=UTC)


def source(**options):
    values = {
        "source": "Synthetic calendar",
        "source_version": "1",
        "published_at": UTCTimestamp(PUB),
        "authority": "publisher",
        "status": CalendarStatus.CONFIRMED,
        "verification_status": VerificationStatus.OFFICIAL_REFERENCE_VERIFIED,
    }
    values.update(options)
    return CalendarProvenance(**values)


def definition(identifier="BUSINESS.GB", version="1", **options):
    values = {
        "calendar_id": identifier,
        "name": "British synthetic business calendar",
        "calendar_type": CalendarType.BUSINESS,
        "timezone": "Europe/London",
        "weekmask": WeekMask.MON_FRI,
        "holiday_rules": (),
        "session_templates": (),
        "overrides": (),
        "valid_from": date(2000, 1, 1),
        "valid_to": None,
        "version": version,
        "provenance": source(),
    }
    values.update(options)
    return CalendarDefinition(**values)


def override(day=D, kind="closure", published=PUB):
    return CalendarOverride(
        day,
        "Synthetic exception",
        override_type=kind,
        published_at=None if published is None else UTCTimestamp(published),
    )


def add(registry, identifier="BUSINESS.GB", version="1", **options):
    return registry.register_calendar(
        BusinessDayCalendar(),
        calendar_id=identifier,
        version=version,
        published_at=PUB,
        **options,
    )


def test_all_required_explicit_instance_functions():
    registry = r.CalendarRegistry()
    r.register_calendar(definition(), registry=registry, aliases=["GB"])
    assert r.has_calendar("gb", registry=registry)
    assert r.get_calendar("business.gb", registry=registry).calendar_id == "BUSINESS.GB"
    assert r.resolve_calendar("GB", registry=registry).version == "1"
    assert r.list_calendars(registry=registry) == ("BUSINESS.GB",)
    assert r.search_calendars("British", registry=registry) == ("BUSINESS.GB",)
    r.register_alias("UK", "GB", registry=registry)
    assert r.resolve_alias("uk", registry=registry) == "BUSINESS.GB"
    assert r.list_aliases("GB", registry=registry) == {"GB": "BUSINESS.GB", "UK": "GB"}
    r.register_version(
        "BUSINESS.GB",
        "2",
        definition(
            version="2",
            provenance=source(published_at=UTCTimestamp(PUB + timedelta(days=1))),
        ),
        registry=registry,
    )
    assert r.get_version("GB", "1", registry=registry).version == "1"
    assert r.list_versions("GB", registry=registry) == ("1", "2")
    assert r.get_snapshot("GB", as_of=PUB, registry=registry).version == "1"
    r.register_provider(
        "official", lambda: ["BUSINESS.GB"], version="1", registry=registry
    )
    r.register_adapter("identity", lambda cal: cal, version="1", registry=registry)
    r.register_override("GB", override(), version="2", registry=registry)
    assert not r.get_calendar("GB", registry=registry).is_business_day(D)
    cloned = r.clone(registry=registry)
    frozen = r.snapshot(registry=registry)
    checksum = r.registry_hash(registry=registry)
    assert r.verify_integrity(checksum, registry=registry)
    assert not r.is_frozen(registry=registry) and r.is_frozen(registry=frozen)
    assert r.freeze(registry=registry) is registry
    r.unregister_calendar("GB", version="2", registry=cloned)
    assert cloned.list_versions("GB") == ("1",)
    assert frozen.registry_hash() == checksum == registry.registry_hash()
    with pytest.raises(TypeError):
        r.list_calendars()


def test_independent_registries_snapshots_freezing_and_cache_invalidation():
    first, second = r.CalendarRegistry(), r.CalendarRegistry()
    original = BusinessDayCalendar()
    add(first)
    second.register_calendar(
        replace(original, holidays=frozenset({D})),
        calendar_id="BUSINESS.GB",
        version="1",
    )
    assert first.get_calendar("BUSINESS.GB").is_business_day(D)
    assert not second.get_calendar("BUSINESS.GB").is_business_day(D)
    view = first.get_calendar("BUSINESS.GB")
    assert view is first.get_calendar("BUSINESS.GB")
    snapshot, clone = first.snapshot(), first.clone()
    checksum = snapshot.registry_hash()
    first.register_override("BUSINESS.GB", override())
    assert not first.get_calendar("BUSINESS.GB").is_business_day(D)
    assert view.is_business_day(D) and snapshot.get_calendar(
        "BUSINESS.GB"
    ).is_business_day(D)
    assert clone.registry_hash() == checksum and snapshot.registry_hash() == checksum
    add(clone, "BUSINESS.US")
    assert not first.has_calendar("BUSINESS.US")
    for action in (
        lambda: add(snapshot, "BUSINESS.US"),
        lambda: snapshot.unregister_calendar("BUSINESS.GB"),
        lambda: snapshot.register_alias("GB", "BUSINESS.GB"),
        lambda: snapshot.register_override("BUSINESS.GB", override()),
        lambda: snapshot.register_provider("x", lambda: (), version="1"),
        lambda: snapshot.register_adapter("x", lambda x: x, version="1"),
    ):
        with pytest.raises(CalendarFrozenError):
            action()
    with pytest.raises(CalendarFrozenError), snapshot.transaction():
        pass
    assert snapshot.clone().is_frozen() is False
    with pytest.raises(TypeError):
        snapshot.clone(frozen=1)


def test_alias_atomicity_collision_cycles_and_cleanup():
    registry = r.CalendarRegistry()
    add(registry, aliases=["GB"])
    before = registry.registry_hash()
    with pytest.raises(DuplicateCalendarError):
        add(registry, "BUSINESS.US", aliases=["US", "GB"])
    assert (
        not registry.has_calendar("BUSINESS.US") and registry.registry_hash() == before
    )
    with pytest.raises(UnknownCalendarError):
        registry.register_alias("unknown", "BUSINESS.MISSING")
    registry.register_alias("UK", "GB")
    before = registry.registry_hash()
    with pytest.raises(InvalidCalendarError, match="Circular"):
        registry.register_alias("GB", "UK", replace_existing=True)
    assert registry.registry_hash() == before
    with pytest.raises(DuplicateCalendarError):
        registry.register_alias("BUSINESS.GB", "GB")
    with pytest.raises(DuplicateCalendarError):
        registry.register_alias("UK", "GB")
    with pytest.raises(DuplicateCalendarError):
        add(registry, "BUSINESS.GB")
    registry.register_alias("BUSINESS.RESERVED", "GB")
    with pytest.raises(DuplicateCalendarError):
        add(registry, "BUSINESS.RESERVED")
    add(registry, "BUSINESS.US")
    registry.register_alias("US", "BUSINESS.US")
    assert registry.search_calendars("uk") == ("BUSINESS.GB",)
    assert registry.list_aliases()["GB"] == "BUSINESS.GB"
    registry.unregister_calendar("GB")
    assert registry.list_aliases() == {"US": "BUSINESS.US"}
    assert not registry.has_calendar("GB")
    with pytest.raises(UnknownCalendarError):
        registry.unregister_calendar("US", version="missing")
    with pytest.raises(UnknownCalendarError):
        registry.get_version("US", "missing")


def test_opaque_version_labels_publication_history_and_effective_dates():
    registry = r.CalendarRegistry()
    add(
        registry,
        version="release-10",
        effective_from=D,
        effective_to=D + timedelta(days=10),
    )
    registry.register_version(
        "BUSINESS.GB",
        "release-2",
        BusinessDayCalendar(holidays=frozenset({D})),
        published_at=PUB + timedelta(days=1),
        effective_from=D,
        effective_to=D + timedelta(days=20),
    )
    assert registry.get_calendar("BUSINESS.GB").version == "release-2"
    old = registry.get_snapshot("BUSINESS.GB", as_of=PUB)
    assert old.version == "release-10" and old.as_of == UTCTimestamp(PUB)
    assert (
        registry.get_calendar("BUSINESS.GB", on_date=D + timedelta(days=10)).version
        == "release-2"
    )
    assert not registry.has_calendar("BUSINESS.GB", on_date=D - timedelta(days=1))
    assert not registry.has_calendar("BUSINESS.GB", as_of=PUB - timedelta(days=1))
    with pytest.raises(HistoricalDataUnavailableError):
        registry.get_version(
            "BUSINESS.GB", "release-10", on_date=D + timedelta(days=10)
        )
    registry.register_calendar(
        BusinessDayCalendar(valid_from=D, valid_to=D),
        calendar_id="BUSINESS.ONEDAY",
        version="1",
    )
    assert registry.has_calendar("BUSINESS.ONEDAY", on_date=D)
    assert not registry.has_calendar("BUSINESS.ONEDAY", on_date=D + timedelta(days=1))
    assert not registry.has_calendar("BUSINESS.ONEDAY", as_of=PUB)
    with pytest.raises(InvalidCalendarError, match="predate"):
        registry.register_calendar(definition(), published_at=PUB - timedelta(days=1))


def test_transactions_forward_dependencies_nested_rollback_and_freeze_rollback():
    registry = r.CalendarRegistry()
    with registry.transaction():
        add(registry, "CUSTOM.A", dependencies=[r.CalendarReference("CUSTOM.B", "1")])
        with registry.transaction():
            add(registry, "CUSTOM.B")
    assert registry.verify_integrity()
    before = registry.registry_hash()
    with pytest.raises(RuntimeError), registry.transaction():
        add(registry, "CUSTOM.C")
        registry.freeze()
        raise RuntimeError("abort")
    assert not registry.is_frozen() and registry.registry_hash() == before
    with registry.transaction():
        try:
            with registry.transaction():
                add(registry, "CUSTOM.C")
                raise RuntimeError("inner rollback")
        except RuntimeError:
            pass
        add(registry, "CUSTOM.D")
    assert not registry.has_calendar("CUSTOM.C") and registry.has_calendar("CUSTOM.D")
    before = registry.registry_hash()
    with pytest.raises(InvalidCalendarError, match="Circular"), registry.transaction():
        add(
            registry,
            "CUSTOM.E",
            dependencies=[r.CalendarReference("CUSTOM.F", "1")],
        )
        add(
            registry,
            "CUSTOM.F",
            dependencies=[r.CalendarReference("CUSTOM.E", "1")],
        )
    assert registry.registry_hash() == before
    with pytest.raises(UnknownCalendarError):
        add(
            registry,
            "CUSTOM.UNKNOWN",
            dependencies=[r.CalendarReference("CUSTOM.MISSING", "1")],
        )
    with pytest.raises(UnknownCalendarError):
        registry.unregister_calendar("CUSTOM.B")
    assert registry.has_calendar("CUSTOM.B")


def test_desks_are_isolated_and_point_in_time_overrides_do_not_leak():
    registry = r.CalendarRegistry()
    add(registry)
    registry.register_override("BUSINESS.GB", override(), override_id="global-close")
    registry.register_override(
        "BUSINESS.GB",
        override(kind="reopening", published=PUB + timedelta(days=1)),
        desk="DESK_A",
    )
    assert not registry.get_calendar("BUSINESS.GB").is_business_day(D)
    assert not registry.get_calendar("BUSINESS.GB", desk="DESK_B").is_business_day(D)
    assert registry.get_calendar("BUSINESS.GB", desk="desk_a").is_business_day(D)
    historical = registry.get_snapshot("BUSINESS.GB", desk="DESK_A", as_of=PUB)
    assert not historical.is_business_day(D)
    assert historical.desk == "DESK_A" and historical.is_holiday(D)
    reopening = override(kind="reopening", published=None)
    registry.register_override("BUSINESS.GB", reopening, desk="DESK_B")
    assert registry.get_calendar("BUSINESS.GB", desk="DESK_B").is_business_day(D)
    assert not registry.get_snapshot(
        "BUSINESS.GB", desk="DESK_B", as_of=PUB
    ).is_business_day(D)
    with pytest.raises(DuplicateCalendarError):
        registry.register_override(
            "BUSINESS.GB", override(), override_id="global-close"
        )
    with pytest.raises(InvalidCalendarError):
        registry.register_override("BUSINESS.GB", override(kind="early_close"))
    with pytest.raises(TypeError):
        registry.register_override("BUSINESS.GB", "bad")


def test_calendar_definition_and_session_snapshot_materialisation():
    registry = r.CalendarRegistry()
    base = definition(overrides=[override(published=PUB + timedelta(days=1))])
    registry.register_calendar(base)
    assert not registry.get_calendar("BUSINESS.GB").is_business_day(D)
    assert registry.get_snapshot("BUSINESS.GB", as_of=PUB).is_business_day(D)
    registry.register_override("BUSINESS.GB", override(kind="reopening"), desk="A")
    assert registry.get_calendar("BUSINESS.GB", desk="A").is_business_day(D)
    templates = (SessionTemplate("normal", time(9), time(17)),)
    trading = SessionCalendar(
        "TRADING.CUSTOM", "UTC", [SessionSchedule(templates, provenance=source())]
    )
    registry.register_calendar(trading, version="1", published_at=PUB)
    early = SessionOverride(
        "TRADING.CUSTOM",
        D,
        close_at=datetime.combine(D, time(13), UTC),
        provenance=source(),
    )
    registry.register_override("TRADING.CUSTOM", early)
    assert (
        registry.get_calendar("TRADING.CUSTOM")
        .session_for_date(D)
        .close_time.value.hour
        == 13
    )
    assert registry.get_snapshot("TRADING.CUSTOM", as_of=PUB).is_trading_day(D)
    assert (
        registry.get_calendar("TRADING.CUSTOM")
        .session_intervals(
            datetime.combine(D, time(0), UTC), datetime.combine(D, time(23), UTC)
        )
        .intervals
    )
    with pytest.raises(InvalidCalendarError):
        registry.register_override(
            "TRADING.CUSTOM", replace(early, calendar_id="TRADING.OTHER")
        )
    withdrawn = replace(
        early,
        provenance=source(
            status=CalendarStatus.WITHDRAWN,
            published_at=UTCTimestamp(PUB + timedelta(days=1)),
        ),
    )
    registry.register_override("TRADING.CUSTOM", withdrawn, desk="A")
    assert (
        registry.get_calendar("TRADING.CUSTOM", desk="A")
        .session_for_date(D)
        .close_time.value.hour
        == 13
    )


def test_holiday_registry_scope_and_working_weekends():
    registry = r.CalendarRegistry()
    holiday = HolidayCalendar(
        "BUSINESS.HOLIDAYS",
        rules=[HolidayRule("holiday", "Holiday", month=1, day=4)],
        provenance=source(),
        trusted_authorities=["publisher"],
    )
    registry.register_calendar(holiday, version="1")
    view = registry.get_calendar("BUSINESS.HOLIDAYS")
    assert view.is_holiday(D) and not view.is_business_day(D)
    assert view.is_business_day(D + timedelta(days=1))
    weekend = D + timedelta(days=5)
    opening = Holiday(
        name="Working weekend",
        holiday_id="working",
        observed_date=weekend,
        calendar_id="BUSINESS.HOLIDAYS",
        calendar_type=CalendarType.PUBLIC,
        is_working_day=True,
        provenance=source(),
        published_at=PUB,
        status=CalendarStatus.CONFIRMED,
    )
    registry.register_override("BUSINESS.HOLIDAYS", opening)
    assert registry.get_calendar("BUSINESS.HOLIDAYS").is_business_day(weekend)
    with pytest.raises(InvalidHolidayRuleError):
        registry.register_override(
            "BUSINESS.HOLIDAYS", replace(opening, jurisdiction="WRONG")
        )


def test_pinned_composites_and_shared_dependency_snapshots():
    registry = r.CalendarRegistry()
    a, b = BusinessDayCalendar(), BusinessDayCalendar(holidays=frozenset({D}))
    registry.register_calendar(
        a, calendar_id="BUSINESS.A", version="1", published_at=PUB
    )
    registry.register_calendar(
        b, calendar_id="BUSINESS.B", version="1", published_at=PUB
    )
    shared = CompositeCalendar(
        "COMPOSITE.SHARED",
        [CalendarComponent("BUSINESS.A", "1", a)],
        CalendarDateBasis("UTC"),
    )
    registry.register_calendar(shared, published_at=PUB)
    left = CompositeCalendar(
        "COMPOSITE.LEFT",
        [
            CalendarComponent("COMPOSITE.SHARED", "1", shared),
            CalendarComponent("BUSINESS.B", "1", b),
        ],
        CalendarDateBasis("UTC"),
        operation="union",
    )
    right = replace(left, calendar_id="COMPOSITE.RIGHT")
    registry.register_calendar(left, published_at=PUB)
    registry.register_calendar(right, published_at=PUB)
    root = CompositeCalendar(
        "COMPOSITE.ROOT",
        [
            CalendarComponent("COMPOSITE.LEFT", "1", left),
            CalendarComponent("COMPOSITE.RIGHT", "1", right),
        ],
        CalendarDateBasis("UTC"),
    )
    registry.register_calendar(root, published_at=PUB)
    assert registry.get_calendar("COMPOSITE.ROOT").is_business_day(D)
    assert registry.get_snapshot("COMPOSITE.ROOT", as_of=PUB).is_business_day(D)
    registry.register_override("BUSINESS.A", override(), desk="A")
    assert not registry.get_calendar("COMPOSITE.ROOT", desk="A").is_business_day(D)
    registry.register_version(
        "BUSINESS.A",
        "2",
        replace(a, holidays=frozenset({D})),
        published_at=PUB + timedelta(days=1),
    )
    assert registry.get_calendar("COMPOSITE.ROOT").is_business_day(D)
    with pytest.raises(CalendarVersionMismatchError):
        wrong = replace(
            shared,
            calendar_id="COMPOSITE.WRONG",
            components=[CalendarComponent("BUSINESS.A", "1", b)],
        )
        registry.register_calendar(wrong)
    with pytest.raises(UnknownCalendarError):
        registry.unregister_calendar("BUSINESS.A", version="1")


def test_provider_discovery_adapters_and_extension_version_integrity():
    class Provider:
        version = "2027"

        def discover(self):
            return ["BUSINESS.GB"]

    class Adapter:
        def adapt(self, value):
            return BusinessDayCalendar(holidays=frozenset(value))

    registry = r.CalendarRegistry()
    provider = Provider()
    registry.register_provider(
        "official",
        provider,
        version="2027",
        calendar_ids=["BUSINESS.GB"],
        capabilities=["holidays"],
    )
    registry.register_adapter("dates", Adapter(), version="1")
    registry.register_adapter("empty", lambda _: BusinessDayCalendar(), version="1")
    registry.register_provider("callable", lambda: ["BUSINESS.US"], version="1")
    assert registry.discover_calendars("official") == ("BUSINESS.GB",)
    assert registry.discover_calendars("callable") == ("BUSINESS.US",)
    assert len(registry.list_providers()) == len(registry.list_adapters()) == 2
    registry.register_calendar(
        [D],
        calendar_id="BUSINESS.GB",
        version="1",
        adapter_id="dates",
        provider_id="official",
    )
    registry.register_calendar(
        None, calendar_id="BUSINESS.US", version="1", adapter_id="empty"
    )
    assert not registry.get_calendar("BUSINESS.GB").is_business_day(D)
    assert registry.get_calendar("BUSINESS.US").is_business_day(D)
    for action in (
        lambda: registry.register_provider("official", provider, version="2027"),
        lambda: registry.register_adapter("invalid", object(), version="1"),
    ):
        with pytest.raises((DuplicateCalendarError, TypeError)):
            action()
    with pytest.raises(UnknownCalendarError):
        registry.get_provider("missing")
    with pytest.raises(UnknownCalendarError):
        add(registry, "BUSINESS.MISSING", provider_id="missing")
    provider.version = "2028"
    with pytest.raises(CalendarVersionMismatchError, match="drifted"):
        registry.verify_integrity()


def test_concurrent_registration_duplicate_race_and_transaction_visibility():
    registry = r.CalendarRegistry()

    def race(index):
        try:
            add(registry)
            return True
        except DuplicateCalendarError:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(race, range(16))) == 1
    entered, release, reading = Event(), Event(), Event()

    def writer():
        with registry.transaction():
            add(registry, "BUSINESS.A")
            entered.set()
            assert release.wait(5)
            add(registry, "BUSINESS.B")

    def reader():
        reading.set()
        return registry.list_calendars()

    with ThreadPoolExecutor(max_workers=2) as pool:
        writing = pool.submit(writer)
        assert entered.wait(5)
        pending = pool.submit(reader)
        assert reading.wait(5) and not pending.done()
        release.set()
        writing.result(timeout=5)
        assert pending.result(timeout=5) == ("BUSINESS.A", "BUSINESS.B", "BUSINESS.GB")
    assert registry.verify_integrity()


@dataclass(frozen=True)
class CustomCalendar:
    calendar_id: str = "CUSTOM.DESK_A"
    version: str = "1"
    payload: object = None

    def is_business_day(self, day):
        return True

    def session_for_date(self, day):
        return "custom-session"


def test_immutable_custom_payloads_hashes_and_defensive_integrity_checks():
    registry = r.CalendarRegistry()
    payload = MappingProxyType(
        {
            "decimal": Decimal("1.20"),
            "ratio": Fraction(1, 3),
            "zone": ZoneInfo("UTC"),
            "data": b"abc",
            "span": timedelta(microseconds=1),
            "labels": frozenset({"A", "B"}),
            "number": 1.5,
        }
    )
    custom = CustomCalendar(payload=payload)
    registry.register_calendar(custom, published_at=PUB)
    view = registry.get_calendar("CUSTOM.DESK_A")
    assert view.is_business_day(D) and view.session_for_date(D) == "custom-session"
    assert registry.verify_integrity(registry.registry_hash())
    with pytest.raises(TypeError):
        view.payload["new"] = 1
    object.__setattr__(custom, "version", "mutated-input")
    assert registry.get_calendar("CUSTOM.DESK_A").version == "1"
    with pytest.raises(ReferenceDataIntegrityError):
        registry.verify_integrity("wrong")
    entry = registry._state.entries[("CUSTOM.DESK_A", "1")]
    object.__setattr__(entry.definition, "payload", None)
    with pytest.raises(ReferenceDataIntegrityError, match="checksum"):
        registry.verify_integrity()


@pytest.mark.parametrize(
    "value",
    [
        "GB",
        "TRADING.CME.CL@2027",
        "BUSINESS..GB",
        "BUSINESS.ï¼§ï¼¢",
        "BUSINESS.ÃŸ",
        "BUSINESS.GB/US",
        "A." + "B" * 170,
    ],
)
def test_canonical_identifier_validation(value):
    with pytest.raises(InvalidCalendarError):
        r.canonical_identifier(value)


@pytest.mark.parametrize(
    "action,error",
    [
        (
            lambda reg: reg.register_calendar(
                object(), calendar_id="CUSTOM.A", version="1"
            ),
            TypeError,
        ),
        (lambda reg: reg.register_calendar(CustomCalendar(payload=[1])), TypeError),
        (
            lambda reg: reg.register_calendar(CustomCalendar(payload={1: "bad"})),
            TypeError,
        ),
        (
            lambda reg: reg.register_calendar(CustomCalendar(payload=object())),
            TypeError,
        ),
        (
            lambda reg: reg.register_calendar(definition(), version="2"),
            CalendarVersionMismatchError,
        ),
        (
            lambda reg: reg.register_calendar(definition(), calendar_id="BUSINESS.US"),
            CalendarVersionMismatchError,
        ),
        (lambda reg: add(reg, effective_from=D, effective_to=D), ValueError),
        (lambda reg: add(reg, effective_from=datetime(2027, 1, 4)), TypeError),
        (lambda reg: add(reg, dependencies=["BUSINESS.MISSING"]), TypeError),
        (
            lambda reg: reg.register_alias("bad alias", "BUSINESS.GB"),
            InvalidCalendarError,
        ),
        (lambda reg: reg.register_alias("ÃŸ", "BUSINESS.GB"), InvalidCalendarError),
        (lambda reg: reg.register_alias("", "BUSINESS.GB"), ValueError),
        (lambda reg: add(reg, aliases="GB"), TypeError),
        (
            lambda reg: reg.register_calendar(CustomCalendar(payload=float("nan"))),
            ValueError,
        ),
    ],
)
def test_invalid_registrations_are_atomic(action, error):
    registry = r.CalendarRegistry()
    before = registry.registry_hash()
    with pytest.raises(error):
        action(registry)
    assert registry.registry_hash() == before


def test_cyclic_mutable_and_callable_calendar_payload_contracts():
    registry = r.CalendarRegistry()
    cyclic = CustomCalendar()
    object.__setattr__(cyclic, "payload", cyclic)
    with pytest.raises(InvalidCalendarError, match="Circular calendar payload"):
        registry.register_calendar(cyclic)

    @dataclass
    class MutableCalendar:
        calendar_id: str = "CUSTOM.MUTABLE"
        version: str = "1"

    with pytest.raises(TypeError, match="frozen"):
        registry.register_calendar(MutableCalendar())
    # Mutable input dictionaries are detached and frozen, including nested data.
    payload = {
        "parameters": {"threshold": Decimal("0.25")},
        "callback": lambda value: value,
    }
    registry.register_calendar(CustomCalendar(payload=payload))
    payload["parameters"]["threshold"] = Decimal("0.99")
    view = registry.get_calendar("CUSTOM.DESK_A")
    assert view.payload["parameters"]["threshold"] == Decimal("0.25")
    assert view.payload["callback"](3) == 3
    assert registry.verify_integrity()


def test_integrity_rejects_corrupted_alias_override_and_registration_metadata():
    registry = r.CalendarRegistry()
    add(registry)
    registry._state = replace(
        registry._state, aliases=MappingProxyType({"BUSINESS.GB": "BUSINESS.GB"})
    )
    with pytest.raises(DuplicateCalendarError, match="collides"):
        registry.verify_integrity()
    registry = r.CalendarRegistry()
    add(registry)
    record = registry.register_override("BUSINESS.GB", override())
    object.__setattr__(record.override, "reason", "corrupted")
    with pytest.raises(ReferenceDataIntegrityError, match="override checksum"):
        registry.verify_integrity()
    registry = r.CalendarRegistry()
    add(registry)
    registry.register_override("BUSINESS.GB", override())
    registry._state = replace(registry._state, entries=MappingProxyType({}))
    with pytest.raises(UnknownCalendarError, match="Override references"):
        registry.verify_integrity()
    registry = r.CalendarRegistry()
    entry = add(registry)
    object.__setattr__(entry, "version", "corrupt")
    with pytest.raises(ReferenceDataIntegrityError, match="metadata mismatch"):
        registry.verify_integrity()


def test_corrupted_dependency_cycle_is_bounded_during_lookup():
    registry = r.CalendarRegistry()
    base = BusinessDayCalendar()
    registry.register_calendar(base, calendar_id="BUSINESS.GB", version="1")
    composite = CompositeCalendar(
        "COMPOSITE.GB",
        [CalendarComponent("BUSINESS.GB", "1", base)],
        CalendarDateBasis("UTC"),
    )
    entry = registry.register_calendar(composite)
    recursive = CalendarComponent("COMPOSITE.GB", "1", entry.definition)
    object.__setattr__(entry.definition, "components", (recursive,))
    with pytest.raises(InvalidCalendarError, match="Circular calendar lookup"):
        registry.get_calendar("COMPOSITE.GB")


def test_dependency_depth_is_bounded_even_in_topological_registration_order():
    registry = r.CalendarRegistry()
    before = registry.registry_hash()
    with (
        pytest.raises(InvalidCalendarError, match="depth exceeds"),
        registry.transaction(),
    ):
        for index in range(130):
            dependencies = (
                ()
                if index == 0
                else (r.CalendarReference(f"CUSTOM.NODE_{index - 1}", "1"),)
            )
            add(registry, f"CUSTOM.NODE_{index}", dependencies=dependencies)
    assert registry.registry_hash() == before
