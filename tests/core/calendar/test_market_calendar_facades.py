"""Synthetic engine fixtures; no fixture claims to represent real exchange hours."""

from dataclasses import replace
from datetime import date, time, timedelta
from hashlib import sha256

import pytest

from commodex.core.calendar import exchange_calendars as exchange
from commodex.core.calendar import market_calendars as market
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.enums import CalendarStatus, VerificationStatus
from commodex.core.calendar.exchanges.classifications import (
    ActivityType,
    AuctionEventType,
    MarketRelationship,
    MarketType,
)
from commodex.core.calendar.exchanges.registry import (
    MarketCalendarError,
    MarketRegistry,
    MissingMarketCalendarError,
    UnknownTradingPermissionError,
)
from commodex.core.calendar.exchanges.types import (
    ActivityWindow,
    AssessmentSchedule,
    CalendarAssignment,
    CommodityMarketMapping,
    GateClosureRule,
    MarketDefinition,
    ProductDefinition,
    ReferenceMetadata,
    SessionEvent,
    TradingPermissions,
)
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionOverride,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.types import CalendarProvenance, TimeInterval, UTCTimestamp

D = date(2027, 1, 4)
OLD = UTCTimestamp.from_iso("2026-01-01T00:00:00Z")
NEW = UTCTimestamp.from_iso("2026-06-01T00:00:00Z")
LATER = UTCTimestamp.from_iso("2026-07-01T00:00:00Z")


def at(day, hour, minute=0):
    return UTCTimestamp.from_iso(f"{day.isoformat()}T{hour:02}:{minute:02}:00Z")


def metadata(**changes):
    return replace(
        ReferenceMetadata(
            "SYNTHETIC.TEST",
            source_url="https://example.invalid/synthetic",
            source_content_hash="a" * 64,
            published_at=OLD,
            recorded_at=OLD,
            effective_from=date(2027, 1, 1),
            coverage_start=date(2027, 1, 1),
            coverage_end=date(2028, 1, 1),
            verification_status=VerificationStatus.SYNTHETIC,
            projection_status=CalendarStatus.CONFIRMED,
        ),
        **changes,
    )


def provenance(publication=OLD):
    return CalendarProvenance(
        "Synthetic engine fixture",
        published_at=publication,
        status=CalendarStatus.CONFIRMED,
        verification_status=VerificationStatus.SYNTHETIC,
    )


def registry(template=None):
    state = MarketRegistry()
    m = metadata()
    state.register_many(
        (
            MarketDefinition(
                "MARKET.TEST",
                "Synthetic exchange",
                MarketType.FUTURES_EXCHANGE,
                m,
                exchange_id="EXCHANGE.TEST",
            ),
            MarketDefinition(
                "VENUE.TEST",
                "Synthetic execution venue",
                MarketType.ELECTRONIC_VENUE,
                m,
                exchange_id="EXCHANGE.TEST",
                venue_id="VENUE.TEST",
            ),
            ProductDefinition(
                "PRODUCT.TEST",
                "TST",
                "MARKET.TEST",
                "EXCHANGE.TEST",
                "VENUE.TEST",
                m,
                product_group_id="GROUP.TEST",
            ),
            CalendarAssignment(
                "ASSIGN.TEST", "product", "PRODUCT.TEST", "TRADING.TEST", m
            ),
        )
    )
    template = (
        SessionTemplate("synthetic_regular", time(9), time(17))
        if template is None
        else template
    )
    state.register_calendar(
        SessionCalendar(
            "TRADING.TEST",
            "UTC",
            (SessionSchedule((template,), provenance=provenance()),),
        ),
        version="1",
        published_at=OLD,
    )
    return state


def handle(state):
    return exchange.get_product_calendar(
        "TST", registry=state, exchange="TEST", venue="VENUE.TEST", strict=False
    )


def test_discovery_is_complete_as_candidates_and_does_not_fabricate_schedules():
    rows = market.list_markets()
    assert len(rows) == 159
    assert {row.region for row in rows} >= {
        "North America",
        "Europe",
        "Asia",
        "Middle East",
        "South America",
        "Africa",
        "Oceania",
    }
    assert all(
        row.metadata.verification_status == VerificationStatus.UNVERIFIED
        for row in rows
    )
    assert all(row.operating_mic is None and row.segment_mic is None for row in rows)
    with pytest.raises(MissingMarketCalendarError):
        exchange.get_product_calendar("CL", exchange="NYMEX", venue="GLOBEX")


def test_product_sessions_preserve_permissions_versions_and_independent_activities():
    state = registry()
    state.register_many(
        (
            ActivityWindow(
                "clearing",
                ActivityType.CLEARING,
                at(D, 16),
                at(D, 18),
                "VENUE.TEST",
                "PRODUCT.TEST",
                CalendarStatus.CONFIRMED,
                provenance(),
            ),
            SessionEvent(
                "publication",
                "price_publication",
                at(D, 17),
                "VENUE.TEST",
                "PRODUCT.TEST",
                CalendarStatus.CONFIRMED,
                provenance(),
            ),
        )
    )
    calendar = handle(state)
    session = exchange.get_trading_session(calendar, D, as_of=OLD)
    assert session.product_id == "PRODUCT.TEST" and session.calendar_version == "1"
    assert session.intervals[0].permissions.trade_execution is True
    assert session.intervals[0].permissions.order_modification is None
    assert len(session.activity_windows) == 1 and len(session.events) == 1
    assert exchange.get_clearing_windows(calendar, D, as_of=OLD)[0].end == at(D, 18)
    assert exchange.is_trading_scheduled(calendar, at(D, 10), as_of=OLD)
    assert not exchange.is_trading_scheduled(calendar, at(D, 8), as_of=OLD)
    with pytest.raises(UnknownTradingPermissionError):
        exchange.get_trading_intervals(
            calendar,
            D,
            D + timedelta(days=1),
            permission="order_modification",
            as_of=OLD,
        )
    schedule = exchange.get_trading_schedule(
        calendar, D, D + timedelta(days=7), as_of=OLD
    )
    assert len(schedule.sessions) == 5 and len(schedule.closed_dates) == 2
    assert exchange.next_scheduled_open(
        calendar, at(D, 8), as_of=OLD, max_search_days=2
    ) == at(D, 9)
    assert exchange.get_trading_intervals(
        calendar, at(D, 10), at(D, 11), as_of=OLD
    ).intervals == (TimeInterval(at(D, 10), at(D, 11)),)


def test_missing_product_mapping_never_falls_back_to_an_exchange_calendar():
    state = registry()
    state.register(
        ProductDefinition(
            "PRODUCT.UNMAPPED",
            "NONE",
            "MARKET.TEST",
            "EXCHANGE.TEST",
            "VENUE.TEST",
            metadata(),
        )
    )
    state.register(
        CalendarAssignment(
            "ASSIGN.EXCHANGE", "exchange", "EXCHANGE.TEST", "TRADING.TEST", metadata()
        )
    )
    calendar = exchange.get_product_calendar("NONE", registry=state, strict=False)
    with pytest.raises(MissingMarketCalendarError, match="dedicated"):
        exchange.get_trading_session(calendar, D, as_of=OLD)
    state.register(
        ProductDefinition(
            "PRODUCT.INHERITED",
            "INHERIT",
            "MARKET.TEST",
            "EXCHANGE.TEST",
            "VENUE.TEST",
            metadata(),
            inherit_calendar_from=("exchange", "EXCHANGE.TEST"),
        )
    )
    assert (
        exchange.get_trading_session(
            exchange.get_product_calendar("INHERIT", registry=state, strict=False),
            D,
            as_of=OLD,
        ).calendar_id
        == "TRADING.TEST"
    )


def test_permission_amendments_preserve_unknown_instead_of_defaulting_to_false():
    state = registry()
    state.register(
        CalendarAssignment(
            "ASSIGN.PERMISSIONS",
            "product",
            "PRODUCT.TEST",
            None,
            metadata(published_at=NEW, recorded_at=NEW),
            permission_overrides={"continuous": TradingPermissions(order_entry=True)},
        )
    )
    calendar = handle(state)
    assert (
        exchange.get_scheduled_permissions(
            calendar, at(D, 10), as_of=OLD
        ).trade_execution
        is True
    )
    assert (
        exchange.get_scheduled_permissions(
            calendar, at(D, 10), as_of=NEW
        ).trade_execution
        is None
    )
    with pytest.raises(UnknownTradingPermissionError):
        exchange.is_trading_scheduled(calendar, at(D, 10), as_of=NEW)


def test_announced_closure_and_explicitly_authorised_reopening_are_point_in_time():
    state = registry()
    closure = SessionOverride(
        "TRADING.TEST", D, closed=True, provenance=provenance(NEW)
    )
    state.register(
        CalendarAssignment(
            "ASSIGN.CLOSURE",
            "exchange",
            "EXCHANGE.TEST",
            None,
            metadata(published_at=NEW, recorded_at=NEW),
            overrides=(closure,),
        )
    )
    calendar = handle(state)
    assert exchange.get_trading_session(calendar, D, as_of=OLD) is not None
    assert exchange.get_trading_session(calendar, D, as_of=NEW) is None
    opening = SessionOverride(
        "TRADING.TEST", D, reopen=True, provenance=provenance(NEW)
    )
    state.register(
        CalendarAssignment(
            "ASSIGN.REOPEN",
            "product",
            "PRODUCT.TEST",
            None,
            metadata(published_at=NEW, recorded_at=NEW),
            overrides=(opening,),
        )
    )
    with pytest.raises(MarketCalendarError, match="authorisation"):
        exchange.get_trading_session(handle(state), D, as_of=NEW)
    state.register(
        CalendarAssignment(
            "ASSIGN.REOPEN",
            "product",
            "PRODUCT.TEST",
            None,
            metadata(published_at=LATER, recorded_at=LATER, calendar_version="2"),
            overrides=(replace(opening, provenance=provenance(LATER)),),
            authorize_reopening=True,
        )
    )
    assert exchange.get_trading_session(handle(state), D, as_of=LATER) is not None
    # Handles retain an immutable registry snapshot; later registration does not leak in.
    assert exchange.get_trading_session(calendar, D, as_of=LATER) is None


def test_historical_product_transfer_and_native_code_change_do_not_resurrect_old_mappings():
    state = registry()
    original = state.snapshot().products[0]
    state.register(
        MarketDefinition(
            "VENUE.SECOND",
            "Second synthetic venue",
            MarketType.ELECTRONIC_VENUE,
            metadata(published_at=NEW, recorded_at=NEW),
            exchange_id="EXCHANGE.TEST",
            venue_id="VENUE.SECOND",
        )
    )
    state.register(
        replace(
            original,
            native_code="NEWCODE",
            venue_id="VENUE.SECOND",
            metadata=metadata(published_at=NEW, recorded_at=NEW, calendar_version="2"),
        )
    )
    calendar = exchange.get_product_calendar(
        "PRODUCT.TEST", registry=state, strict=False
    )
    assert exchange.get_trading_session(calendar, D, as_of=OLD).venue_id == "VENUE.TEST"
    assert (
        exchange.get_trading_session(calendar, D, as_of=NEW).venue_id == "VENUE.SECOND"
    )
    with pytest.raises(MissingMarketCalendarError):
        exchange.get_trading_session(handle(state), D, as_of=NEW)


def test_overnight_sunday_hours_belong_to_monday_trade_date():
    state = registry(
        SessionTemplate("overnight", time(22), time(17), open_day_offset=-1)
    )
    calendar = handle(state)
    assert (
        exchange.get_trade_date(calendar, at(D - timedelta(days=1), 23), as_of=OLD) == D
    )
    assert exchange.get_trade_dates(calendar, D, D + timedelta(days=1), as_of=OLD) == (
        D,
    )


def test_previous_business_day_opening_uses_an_explicit_historical_anchor_calendar():
    from commodex.core.calendar.exchanges.session_templates import (
        RelativeSessionTemplate,
    )

    state = registry()
    state.register_calendar(
        BusinessDayCalendar(),
        calendar_id="BUSINESS.ANCHOR",
        version="1",
        published_at=OLD,
    )
    record = RelativeSessionTemplate(
        "TEMPLATE.PREVIOUS_BUSINESS",
        SessionTemplate("relative", time(22), time(17), open_day_offset=-1),
        metadata(),
        open_anchor="business_day",
        open_lag=-1,
        anchor_calendar_id="BUSINESS.ANCHOR",
        anchor_calendar_version="1",
    )
    state.register_many(
        (
            record,
            CalendarAssignment(
                "ASSIGN.RELATIVE",
                "product",
                "PRODUCT.TEST",
                None,
                metadata(),
                relative_template_ids=(record.template_id,),
                priority=5,
            ),
        )
    )
    session = exchange.get_trading_session(handle(state), D, as_of=OLD)
    assert session.intervals[0].start == at(D - timedelta(days=3), 22)
    trace = exchange.explain_schedule(handle(state), D, as_of=OLD).trace
    assert any(
        item.get("anchor_calendar_versions") == (("BUSINESS.ANCHOR", "1"),)
        for item in trace
    )


def test_strict_mode_rejects_synthetic_unverified_and_unknown_reference_data():
    state = registry()
    calendar = exchange.get_product_calendar("TST", registry=state)
    with pytest.raises(MissingMarketCalendarError, match="as_of"):
        exchange.get_trading_session(calendar, D)
    with pytest.raises(MissingMarketCalendarError, match="verified"):
        exchange.get_trading_session(calendar, D, as_of=OLD)
    assert TradingPermissions().trade_execution is None
    with pytest.raises(TypeError):
        TradingPermissions(trade_execution=1)


def test_physical_and_measurement_identities_cannot_become_invented_listings():
    state = registry()
    state.classify_unit("troy_ounce", "measurement_unit")
    state.classify_unit("ENERGY.CRUDE.TEST", "commodity")
    state.register(
        CommodityMarketMapping(
            "MAP.TEST",
            "ENERGY.CRUDE.TEST",
            "crude_oil",
            "MARKET.TEST",
            MarketRelationship.PROXY_HEDGE,
            MarketType.FUTURES_EXCHANGE,
            provenance(),
            metadata=metadata(),
        )
    )
    assert (
        market.get_markets_for_commodity("ENERGY.CRUDE.TEST", registry=state)[
            0
        ].relationship
        == MarketRelationship.PROXY_HEDGE
    )
    coverage = market.get_commodity_calendar_coverage(
        ("troy_ounce", "ENERGY.CRUDE.TEST"), registry=state
    )
    assert (
        coverage["nontradable"] == ("troy_ounce",)
        and not coverage["complete_and_verified"]
    )
    with pytest.raises(ValueError):
        CommodityMarketMapping(
            "MAP.UNIT",
            "UNIT.TROY_OUNCE",
            "unit",
            "MARKET.TEST",
            MarketRelationship.NOT_INDEPENDENTLY_TRADABLE,
            None,
            provenance(),
        )


def test_registration_is_atomic_and_schema_does_not_permit_duplicate_records():
    state = registry()
    before = state.snapshot()
    new = ProductDefinition(
        "PRODUCT.NEW", "NEW", "MARKET.TEST", "EXCHANGE.TEST", "VENUE.TEST", metadata()
    )
    with pytest.raises(MarketCalendarError):
        state.register_many((new, before.products[0]))
    assert state.snapshot() is before
    from commodex.core.calendar.serialisation import dumps, loads

    restored = loads(dumps(before))
    assert (
        restored.products == before.products
        and restored.calendars.registry_hash() == before.calendars.registry_hash()
    )
    from commodex.core.calendar.exchanges.registry import (
        export_market_registry,
        load_market_registry,
    )

    assert (
        load_market_registry(export_market_registry(state)).snapshot().products
        == before.products
    )


def test_assessment_publication_uses_a_declared_rule_without_loading_prices():
    from commodex.core.calendar.benchmark_calendars import assessment_schedules as a
    from commodex.core.calendar.date_rules import CutoffTimeRule

    state = registry()
    state.register_calendar(
        BusinessDayCalendar(), calendar_id="PRICING.TEST", version="1", published_at=OLD
    )
    item = AssessmentSchedule(
        "ASSESS.TEST",
        "PROVIDER.TEST",
        "BENCHMARK.TEST",
        "ENERGY.CRUDE.TEST",
        "UTC",
        "PRICING.TEST",
        (TimeInterval(at(D, 15), at(D, 16)),),
        CutoffTimeRule(time(17), timezone="UTC"),
        None,
        date(2027, 1, 1),
        None,
        provenance(),
        metadata(),
    )
    state.register(item)
    assert (
        a.get_assessment_windows(
            "ASSESS.TEST", registry=state, on_date=D, as_of=OLD, strict=False
        )
        == item.observation_windows
    )
    assert a.get_publication_timestamps(
        "ASSESS.TEST", D, D + timedelta(days=1), registry=state, as_of=OLD, strict=False
    ) == (at(D, 17),)
    assert a.get_missing_assessments(
        "ASSESS.TEST",
        D,
        D + timedelta(days=2),
        (D,),
        registry=state,
        as_of=OLD,
        strict=False,
    ) == (D + timedelta(days=1),)


def test_auction_and_delivery_relative_gates_are_shared_exact_primitives():
    from commodex.core.calendar.exchanges.auction_schedules import (
        get_auction_events,
        validate_auction_sequence,
    )

    state = registry()
    events = (
        SessionEvent(
            "open",
            AuctionEventType.BIDDING_OPEN,
            at(D, 9),
            "VENUE.TEST",
            "PRODUCT.TEST",
            CalendarStatus.CONFIRMED,
            provenance(),
        ),
        SessionEvent(
            "close",
            AuctionEventType.BIDDING_CLOSE,
            at(D, 10),
            "VENUE.TEST",
            "PRODUCT.TEST",
            CalendarStatus.CONFIRMED,
            provenance(),
        ),
    )
    state.register_many(events)
    assert validate_auction_sequence(events)
    assert (
        get_auction_events(
            "VENUE.TEST", at(D, 8), at(D, 11), registry=state, as_of=OLD, strict=False
        )
        == events
    )
    state.register(
        GateClosureRule(
            "GATE.TEST",
            "MARKET.TEST",
            "PRODUCT.TEST",
            "AREA.TEST",
            timedelta(minutes=15),
            "intraday",
            timedelta(hours=1),
            metadata(),
        )
    )
    result = market.get_gate_closure_schedule(
        "MARKET.TEST",
        "PRODUCT.TEST",
        at(D, 16),
        market_area="AREA.TEST",
        resolution=timedelta(minutes=15),
        mechanism="intraday",
        registry=state,
        as_of=OLD,
        strict=False,
    )
    assert result.gate_closure == at(D, 15)


def test_rescheduled_auction_events_are_selected_before_time_window_filtering():
    from commodex.core.calendar.exchanges.auction_schedules import get_auction_events

    state = registry()
    old = SessionEvent(
        "rescheduled",
        AuctionEventType.BIDDING_OPEN,
        at(D, 9),
        "VENUE.TEST",
        "PRODUCT.TEST",
        CalendarStatus.CONFIRMED,
        provenance(),
    )
    revised = replace(old, timestamp=at(D, 12), provenance=provenance(NEW))
    state.register_many((old, revised))
    assert get_auction_events(
        "VENUE.TEST", at(D, 8), at(D, 10), registry=state, as_of=OLD, strict=False
    ) == (old,)
    assert (
        get_auction_events(
            "VENUE.TEST", at(D, 8), at(D, 10), registry=state, as_of=NEW, strict=False
        )
        == ()
    )
    assert get_auction_events(
        "VENUE.TEST", at(D, 11), at(D, 13), registry=state, as_of=NEW, strict=False
    ) == (revised,)


def test_mic_import_requires_official_attribution_and_retains_source_checksum():
    from commodex.core.calendar.exchanges.identifiers import import_mic_catalogue

    csv = "MIC,OPERATING MIC,OPRT/SGMT,MARKET NAME-INSTITUTION DESCRIPTION,STATUS,ISO COUNTRY CODE (ISO 3166)\nXAAA,XAAA,OPRT,Synthetic test venue,ACTIVE,GB\n"
    # Synthetic row exercises schema checks; no real ISO identifier is asserted.
    meta = metadata(
        source_url="https://www.iso20022.org/market-identifier-codes",
        source_content_hash=None,
    )
    records = import_mic_catalogue(csv, metadata=meta)
    assert records[0].metadata.source_content_hash == sha256(csv.encode()).hexdigest()
    assert records[0].metadata.verification_status == VerificationStatus.SYNTHETIC
    with pytest.raises(ValueError):
        import_mic_catalogue(
            csv, metadata=replace(meta, source_url="https://example.invalid")
        )
    with pytest.raises(ValueError):
        import_mic_catalogue(csv, metadata=replace(meta, source_content_hash="0" * 64))


def test_environmental_universe_references_exact_units_snapshot_identifiers():
    from commodex.core.calendar.environmental_markets import (
        list_environmental_instruments,
    )

    rows = list_environmental_instruments()
    assert len(rows) == 30 and "RIN_D3" in rows and "TIGR" not in rows


def test_package_exports_facades_without_importing_optional_market_backends():
    from commodex.core.calendar import (
        get_markets_for_commodity,
        get_product_calendar,
        get_trading_schedule,
    )

    assert get_product_calendar is exchange.get_product_calendar
    assert get_trading_schedule is exchange.get_trading_schedule
    assert get_markets_for_commodity("UNREGISTERED.COMMODITY") == ()


def test_packaged_catalogue_integrity_does_not_claim_independent_schedule_verification():
    from commodex.core.calendar.exchanges.validation import validate_reference_data

    result = validate_reference_data()
    assert result["files_checked"] >= 36 and result["integrity_valid"]
    assert result["independent_schedule_verification"] is False
