"""Synthetic contract operations; no fixture asserts official market coverage."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from importlib import import_module

import pytest

from commodex.core.calendar.exceptions import (
    HistoricalDataUnavailableError,
    MissingReferenceDataError,
    UnconfirmedCalendarError,
)
from commodex.core.calendar.physical_markets import energy
from commodex.core.calendar.physical_markets.base import (
    PhysicalMarketRegistry,
    market_rule_id,
)
from commodex.core.calendar.reference import (
    ReferenceLedger,
    ReferenceRecord,
    ReferenceSource,
)
from commodex.core.calendar.registry import CalendarRegistry
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    UTCTimestamp,
    WeekMask,
)

PUB = UTCTimestamp(datetime(2026, 1, 1, tzinfo=UTC))
CUT = UTCTimestamp(datetime(2027, 1, 1, tzinfo=UTC))


def record(
    module=energy,
    *,
    market="EXAMPLE.LOCAL",
    operations=None,
    scheme=None,
    vintage=None,
    record_id="SYNTHETIC.V1",
    **changes,
):
    scope = (
        {"scheme_id": scheme, "vintage": vintage}
        if module.DOMAIN == "environmental"
        else {}
    )
    payload = dict(
        family=module.FAMILY_ID,
        domain=module.DOMAIN,
        market_id=market,
        commodity_id="EXAMPLE.COMMODITY",
        location_id="EXAMPLE.LOCATION",
        timezone="Europe/London",
        operations=operations
        or {
            "delivery": {
                "kind": "window",
                "weekdays": [0, 1, 2, 3, 4, 5, 6],
                "start_local": "00:00",
                "end_local": "00:00",
                "end_day_offset": 1,
            }
        },
        **scope,
    )
    values = {
        "record_id": record_id,
        "entity_id": module.rule_id(market, **scope),
        "category": "operational_market",
        "version": "1",
        "version_basis": "calendar_date",
        "valid_from": date(2026, 1, 1),
        "valid_to": None,
        "published_at": PUB,
        "recorded_at": PUB,
        "source": ReferenceSource(
            "SYNTHETIC.CONTRACT", "Example only", "Declared terms"
        ),
        "payload": payload,
        "confirmation_status": "confirmed",
        "verification_status": "unverified",
    }
    values.update(changes)
    return ReferenceRecord(**values)


def resolve(module=energy, records=None, **query):
    registry = PhysicalMarketRegistry(
        ReferenceLedger(tuple(records or (record(module),)))
    )
    return module.get_calendar(
        registry,
        "EXAMPLE.LOCAL",
        on_date=date(2027, 1, 1),
        as_of=CUT,
        minimum_verification="unverified",
        **query,
    )


@pytest.mark.parametrize(
    ("label", "hours"), [("2027-03-28", 23), ("2027-03-29", 24), ("2027-10-31", 25)]
)
def test_synthetic_delivery_windows_use_actual_dst_elapsed_hours(label, hours):
    market = resolve()
    event = market.get_delivery_window(date.fromisoformat(label))
    assert event.value.interval.duration == timedelta(hours=hours)
    assert event.as_of == CUT
    assert event.convention.provenance[0].source_id == "SYNTHETIC.CONTRACT"
    assert not event.is_projected


def test_operational_filters_bounded_search_and_ordered_schedule():
    r = record(
        operations={
            "delivery": {
                "kind": "window",
                "weekdays": [0],
                "months": [1],
                "start_local": "08:00",
                "end_local": "17:00",
            }
        }
    )
    market = resolve(records=(r,))
    assert not market.is_delivery_day(date(2027, 1, 1))
    assert market.get_next_eligible_delivery(
        date(2027, 1, 1), max_days=4
    ).operational_date == date(2027, 1, 4)
    schedule = market.generate_schedule(
        date(2027, 1, 1), date(2027, 2, 1), operation="delivery"
    )
    assert [e.operational_date.day for e in schedule.events] == [4, 11, 18, 25]
    with pytest.raises(HistoricalDataUnavailableError, match="bound"):
        market.get_next_eligible_delivery(date(2027, 1, 1), max_days=3)
    with pytest.raises(ValueError, match="max_days"):
        market.generate_schedule(
            date(2027, 1, 1), date(2027, 2, 1), operation="delivery", max_days=2
        )
    with pytest.raises(ValueError):
        market.get_next_eligible_delivery(date(2027, 1, 1), max_days=True)
    with pytest.raises(MissingReferenceDataError):
        market.get_event("invented", date(2027, 1, 1))
    with pytest.raises(HistoricalDataUnavailableError, match="eligible"):
        market.get_delivery_window(date(2027, 1, 1))


def test_versioned_operations_distinguish_effective_public_and_system_dates():
    base = record()
    changed = record(
        record_id="SYNTHETIC.V2",
        version="2",
        valid_from=date(2027, 2, 1),
        published_at=UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC)),
        recorded_at=UTCTimestamp(datetime(2027, 1, 2, tzinfo=UTC)),
        supersedes=(base.record_id,),
        operations={
            "delivery": {
                "kind": "window",
                "weekdays": [0, 1, 2, 3, 4],
                "start_local": "09:00",
                "end_local": "17:00",
            }
        },
    )
    registry = PhysicalMarketRegistry(ReferenceLedger((base, changed)))
    public = energy.get_calendar(
        registry,
        "EXAMPLE.LOCAL",
        on_date=date(2027, 1, 1),
        as_of=CUT,
        minimum_verification="unverified",
    )
    replay = energy.get_calendar(
        registry,
        "EXAMPLE.LOCAL",
        on_date=date(2027, 1, 1),
        as_of=CUT,
        recorded_as_of=CUT,
        minimum_verification="unverified",
    )
    assert public.get_delivery_window(
        date(2027, 2, 1)
    ).value.interval.duration == timedelta(hours=8)
    assert replay.get_delivery_window(
        date(2027, 2, 1)
    ).value.interval.duration == timedelta(hours=24)
    assert public.get_delivery_window(
        date(2027, 1, 4)
    ).value.interval.duration == timedelta(hours=24)
    assert (
        public.generate_schedule(
            date(2027, 1, 31), date(2027, 2, 2), operation="delivery"
        )
        .events[-1]
        .convention.resolution.records[-1]
        .record_id
        == "SYNTHETIC.V2"
    )
    with pytest.raises(HistoricalDataUnavailableError):
        energy.get_calendar(
            registry, "EXAMPLE.LOCAL", on_date=date(2027, 1, 1), as_of=CUT
        )
    projected = replace(base, record_id="PROJECTED", confirmation_status="projected")
    with pytest.raises(UnconfirmedCalendarError):
        resolve(records=(projected,))
    assert (
        resolve(records=(projected,), allow_projected=True)
        .get_delivery_window(date(2027, 1, 1))
        .is_projected
    )


def test_operational_nomination_inspection_payment_and_calendar_snapshot():
    calendars = CalendarRegistry()
    definition = CalendarDefinition(
        "BANK.EXAMPLE",
        "Example bank",
        calendar_type="banking",
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=(),
        session_templates=(),
        overrides=(),
        valid_from=date(2026, 1, 1),
        valid_to=date(2030, 12, 31),
        version="1",
        provenance=CalendarProvenance(
            source="SYNTHETIC.BANK", source_id="SYNTHETIC.BANK", published_at=PUB
        ),
    )
    calendars.register_calendar(definition)
    rules = {
        "nomination": {
            "kind": "deadline",
            "local_clock": "12:00",
            "business_day_offset": -1,
            "calendar_id": "BANK.EXAMPLE",
        },
        "inspection": {
            "kind": "window",
            "weekdays": [0, 1, 2, 3, 4],
            "start_local": "09:00",
            "end_local": "10:00",
        },
        "settlement": {
            "kind": "payment",
            "calendar_id": "BANK.EXAMPLE",
            "anchor_kind": "invoice_date",
            "lag_rule": {"offset": 2},
        },
    }
    registry = PhysicalMarketRegistry(
        ReferenceLedger((record(operations=rules),)), calendars
    )
    market = energy.get_calendar(
        registry,
        "EXAMPLE.LOCAL",
        on_date=date(2027, 1, 1),
        as_of=CUT,
        minimum_verification="unverified",
    )
    assert registry.calendars.is_frozen()
    deadline = market.get_nomination_deadline(date(2027, 1, 4))
    assert deadline.value == UTCTimestamp(datetime(2027, 1, 1, 12, tzinfo=UTC))
    assert deadline.calendar_versions
    assert market.get_inspection_window(
        date(2027, 1, 4)
    ).value.interval.duration == timedelta(hours=1)
    assert market.get_settlement_date(date(2027, 1, 4)).value.due_date == date(
        2027, 1, 6
    )
    assert market.get_settlement_date(date(2027, 1, 4)).calendar_versions
    no_calendars = PhysicalMarketRegistry(registry.ledger)
    missing = energy.get_calendar(
        no_calendars,
        "EXAMPLE.LOCAL",
        on_date=date(2027, 1, 1),
        as_of=CUT,
        minimum_verification="unverified",
    )
    with pytest.raises(MissingReferenceDataError, match="registry"):
        missing.get_nomination_deadline(date(2027, 1, 4))


PHYSICAL = (
    "agriculture",
    "auction_markets",
    "bullion",
    "chemicals",
    "critical_minerals",
    "dairy",
    "energy",
    "fertilisers",
    "forestry",
    "gemstones",
    "metals",
    "nuclear",
    "otc",
    "procurement",
    "seafood",
    "water",
    "wool",
)
ENVIRONMENTAL = (
    "carbon_allowances",
    "carbon_offsets",
    "renewable_certificates",
    "renewable_fuel_credits",
)
ORGANISED = ("freight", "water", "weather")


@pytest.mark.parametrize(
    ("package", "family"),
    [("physical_markets", f) for f in PHYSICAL]
    + [("environmental_markets", f) for f in ENVIRONMENTAL]
    + [("organised_markets", f) for f in ORGANISED],
)
def test_every_family_exposes_real_shared_resolution_and_rejects_wrong_operations(
    package, family
):
    module = import_module("commodex.core.calendar." + package + "." + family)
    operation = min(module.SUPPORTED_OPERATIONS)
    scope = (
        {"scheme": "EXAMPLE.SCHEME", "vintage": 2026}
        if package == "environmental_markets"
        else {}
    )
    r = record(
        module, operations={operation: {"kind": "day", "weekdays": [0]}}, **scope
    )
    registry = PhysicalMarketRegistry(ReferenceLedger((r,)))
    scope_query = {"scheme_id": "EXAMPLE.SCHEME", "vintage": 2026} if scope else {}
    kwargs = dict(
        on_date=date(2027, 1, 1),
        as_of=CUT,
        minimum_verification="unverified",
        **scope_query,
    )
    market = module.get_calendar(registry, "EXAMPLE.LOCAL", **kwargs)
    assert market.get_event(operation, date(2027, 1, 4)).value is True
    with pytest.raises(TypeError):
        module.get_calendar(registry, "EXAMPLE.LOCAL", misspelled_policy=True, **kwargs)
    with pytest.raises(TypeError):
        module.get_calendar(object(), "EXAMPLE.LOCAL", **kwargs)
    bad = replace(
        r,
        payload={
            **dict(r.payload),
            "operations": {"unknown": {"kind": "day", "weekdays": [0]}},
        },
    )
    with pytest.raises(ValueError, match="Unsupported"):
        module.get_calendar(
            PhysicalMarketRegistry(ReferenceLedger((bad,))), "EXAMPLE.LOCAL", **kwargs
        )


def test_environmental_programmes_and_vintages_are_not_interchangeable():
    from commodex.core.calendar.environmental_markets import carbon_offsets as offsets

    r = record(
        offsets,
        scheme="EXAMPLE.PROGRAMME.A",
        vintage=2025,
        operations={
            "retirement": {
                "kind": "deadline",
                "local_clock": "17:00",
                "calendar_day_offset": 10,
            }
        },
    )
    registry = PhysicalMarketRegistry(ReferenceLedger((r,)))
    kwargs = {
        "on_date": date(2027, 1, 1),
        "as_of": CUT,
        "minimum_verification": "unverified",
    }
    for scope in (
        {"scheme_id": "EXAMPLE.PROGRAMME.B", "vintage": 2025},
        {"scheme_id": "EXAMPLE.PROGRAMME.A", "vintage": 2026},
    ):
        with pytest.raises(HistoricalDataUnavailableError):
            offsets.get_calendar(registry, "EXAMPLE.LOCAL", **scope, **kwargs)
    with pytest.raises(TypeError):
        offsets.get_calendar(registry, "EXAMPLE.LOCAL", **kwargs)
    with pytest.raises(ValueError):
        market_rule_id("carbon_offsets", "EXAMPLE.LOCAL", domain="environmental")
    actual = offsets.get_calendar(
        registry,
        "EXAMPLE.LOCAL",
        scheme_id="EXAMPLE.PROGRAMME.A",
        vintage=2025,
        **kwargs,
    )
    assert actual.get_event("retirement", date(2027, 1, 1)).value == UTCTimestamp(
        datetime(2027, 1, 11, 17, tzinfo=UTC)
    )
    assert actual.convention.vintage == 2025
    assert actual.convention.scheme_id == "EXAMPLE.PROGRAMME.A"
    with pytest.raises(HistoricalDataUnavailableError):
        offsets.get_calendar(
            PhysicalMarketRegistry(),
            "EXAMPLE.LOCAL",
            scheme_id="EXAMPLE.PROGRAMME.A",
            vintage=2025,
            **kwargs,
        )


def test_weather_periods_and_physical_water_scope_remain_distinct():
    from commodex.core.calendar.organised_markets import water as organised_water
    from commodex.core.calendar.organised_markets import weather
    from commodex.core.calendar.physical_markets import water as physical_water

    r = record(
        weather,
        operations={
            "observation": {
                "kind": "period",
                "profile": {"day_boundary": "06:00", "monthly_resolution": "calendar"},
            }
        },
    )
    weather_calendar = resolve(weather, records=(r,))
    event = weather_calendar.get_observation_period(
        "JAN27",
        operation="observation",
        on_date=date(2027, 1, 1),
        reference_timestamp=CUT,
    )
    assert event.convention.resolution.records[0].record_id == "SYNTHETIC.V1"
    period = event.value
    assert period.start == UTCTimestamp(datetime(2027, 1, 1, 6, tzinfo=UTC))
    assert period.end == UTCTimestamp(datetime(2027, 2, 1, 6, tzinfo=UTC))
    assert period.reference_timestamp == CUT
    assert physical_water.rule_id("EXAMPLE.WATER") != organised_water.rule_id(
        "EXAMPLE.WATER"
    )
    registry = PhysicalMarketRegistry(
        ReferenceLedger(
            (
                record(
                    physical_water,
                    operations={"delivery": {"kind": "day", "weekdays": [0]}},
                ),
            )
        )
    )
    with pytest.raises(HistoricalDataUnavailableError):
        organised_water.get_calendar(
            registry,
            "EXAMPLE.LOCAL",
            on_date=date(2027, 1, 1),
            as_of=CUT,
            minimum_verification="unverified",
        )


@pytest.mark.parametrize(
    "rule",
    [
        {"kind": "window", "start_local": "09:00", "end_local": "17:00"},
        {"kind": "day", "weekdays": [7]},
        {"kind": "day", "weekdays": [True]},
        {"kind": "deadline", "local_clock": "12:00", "business_day_offset": 1},
        {"kind": "deadline", "local_clock": "12:00+01:00"},
        {"kind": "deadline"},
        {"kind": "payment", "calendar_id": "BANK.EXAMPLE"},
        {"kind": "unknown"},
        {"kind": "day", "weekdays": [0], "typo": True},
    ],
)
def test_missing_or_unknown_contract_parameters_fail_closed(rule):
    with pytest.raises((ValueError, MissingReferenceDataError)):
        resolve(records=(record(operations={"delivery": rule}),))


def test_freight_assessments_reuse_fixing_engine_and_preserve_both_source_records():
    from commodex.core.calendar.organised_markets import freight

    calendars = CalendarRegistry()
    definition = CalendarDefinition(
        "BANK.EXAMPLE",
        "Example bank",
        calendar_type="banking",
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=(),
        session_templates=(),
        overrides=(),
        valid_from=date(2026, 1, 1),
        valid_to=date(2030, 12, 31),
        version="1",
        provenance=CalendarProvenance(source="Synthetic bank", published_at=PUB),
    )
    calendars.register_calendar(definition)
    domain = record(
        freight,
        operations={
            "observation": {
                "kind": "period",
                "profile": {"day_boundary": "00:00", "monthly_resolution": "calendar"},
            },
            "assessment": {
                "kind": "fixings",
                "reference_entity_id": "EXAMPLE.FREIGHT.ASSESSMENT",
                "calendar_id": "BANK.EXAMPLE",
            },
        },
    )
    benchmark = ReferenceRecord(
        record_id="EXAMPLE.ASSESSMENT.V1",
        entity_id="EXAMPLE.FREIGHT.ASSESSMENT",
        category="assessment_rule",
        version="1",
        version_basis="assessment_date",
        valid_from=date(2026, 1, 1),
        valid_to=None,
        published_at=PUB,
        recorded_at=PUB,
        source=ReferenceSource("SYNTHETIC.BENCHMARK", "Example", "Assessment terms"),
        payload={
            "benchmark_id": "EXAMPLE.FREIGHT",
            "frequency": "business",
            "local_times": ["16:00"],
            "timezone": "Europe/London",
            "publication_lag_seconds": 1800,
        },
        confirmation_status="confirmed",
        verification_status="unverified",
    )
    registry = PhysicalMarketRegistry(ReferenceLedger((domain, benchmark)), calendars)
    market = freight.get_calendar(
        registry,
        "EXAMPLE.LOCAL",
        on_date=date(2027, 1, 1),
        as_of=CUT,
        minimum_verification="unverified",
    )
    period = market.get_observation_period(
        "JAN27",
        operation="observation",
        on_date=date(2027, 1, 1),
        reference_timestamp=CUT,
    ).value
    event = market.get_fixing_schedule(
        period, operation="assessment", on_date=date(2027, 1, 1)
    )
    assert len(event.value.value.fixings) == 21
    assert (
        event.convention.resolution.records[0].source.source_id == "SYNTHETIC.CONTRACT"
    )
    assert event.value.resolution.records[0].source.source_id == "SYNTHETIC.BENCHMARK"
    assert event.value.value.fixings[0].scheduled_date == date(2027, 1, 1)
    assert event.value.value.fixings[-1].scheduled_date == date(2027, 1, 29)
    from commodex.core.calendar.serialisation import dumps, loads

    restored = loads(dumps(event))
    assert restored == event
    assert restored.as_of == CUT
    assert restored.recorded_as_of is None
    assert (
        restored.convention.resolution.records[0].source.source_id
        == "SYNTHETIC.CONTRACT"
    )
    assert (
        restored.value.resolution.records[0].source.source_id == "SYNTHETIC.BENCHMARK"
    )
    assert [fixing.scheduled_date for fixing in restored.value.value.fixings] == [
        fixing.scheduled_date for fixing in event.value.value.fixings
    ]


def test_observation_period_rejects_temporary_convention_amendment_inside_month():
    from commodex.core.calendar.organised_markets import weather

    base = record(
        weather,
        operations={
            "observation": {
                "kind": "period",
                "profile": {"day_boundary": "00:00", "monthly_resolution": "calendar"},
            }
        },
    )
    temporary = record(
        weather,
        record_id="TEMPORARY.V2",
        version="2",
        valid_from=date(2027, 1, 10),
        valid_to=date(2027, 1, 12),
        priority=1,
        operations={
            "observation": {
                "kind": "period",
                "profile": {"day_boundary": "06:00", "monthly_resolution": "calendar"},
            }
        },
    )
    # Explicit scoped base versions with a finite replacement interval cannot
    # be ignored just because the first and final dates share the same version.
    market = resolve(weather, records=(base, temporary))
    with pytest.raises(HistoricalDataUnavailableError, match="subperiods"):
        market.get_observation_period(
            "JAN27",
            operation="observation",
            on_date=date(2027, 1, 1),
            reference_timestamp=CUT,
        )


@pytest.mark.parametrize(
    "scope",
    [{"domain": "invalid"}, {"vintage": True}, {"vintage": 0}, {"scheme_id": ""}],
)
def test_invalid_market_scope_components_reject_before_reference_lookup(scope):
    with pytest.raises(ValueError):
        market_rule_id("energy", "EXAMPLE", **scope)


def test_serializable_operational_records_enforce_invariants_at_construction():
    from commodex.core.calendar.physical_markets.base import PhysicalDeliveryWindow
    from commodex.core.calendar.types import TimeInterval

    market = resolve()
    event = market.get_delivery_window(date(2027, 1, 1))
    for patch, error in (
        ({"resolution": None}, TypeError),
        ({"operations": {}}, ValueError),
        ({"market_id": "OTHER"}, ValueError),
        ({"commodity_id": ""}, ValueError),
    ):
        with pytest.raises(error):
            replace(market.convention, **patch)
    for interval in (None, TimeInterval(CUT, CUT)):
        with pytest.raises(ValueError):
            PhysicalDeliveryWindow("delivery", date(2027, 1, 1), interval, "UTC")
    for patch in ({"convention": None}, {"is_projected": 1}):
        with pytest.raises(TypeError):
            replace(event, **patch)
    schedule = market.generate_schedule(
        date(2027, 1, 1), date(2027, 1, 3), operation="delivery"
    )
    for patch in (
        {"market_id": "OTHER"},
        {"operation": "other"},
        {"events": (None,)},
        {"events": tuple(reversed(schedule.events))},
        {"as_of": PUB},
        {"recorded_as_of": PUB},
    ):
        with pytest.raises(ValueError):
            replace(schedule, **patch)
    assert (
        resolve(
            records=(
                record(
                    confirmation_status="projected",
                    verification_status="source_checked",
                ),
            ),
            allow_projected=True,
        )
        .convention.provenance[0]
        .status.value
        == "projected"
    )
    with pytest.raises(TypeError):
        market.is_delivery_day(datetime(2027, 1, 1))
    with pytest.raises(TypeError):
        PhysicalMarketRegistry(None)
    with pytest.raises(TypeError):
        PhysicalMarketRegistry(calendars=object())
    empty = PhysicalMarketRegistry()
    registered = empty.register(record())
    assert empty.ledger.records == () and len(registered.ledger.records) == 1


@pytest.mark.parametrize(
    "patch",
    [
        {"category": "other"},
        {"payload": {}},
        {"payload": {**dict(record().payload), "unexpected": 1}},
        {"payload": {**dict(record().payload), "market_id": "OTHER"}},
        {"payload": {**dict(record().payload), "operations": []}},
        {"payload": {**dict(record().payload), "operations": {}}},
    ],
)
def test_bad_reference_category_scope_and_shape_are_rejected(patch):
    with pytest.raises(ValueError):
        resolve(records=(replace(record(), **patch),))


@pytest.mark.parametrize(
    "rule",
    [
        {"kind": "day", "weekdays": "all"},
        {"kind": "deadline", "local_clock": "12:00", "calendar_day_offset": True},
        {
            "kind": "deadline",
            "local_clock": "12:00",
            "business_day_offset": 36601,
            "calendar_id": "BANK.TEST",
        },
        {"kind": "deadline", "local_clock": "12:00", "ambiguous_time": "typo"},
        {"kind": "deadline", "local_clock": "12:00", "nonexistent_time": "typo"},
        {"kind": "period", "profile": None},
        {"kind": "period", "profile": {}},
        {
            "kind": "period",
            "profile": {
                "day_boundary": "12:00+01:00",
                "monthly_resolution": "calendar",
            },
        },
    ],
)
def test_strict_profile_and_local_clock_policy_validation(rule):
    with pytest.raises((ValueError, TypeError)):
        resolve(records=(record(operations={"delivery": rule}),))


def test_operation_kind_mismatches_cannot_silently_fall_back():
    market = resolve(
        records=(
            record(
                operations={
                    "delivery": {"kind": "day", "weekdays": [0], "months": [1]},
                    "nomination": {
                        "kind": "deadline",
                        "local_clock": "12:00",
                        "ambiguous_time": "earlier",
                        "nonexistent_time": "shift_forward",
                    },
                }
            ),
        )
    )
    assert not market.is_delivery_day(date(2027, 2, 1))
    for operation in ("unknown", "nomination"):
        with pytest.raises(MissingReferenceDataError):
            market.is_operational_day(date(2027, 1, 1), operation=operation)
    with pytest.raises(MissingReferenceDataError):
        market.generate_schedule(
            date(2027, 1, 1), date(2027, 1, 2), operation="unknown"
        )
    with pytest.raises(MissingReferenceDataError):
        market.get_observation_period(
            "JAN27",
            operation="delivery",
            on_date=date(2027, 1, 1),
            reference_timestamp=CUT,
        )
    with pytest.raises(MissingReferenceDataError):
        market.get_fixing_schedule(None, operation="delivery", on_date=date(2027, 1, 1))
    assert (
        len(
            market.generate_schedule(
                date(2027, 1, 1), date(2027, 1, 3), operation="nomination"
            ).events
        )
        == 2
    )
    period_market = resolve(
        records=(
            record(
                operations={
                    "pricing": {
                        "kind": "period",
                        "profile": {
                            "day_boundary": "00:00",
                            "monthly_resolution": "calendar",
                        },
                    }
                }
            ),
        )
    )
    with pytest.raises(ValueError, match="Period/fixing"):
        period_market.get_event("pricing", date(2027, 1, 1))


def test_explicit_calendar_can_define_eligibility_without_a_weekday_fallback():
    calendars = CalendarRegistry()
    calendars.register_calendar(
        CalendarDefinition(
            "BANK.EXAMPLE",
            "Synthetic calendar",
            calendar_type="banking",
            timezone="UTC",
            weekmask=WeekMask.MON_FRI,
            holiday_rules=(),
            session_templates=(),
            overrides=(),
            valid_from=date(2026, 1, 1),
            valid_to=None,
            version="1",
            provenance=CalendarProvenance(
                source="Synthetic calendar", published_at=PUB
            ),
        )
    )
    registry = PhysicalMarketRegistry(
        ReferenceLedger(
            (
                record(
                    operations={
                        "delivery": {"kind": "day", "calendar_id": "BANK.EXAMPLE"}
                    }
                ),
            )
        ),
        calendars,
    )
    market = energy.get_calendar(
        registry,
        "EXAMPLE.LOCAL",
        on_date=date(2027, 1, 1),
        as_of=CUT,
        minimum_verification="unverified",
    )
    assert market.is_delivery_day(date(2027, 1, 4))
    assert not market.is_delivery_day(date(2027, 1, 3))
    assert market.get_event("delivery", date(2027, 1, 4)).calendar_versions


def test_environmental_units_snapshot_classification_is_atomic_and_scope_checked():
    from commodex.core.calendar.environmental_markets import (
        auction_calendars,
        list_environmental_instruments,
        register_units_classifications,
        registry_calendars,
    )
    from commodex.core.calendar.market_calendars import (
        get_auction_calendar,
        get_registry_calendar,
    )

    assert registry_calendars.get_registry_calendar is get_registry_calendar
    assert auction_calendars.get_auction_calendar is get_auction_calendar

    class Classifications:
        def __init__(self):
            self.rows = ()

        def classify_units(self, rows):
            self.rows = tuple(rows)

    registry = Classifications()
    native = list_environmental_instruments()[0]
    rows = register_units_classifications(
        registry, [{"id": native}, {"id": "API_gravity"}, {"id": "m3"}]
    )
    assert rows == (
        (native, "environmental_instrument"),
        ("API_gravity", "analytical_property"),
        ("m3", "measurement_unit"),
    )
    assert registry.rows == rows
    for records in (
        [{"id": ""}],
        [{"id": 12}],
        [{"id": "UNKNOWN", "definition": "[instrument_UNKNOWN]"}],
        [{"id": "UNKNOWN", "definition": "[renewable_identification_number]"}],
        [{"id": "m3"}] * 100001,
    ):
        with pytest.raises(ValueError):
            register_units_classifications(registry, records)
        assert registry.rows == rows
    with pytest.raises(ValueError, match="snapshot"):
        list_environmental_instruments(reference_version="missing")


def test_operational_records_roundtrip_with_replay_projection_policy_and_provenance():
    from commodex.core.calendar.serialisation import dumps, loads

    market = resolve(
        records=(record(confirmation_status="projected"),),
        allow_projected=True,
        recorded_as_of=CUT,
    )
    event = market.get_delivery_window(date(2027, 3, 28))
    schedule = market.generate_schedule(
        date(2027, 3, 27), date(2027, 3, 30), operation="delivery"
    )
    for value in (market.convention, event.value, event, schedule):
        assert loads(dumps(value)) == value
    restored = loads(dumps(schedule))
    assert restored.as_of == CUT and restored.recorded_as_of == CUT
    assert restored.events[1].value.interval.duration == timedelta(hours=23)
    assert all(item.is_projected for item in restored.events)
    assert restored.events[0].convention.policy["minimum_verification"] == "unverified"
    assert restored.events[0].convention.policy["allow_projected"] is True
    assert (
        restored.events[0].convention.resolution.records[0].source.document
        == "Declared terms"
    )
    assert restored.events[0].convention.provenance == market.convention.provenance


def test_calendar_history_replay_drives_delivery_nomination_payment_and_pins_clones():
    from commodex.core.calendar.types import HolidayRule
    from commodex.core.calendar.versioning import CalendarVersionHistory

    def stamp(day):
        return UTCTimestamp(datetime(2027, 1, day, tzinfo=UTC))

    def definition(version, holidays=(), publication=PUB):
        return CalendarDefinition(
            "BANK.EXAMPLE",
            "Synthetic bank",
            calendar_type="banking",
            timezone="UTC",
            weekmask=WeekMask.MON_FRI,
            holiday_rules=holidays,
            session_templates=(),
            overrides=(),
            valid_from=date(2026, 1, 1),
            valid_to=None,
            version=version,
            provenance=CalendarProvenance(
                source="Synthetic bank", published_at=publication
            ),
        )

    base = CalendarVersionHistory("BANK.EXAMPLE").append_version(
        definition("1"), recorded_at=PUB
    )
    amended = base.append_version(
        definition("2", (HolidayRule("Synthetic closure", month=2, day=1),), stamp(10)),
        recorded_at=stamp(20),
    )
    supplied = {"BANK.EXAMPLE": amended}
    operations = {
        "delivery": {
            "kind": "window",
            "calendar_id": "BANK.EXAMPLE",
            "start_local": "08:00",
            "end_local": "17:00",
        },
        "nomination": {
            "kind": "deadline",
            "calendar_id": "BANK.EXAMPLE",
            "business_day_offset": -1,
            "local_clock": "12:00",
        },
        "settlement": {
            "kind": "payment",
            "calendar_id": "BANK.EXAMPLE",
            "anchor_kind": "invoice_date",
            "lag_rule": {"offset": 1},
        },
    }
    registry = PhysicalMarketRegistry(
        ReferenceLedger((record(operations=operations),)), calendar_histories=supplied
    )

    def market(registry, **query):
        return energy.get_calendar(
            registry,
            "EXAMPLE.LOCAL",
            on_date=date(2027, 1, 29),
            as_of=stamp(30),
            minimum_verification="unverified",
            **query,
        )

    public = market(registry)
    public_before_ingestion = energy.get_calendar(
        registry,
        "EXAMPLE.LOCAL",
        on_date=date(2027, 1, 29),
        as_of=stamp(15),
        knowledge="public",
        minimum_verification="unverified",
    )
    system_before_ingestion = energy.get_calendar(
        registry,
        "EXAMPLE.LOCAL",
        on_date=date(2027, 1, 29),
        as_of=stamp(15),
        knowledge="system",
        minimum_verification="unverified",
    )
    assert public_before_ingestion.get_settlement_date(
        date(2027, 1, 29)
    ).value.due_date == date(2027, 2, 2)
    assert system_before_ingestion.get_settlement_date(
        date(2027, 1, 29)
    ).value.due_date == date(2027, 2, 1)
    assert system_before_ingestion.convention.resolution.recorded_as_of == stamp(15)
    early = market(registry, recorded_as_of=stamp(15))
    late = market(registry, recorded_as_of=stamp(25))
    for resolved in (public, late):
        assert not resolved.is_delivery_day(date(2027, 2, 1))
        assert resolved.get_nomination_deadline(date(2027, 2, 2)).value == UTCTimestamp(
            datetime(2027, 1, 29, 12, tzinfo=UTC)
        )
        payment = resolved.get_settlement_date(date(2027, 1, 29))
        assert payment.value.due_date == date(2027, 2, 2)
        assert ("BANK.EXAMPLE", "2") in payment.calendar_versions
        assert (
            payment.value.recorded_as_of
            == resolved.convention.resolution.recorded_as_of
        )
    assert early.get_delivery_window(
        date(2027, 2, 1)
    ).value.interval.duration == timedelta(hours=9)
    assert early.get_nomination_deadline(date(2027, 2, 2)).value == UTCTimestamp(
        datetime(2027, 2, 1, 12, tzinfo=UTC)
    )
    assert early.get_settlement_date(date(2027, 1, 29)).value.due_date == date(
        2027, 2, 1
    )
    assert ("BANK.EXAMPLE", "1") in early.get_settlement_date(
        date(2027, 1, 29)
    ).calendar_versions
    # Both the original caller map and later immutable append operations cannot
    # change historical snapshots already owned by a registry or its clone.
    clone = registry.register(
        record(market="EXAMPLE.OTHER", record_id="SYNTHETIC.OTHER")
    )
    supplied["BANK.EXAMPLE"] = amended.append_version(
        definition(
            "3",
            (
                HolidayRule("First closure", month=2, day=1),
                HolidayRule("Second closure", month=2, day=2),
            ),
            stamp(11),
        ),
        recorded_at=stamp(22),
    )
    assert market(registry).get_settlement_date(
        date(2027, 1, 29)
    ).value.due_date == date(2027, 2, 2)
    assert market(clone).get_settlement_date(date(2027, 1, 29)).value.due_date == date(
        2027, 2, 2
    )
    updated = PhysicalMarketRegistry(registry.ledger, calendar_histories=supplied)
    assert market(updated).get_settlement_date(
        date(2027, 1, 29)
    ).value.due_date == date(2027, 2, 3)
    with pytest.raises(TypeError):
        registry.calendar_histories["BANK.EXAMPLE"] = base
    from commodex.core.calendar.serialisation import dumps, loads

    restored = loads(dumps(late.get_settlement_date(date(2027, 1, 29))))
    assert restored.recorded_as_of == stamp(25)
    assert restored.value.recorded_as_of == stamp(25)
    assert restored.value.due_date == date(2027, 2, 2)


def test_recorded_operational_calendar_requires_history_and_validates_history_scope():
    rule = record(
        operations={"delivery": {"kind": "day", "calendar_id": "BANK.EXAMPLE"}}
    )
    registry = PhysicalMarketRegistry(ReferenceLedger((rule,)))
    market = energy.get_calendar(
        registry,
        "EXAMPLE.LOCAL",
        on_date=date(2027, 1, 1),
        as_of=CUT,
        recorded_as_of=CUT,
        minimum_verification="unverified",
    )
    with pytest.raises(MissingReferenceDataError, match="calendar_histories"):
        market.is_delivery_day(date(2027, 1, 4))
    with pytest.raises(TypeError):
        PhysicalMarketRegistry(calendar_histories=None)
    with pytest.raises(TypeError):
        PhysicalMarketRegistry(calendar_histories={"BANK.EXAMPLE": object()})
    from commodex.core.calendar.versioning import CalendarVersionHistory

    with pytest.raises(ValueError, match="identity"):
        PhysicalMarketRegistry(
            calendar_histories={"BANK.OTHER": CalendarVersionHistory("BANK.EXAMPLE")}
        )
