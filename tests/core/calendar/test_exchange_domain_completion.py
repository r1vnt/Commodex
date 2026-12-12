"""Domain routing and contractual windows through the public shared engines.

All registry rows here are synthetic; a real venue name supplies no authority.
"""

import importlib
from dataclasses import replace
from datetime import date, time, timedelta

import pytest

from commodex.core.calendar import sessions
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.exceptions import (
    ConflictingOverrideError,
    HistoricalDataUnavailableError,
)
from commodex.core.calendar.exchanges.classifications import MarketType
from commodex.core.calendar.exchanges.delivery_relative_sessions import (
    DeliveryRelativeSessionRule,
    generate_delivery_relative_sessions,
    resolve_delivery_relative_session,
)
from commodex.core.calendar.exchanges.product_groups import ProductGroupRegistry
from commodex.core.calendar.exchanges.registry import (
    MarketRegistry,
    MissingMarketCalendarError,
)
from commodex.core.calendar.exchanges.types import (
    CalendarAssignment,
    MarketDefinition,
    ProductDefinition,
    ReferenceMetadata,
)
from commodex.core.calendar.reference import (
    ReferenceLedger,
    ReferenceRecord,
    ReferenceSource,
)
from commodex.core.calendar.serialisation import dumps, loads
from commodex.core.calendar.types import CalendarProvenance, TimeInterval, UTCTimestamp


def ts(value):
    return UTCTimestamp.from_iso(value)


KNOWN = ts("2026-12-01T00:00:00Z")
LATER = ts("2026-12-15T00:00:00Z")
DAY = date(2027, 1, 4)


def meta(**changes):
    return replace(
        ReferenceMetadata(
            "SYNTHETIC.DOMAIN",
            published_at=KNOWN,
            recorded_at=KNOWN,
            effective_from=date(2026, 1, 1),
            projection_status="confirmed",
            verification_status="synthetic",
        ),
        **changes,
    )


def market_registry():
    result = MarketRegistry()
    result.register_many(
        tuple(
            MarketDefinition(
                "MARKET." + name,
                "Synthetic " + name,
                MarketType.FUTURES_EXCHANGE,
                meta(),
                exchange_id="EXCHANGE." + name,
            )
            for name in ("CME", "NYMEX", "ICE_FUTURES_EUROPE")
        )
    )
    result.register(
        ProductDefinition(
            "PRODUCT.SYNTH",
            "TST",
            "MARKET.NYMEX",
            "EXCHANGE.NYMEX",
            "VENUE.TEST",
            meta(),
        )
    )
    result.register_many(
        (
            CalendarAssignment(
                "ASSIGN.TRADE", "product", "PRODUCT.SYNTH", "TRADE.TEST", meta()
            ),
            CalendarAssignment(
                "ASSIGN.PAY",
                "product",
                "PRODUCT.SYNTH",
                "PAY.TEST",
                meta(),
                activity="settlement",
            ),
        )
    )
    source = CalendarProvenance(
        "Synthetic session", published_at=KNOWN, status="confirmed"
    )
    result.register_calendar(
        sessions.SessionCalendar(
            "TRADE.TEST",
            "UTC",
            (
                sessions.SessionSchedule(
                    (sessions.SessionTemplate("regular", time(9), time(17)),),
                    provenance=source,
                ),
            ),
        ),
        version="1",
        published_at=KNOWN,
    )
    result.register_calendar(
        BusinessDayCalendar(), calendar_id="PAY.TEST", version="1", published_at=KNOWN
    )
    return result


@pytest.mark.parametrize("family", ["cme", "ice", "lme", "b3", "sgx", "shfe"])
def test_family_facades_discover_but_do_not_invent_product_schedules(family):
    module = importlib.import_module("commodex.core.calendar.exchanges." + family)
    assert module.list_exchanges()
    empty = MarketRegistry()
    assert module.list_products(registry=empty) == ()
    with pytest.raises(MissingMarketCalendarError):
        module.get_product_calendar("UNKNOWN", registry=empty)


@pytest.mark.parametrize(
    ("module", "region"),
    [
        ("africa", "Africa"),
        ("asia", "Asia"),
        ("europe", "Europe"),
        ("middle_east", "Middle East"),
        ("north_america", "North America"),
        ("oceania", "Oceania"),
        ("south_america", "South America"),
    ],
)
def test_regional_discovery_keeps_regional_identity(module, region):
    rows = importlib.import_module(
        "commodex.core.calendar.exchanges." + module
    ).list_exchanges()
    assert rows and all(row.region == region for row in rows)


def test_family_session_activity_and_historical_transfer_use_effective_product():
    from commodex.core.calendar.exchanges import cme, ice

    registry = market_registry()
    assert cme.get_session(
        "TST", DAY, registry=registry, as_of=KNOWN, strict=False
    ).intervals[0].start == ts("2027-01-04T09:00:00Z")
    assert cme.get_activity_calendar(
        "TST", DAY, activity="settlement", registry=registry, as_of=KNOWN, strict=False
    )
    with pytest.raises(MissingMarketCalendarError):
        cme.get_session("TST", DAY, registry=registry, as_of=KNOWN)
    original = registry.snapshot().products[0]
    pinned = cme.get_product_calendar(
        "TST", registry=registry, as_of=KNOWN, strict=False
    )
    registry.register(
        replace(
            original,
            native_code="NEW",
            market_id="MARKET.ICE_FUTURES_EUROPE",
            exchange_id="EXCHANGE.ICE_FUTURES_EUROPE",
            metadata=meta(calendar_version="2", published_at=LATER, recorded_at=LATER),
        )
    )
    assert pinned.session_for_date(DAY) is not None
    for value in ("TST", "PRODUCT.SYNTH"):
        with pytest.raises(MissingMarketCalendarError):
            cme.get_session(value, DAY, registry=registry, as_of=LATER, strict=False)
        with pytest.raises(MissingMarketCalendarError):
            cme.get_activity_calendar(
                value,
                DAY,
                activity="settlement",
                registry=registry,
                as_of=LATER,
                strict=False,
            )
    assert (
        ice.get_session("NEW", DAY, registry=registry, as_of=LATER, strict=False)
        is not None
    )
    assert loads(dumps(pinned)).session_for_date(DAY) == pinned.session_for_date(DAY)


def group_record(entity, payload, **changes):
    row = {
        "record_id": entity,
        "entity_id": entity,
        "category": "group",
        "version": "1",
        "version_basis": "calendar_date",
        "valid_from": date(2026, 1, 1),
        "valid_to": None,
        "published_at": KNOWN,
        "recorded_at": KNOWN,
        "source": ReferenceSource("SYNTHETIC", "Example", "Explicit hierarchy fixture"),
        "payload": payload,
        "confirmation_status": "confirmed",
        "verification_status": "unverified",
    }
    return ReferenceRecord(**(row | changes))


def test_hierarchy_precedence_immutable_records_and_both_information_cutoffs():
    exchange = group_record(
        "EXCHANGE", {"defaults": {"trading_calendar": "E", "contract_cycle": "CYCLE"}}
    )
    parent = group_record(
        "PARENT",
        {
            "name": "Parent",
            "defaults": {"trading_calendar": "G", "session_template": "TEMPLATE"},
        },
    )
    child = group_record(
        "CHILD",
        {"name": "Child", "parent_id": "PARENT", "defaults": {"expiry_rule": "EXPIRY"}},
    )
    product = group_record(
        "PRODUCT",
        {"group_id": "CHILD", "defaults": {"trading_calendar": "PRODUCT.CAL"}},
    )
    contract = group_record(
        "CONTRACT",
        {"defaults": {"settlement_calendar": "PAY", "delivery_convention": "GAS"}},
    )
    registry = ProductGroupRegistry().register(
        exchange, parent, child, product, contract
    )
    query = {
        "on_date": DAY,
        "as_of": LATER,
        "exchange_id": "EXCHANGE",
        "contract_id": "CONTRACT",
    }
    defaults = registry.resolve_defaults("PRODUCT", **query)
    assert dict(defaults.values) == {
        "trading_calendar": "PRODUCT.CAL",
        "contract_cycle": "CYCLE",
        "session_template": "TEMPLATE",
        "expiry_rule": "EXPIRY",
        "settlement_calendar": "PAY",
        "delivery_convention": "GAS",
    }
    for activity, value in defaults.values.items():
        assert getattr(registry, "resolve_" + activity)("PRODUCT", **query) == value
    assert registry.get_group("CHILD", DAY, as_of=LATER).parent_id == "PARENT"
    assert loads(dumps(registry)).resolve_defaults("PRODUCT", **query) == defaults
    amendment = replace(
        product,
        record_id="REVISED",
        version="2",
        published_at=LATER,
        recorded_at=ts("2027-02-01T00:00:00Z"),
        supersedes=("PRODUCT",),
        payload={"defaults": {"trading_calendar": "REVISED"}},
    )
    revised = registry.register(amendment)
    assert revised.resolve_trading_calendar("PRODUCT", DAY, as_of=LATER) == "REVISED"
    assert (
        revised.resolve_trading_calendar(
            "PRODUCT", DAY, as_of=LATER, knowledge="system"
        )
        == "PRODUCT.CAL"
    )
    assert (
        registry.resolve_trading_calendar("PRODUCT", DAY, as_of=LATER) == "PRODUCT.CAL"
    )
    with pytest.raises(TypeError):
        defaults.values["expiry_rule"] = "MUTATED"


def test_hierarchy_rejects_cycles_conflicts_and_missing_conventions():
    product = group_record("PRODUCT", {"group_id": "A"})
    a = group_record("A", {"name": "A", "parent_id": "B"})
    b = group_record("B", {"name": "B", "parent_id": "A"})
    with pytest.raises(ConflictingOverrideError):
        ProductGroupRegistry(ReferenceLedger((product, a, b))).resolve_defaults(
            "PRODUCT", DAY, as_of=LATER
        )
    empty = ProductGroupRegistry().register(group_record("PRODUCT", {}))
    with pytest.raises(HistoricalDataUnavailableError):
        empty.resolve_expiry_rule("PRODUCT", DAY, as_of=LATER)
    with pytest.raises(ValueError):
        empty.resolve("unknown", "PRODUCT", DAY, as_of=LATER)
    invalid = ProductGroupRegistry().register(
        group_record("BAD", {"defaults": {"unknown": "CAL"}})
    )
    with pytest.raises(ValueError):
        invalid.resolve_defaults("BAD", DAY, as_of=LATER)


def relative_rule(**changes):
    return DeliveryRelativeSessionRule(
        **(
            {
                "rule_id": "SYNTHETIC.WINDOW",
                "open_anchor": "delivery_start",
                "close_anchor": "delivery_start",
                "metadata": meta(),
                "timezone": "Europe/London",
                "open_offset": timedelta(days=-1),
            }
            | changes
        )
    )


def test_relative_windows_distinguish_elapsed_and_local_days_at_dst_and_preserve_audit():
    anchor = ts("2027-03-28T07:00:00Z")
    anchors = {"delivery_start": anchor}
    elapsed = resolve_delivery_relative_session(
        relative_rule(), anchors, as_of=LATER, strict=False
    )
    civil = resolve_delivery_relative_session(
        relative_rule(offset_basis="calendar_days", open_offset=-1, close_offset=0),
        anchors,
        as_of=LATER,
        strict=False,
    )
    assert elapsed.interval.end - elapsed.interval.start == timedelta(hours=24)
    assert civil.interval.end - civil.interval.start == timedelta(hours=23)
    schedule = generate_delivery_relative_sessions(
        (relative_rule(),), anchors, as_of=LATER, strict=False
    )
    assert loads(dumps(schedule)) == schedule
    late_ingestion = replace(
        relative_rule(), metadata=meta(recorded_at=ts("2027-04-01T00:00:00Z"))
    )
    assert (
        resolve_delivery_relative_session(
            late_ingestion, anchors, as_of=LATER, strict=False
        ).as_of
        == LATER
    )
    with pytest.raises(MissingMarketCalendarError):
        resolve_delivery_relative_session(
            late_ingestion, anchors, as_of=LATER, recorded_as_of=LATER, strict=False
        )


def test_business_offsets_and_delivery_period_offsets_use_explicit_coverage():
    anchor = ts("2027-02-26T14:30:00Z")
    rule = relative_rule(
        offset_basis="business_days",
        calendar_id="EXAMPLE",
        open_offset=-2,
        close_offset=0,
    )
    result = resolve_delivery_relative_session(
        rule,
        {"delivery_start": anchor},
        as_of=LATER,
        strict=False,
        calendars={"EXAMPLE": BusinessDayCalendar()},
        unknown_publication="include_unpublished",
    )
    assert result.interval.start == ts("2027-02-24T14:30:00Z")
    assert result.warnings
    period1 = TimeInterval(ts("2027-01-01T00:00:00Z"), ts("2027-01-02T00:00:00Z"))
    period2 = TimeInterval(period1.end, ts("2027-01-03T00:00:00Z"))
    rule = relative_rule(
        offset_basis="delivery_periods", open_offset=-1, close_offset=0
    )
    result = resolve_delivery_relative_session(
        rule,
        {"delivery_start": period2.start},
        as_of=LATER,
        strict=False,
        delivery_periods=(period1, period2),
    )
    assert result.interval.to_time_interval() == period1
    with pytest.raises(HistoricalDataUnavailableError):
        resolve_delivery_relative_session(
            rule,
            {"delivery_start": period1.start},
            as_of=LATER,
            strict=False,
            delivery_periods=(period1,),
        )
    with pytest.raises(HistoricalDataUnavailableError):
        resolve_delivery_relative_session(
            relative_rule(), {}, as_of=LATER, strict=False
        )
    with pytest.raises(ValueError):
        resolve_delivery_relative_session(
            rule,
            {"delivery_start": period1.start},
            as_of=LATER,
            strict=False,
            delivery_periods=(period2, period1),
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"rule_id": ""},
        {"open_anchor": "unknown"},
        {"metadata": None},
        {"offset_basis": "bad"},
        {"open_offset": 3},
        {"offset_basis": "calendar_days", "open_offset": True, "close_offset": 0},
        {"offset_basis": "business_days", "open_offset": 0, "close_offset": 1},
        {"timezone": "No/Such_Zone"},
    ],
)
def test_relative_rule_validation_rejects_invalid_contracts(changes):
    with pytest.raises((ValueError, TypeError, KeyError)):
        relative_rule(**changes)
