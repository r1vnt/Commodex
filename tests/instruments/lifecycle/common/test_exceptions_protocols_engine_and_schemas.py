"""Tests for Sections 26, 27, 28, and 29 — Exceptions, protocols, schemas, public API, and Core layering."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.types import UTCTimestamp, YearMonth
from commodex.core.conventions.exceptions import CommodexError
from commodex.core.conventions.settlement.types import CashObligation
from commodex.instruments.lifecycle import (
    ALL_LIFECYCLE_EXCEPTIONS,
    ALL_LIFECYCLE_PROTOCOLS,
    CalendarLifecycleState,
    CircularEventDependencyError,
    DuplicateLifecycleEventError,
    InMemoryLifecycleAdapter,
    InstrumentLifecycle,
    InvalidEventSequenceError,
    InvalidLifecycleEventError,
    InvalidStateTransitionError,
    JsonLifecycleAdapter,
    LifecycleContext,
    LifecycleDependencyError,
    LifecycleEngine,
    LifecycleError,
    LifecycleEvent,
    LifecycleEventError,
    LifecycleEventProviderProtocol,
    LifecycleEventStatus,
    LifecycleEventType,
    LifecycleHistoryProviderProtocol,
    LifecycleProfileProtocol,
    LifecycleProtocol,
    LifecycleProviderProtocol,
    LifecycleRegistry,
    LifecycleResolver,
    LifecycleResolverProtocol,
    LifecycleSchedule,
    LifecycleScheduleProtocol,
    LifecycleSerialiser,
    LifecycleSerialiserProtocol,
    LifecycleSnapshot,
    LifecycleSnapshotProtocol,
    LifecycleState,
    LifecycleStateProtocol,
    LifecycleTransitionError,
    LifecycleValidator,
    LifecycleValidatorProtocol,
    LifecycleVersion,
    TransitionGuardError,
    UnknownLifecycleEventError,
    UnsatisfiedEventDependencyError,
    VersionedLifecycleRecord,
    canonicalise,
    content_hash,
    from_bytes,
    from_json,
    resolve_version_as_of,
    to_bytes,
    to_json,
)
from commodex.instruments.lifecycle.profiles import FUTURES_LIFECYCLE_PROFILE
from commodex.instruments.lifecycle.schedules.anchors import (
    AnchorValues,
    EventAnchorRule,
    OffsetUnit,
    ScheduleAnchorType,
)
from commodex.instruments.specifications.base import ProductSpecification
from commodex.instruments.specifications.enums import CommoditySector, InstrumentType, MarketType


def test_section_26_1_exception_hierarchy() -> None:
    """Verify every Section 26.1 exception inherits from LifecycleError and CommodexError."""
    assert len(ALL_LIFECYCLE_EXCEPTIONS) == 31
    for exc_cls in ALL_LIFECYCLE_EXCEPTIONS:
        assert issubclass(exc_cls, LifecycleError)
        assert issubclass(exc_cls, CommodexError)

    assert issubclass(DuplicateLifecycleEventError, LifecycleEventError)
    assert issubclass(InvalidLifecycleEventError, LifecycleEventError)
    assert issubclass(UnknownLifecycleEventError, LifecycleEventError)
    assert issubclass(InvalidEventSequenceError, LifecycleEventError)
    assert issubclass(UnsatisfiedEventDependencyError, LifecycleDependencyError)
    assert issubclass(CircularEventDependencyError, LifecycleDependencyError)
    assert issubclass(InvalidStateTransitionError, LifecycleTransitionError)
    assert issubclass(TransitionGuardError, LifecycleTransitionError)

    err = DuplicateLifecycleEventError("dup", instrument_id="INST.1", event_id="EV.1")
    assert err.instrument_id == "INST.1"
    assert err.event_id == "EV.1"


def test_section_26_2_structural_protocols() -> None:
    """Verify all 21 Section 26.2 structural protocols are exported and runtime-checkable."""
    assert len(ALL_LIFECYCLE_PROTOCOLS) == 21
    ev = LifecycleEvent(
        event_id="EV.1",
        instrument_id="SYNTH.1",
        event_type=LifecycleEventType.EXPIRY,
        status=LifecycleEventStatus.SCHEDULED,
        scheduled_at=date(2027, 6, 30),
    )
    lc = InstrumentLifecycle(lifecycle_id="LC.1", instrument_id="SYNTH.1", events=(ev,))
    sched = lc.to_schedule("SCH.1")
    snap = lc.to_snapshot("SN.1", as_of=UTCTimestamp(datetime(2027, 1, 1, tzinfo=timezone.utc)))
    adapter = InMemoryLifecycleAdapter(events=(ev,))

    assert isinstance(lc, LifecycleProtocol)
    assert isinstance(sched, LifecycleScheduleProtocol)
    assert isinstance(lc.get_state(), LifecycleStateProtocol)
    assert isinstance(snap, LifecycleSnapshotProtocol)
    assert isinstance(FUTURES_LIFECYCLE_PROFILE, LifecycleProfileProtocol)
    assert isinstance(adapter, LifecycleProviderProtocol)
    assert isinstance(adapter, LifecycleEventProviderProtocol)
    assert isinstance(adapter, LifecycleHistoryProviderProtocol)
    assert isinstance(LifecycleValidator(), LifecycleValidatorProtocol)
    assert isinstance(LifecycleResolver(), LifecycleResolverProtocol)
    assert isinstance(LifecycleSerialiser(), LifecycleSerialiserProtocol)


def test_section_27_reference_data_schemas_manifest_and_illustrative_event() -> None:
    """Verify all 13 JSON schemas, manifest, and loading the Section 27 illustrative external event."""
    ref_dir = (
        Path(__file__).resolve().parents[4]
        / "src"
        / "commodex"
        / "instruments"
        / "lifecycle"
        / "reference_data"
    )
    manifest = json.loads((ref_dir / "manifests" / "reference_data.manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["schemas"]) == 13
    for rel_schema in manifest["schemas"]:
        schema_path = ref_dir / rel_schema
        assert schema_path.exists(), f"Missing schema: {rel_schema}"
        parsed = json.loads(schema_path.read_text(encoding="utf-8"))
        assert "$schema" in parsed and "properties" in parsed

    # Load exact Section 27 illustrative external event through JsonLifecycleAdapter
    example_path = ref_dir / "examples" / "example_external_event.json"
    adapter = JsonLifecycleAdapter.from_file(example_path)
    evs = adapter.get_events("EXAMPLE.FUTURE.2027M")
    assert len(evs) == 1
    assert str(evs[0].event_id) == "EXAMPLE.FUTURE.2027M.LAST_TRADE"
    assert evs[0].event_type is LifecycleEventType.LAST_TRADE
    assert evs[0].scheduled_at == UTCTimestamp(datetime(2027, 5, 28, 19, 30, tzinfo=timezone.utc))

    # Load synthetic oil future lifecycle sample
    synth_adapter = JsonLifecycleAdapter.from_file(
        ref_dir / "synthetic" / "synthetic_oil_future_lifecycle.json"
    )
    assert len(synth_adapter.get_events("SYNTH.OIL.2027M")) == 5


def test_section_28_public_api_engine_versioning_registry_and_serialisation() -> None:
    """Exercise the complete Section 28 end-user LifecycleEngine workflow end-to-end."""
    spec = ProductSpecification(
        specification_id="SPEC.SYNTH.CRUDE.FUT",
        version="1.0.0",
        product_id="SYNTH.CRUDE.FUT",
        name="Synthetic Crude Oil Future",
        commodity_id="CRUDE_OIL",
        commodity_sector=CommoditySector.ENERGY,
        instrument_type=InstrumentType.FUTURE,
        market_type=MarketType.EXCHANGE,
        quotation={"currency": "USD", "unit": "bbl"},
        quantity={"lot_size": 1000, "unit": "bbl"},
        settlement={"settlement_type": "cash"},
        lifecycle={"listing_cycle": "monthly"},
    )
    cal = BusinessDayCalendar()
    ctx = LifecycleContext(
        instrument_id="SYNTH.CRUDE.2027M",
        product_id="SYNTH.CRUDE.FUT",
        contract_month=YearMonth(2027, 6),
        specification_version="1.0.0",
    )
    rules = (
        EventAnchorRule(
            rule_id="R.FTD",
            event_type=LifecycleEventType.FIRST_TRADE,
            anchor=ScheduleAnchorType.TRADE_DATE,
        ),
        EventAnchorRule(
            rule_id="R.FND",
            event_type=LifecycleEventType.FIRST_NOTICE,
            anchor=ScheduleAnchorType.CONTRACT_MONTH,
            offset=-4,
            offset_unit=OffsetUnit.BUSINESS_DAYS,
        ),
        EventAnchorRule(
            rule_id="R.LTD",
            event_type=LifecycleEventType.LAST_TRADE,
            anchor=ScheduleAnchorType.CONTRACT_MONTH,
            offset=-2,
            offset_unit=OffsetUnit.BUSINESS_DAYS,
        ),
        EventAnchorRule(
            rule_id="R.EXP",
            event_type=LifecycleEventType.EXPIRY,
            anchor=ScheduleAnchorType.LAST_TRADING_DATE,
        ),
        EventAnchorRule(
            rule_id="R.FDD",
            event_type=LifecycleEventType.FIRST_DELIVERY,
            anchor=ScheduleAnchorType.CONTRACT_MONTH,
        ),
        EventAnchorRule(
            rule_id="R.LDD",
            event_type=LifecycleEventType.LAST_DELIVERY,
            anchor=ScheduleAnchorType.CONTRACT_MONTH,
            contract_month_end=True,
        ),
        EventAnchorRule(
            rule_id="R.FSD",
            event_type=LifecycleEventType.FINAL_SETTLEMENT,
            anchor=ScheduleAnchorType.DELIVERY_END,
            offset=2,
            offset_unit=OffsetUnit.BUSINESS_DAYS,
        ),
    )
    anchors = AnchorValues(
        trade_date=date(2026, 12, 1),
        contract_month=YearMonth(2027, 6),
        delivery_end=date(2027, 6, 30),
    )

    engine = LifecycleEngine()
    lifecycle = engine.generate(
        specification=spec,
        context=ctx,
        rules=rules,
        anchor_values=anchors,
        calendar=cal,
        register=True,
    )

    # Query key dates (Section 28)
    assert lifecycle.get_first_trade_date() == date(2026, 12, 1)
    assert lifecycle.get_first_notice_date() is not None
    assert lifecycle.get_last_trade_date() == date(2027, 5, 28)
    assert lifecycle.get_expiry_date() == date(2027, 5, 28)
    assert lifecycle.get_first_delivery_date() == date(2027, 6, 1)
    assert lifecycle.get_last_delivery_date() == date(2027, 6, 30)
    assert lifecycle.get_final_settlement_date() == date(2027, 7, 2)

    # Identify upcoming events
    upcoming = lifecycle.get_upcoming_events(start=date(2027, 5, 1), end=date(2027, 6, 5))
    assert len(upcoming) >= 4

    # Process externally supplied event + attach obligation
    delivery_conf = LifecycleEvent(
        event_id="OBS.DEL.1",
        instrument_id="SYNTH.CRUDE.2027M",
        event_type=LifecycleEventType.DELIVERY_END,
        status=LifecycleEventStatus.COMPLETED,
        occurred_at=date(2027, 6, 30),
        recorded_at=UTCTimestamp(datetime(2027, 7, 1, 9, 0, tzinfo=timezone.utc)),
    )
    ob = CashObligation(
        obligation_id="OB.SETT.1",
        contract_id="SYNTH.CRUDE.2027M",
        payer_id="BUYER",
        receiver_id="SELLER",
        due_date=date(2027, 7, 2),
        convention_id="SETT.CASH.CRUDE",
        reference_version="1.0.0",
        amount=Decimal("82000"),
        currency="USD",
    )
    res = engine.process_event(lifecycle=lifecycle, event=delivery_conf, new_obligations=(ob,))
    assert res.applied is True
    assert len(res.lifecycle.get_outstanding_obligations()) == 1

    # Bi-temporal historical state reconstruction: as_of June 30 (before July 1 recording) must not leak OBS.DEL.1
    st_before = res.lifecycle.get_state_as_of(
        effective_at=date(2027, 6, 30),
        as_of=UTCTimestamp(datetime(2027, 6, 30, 23, 0, tzinfo=timezone.utc)),
    )
    assert "OBS.DEL.1" not in [str(i) for i in st_before.completed_event_ids]

    st_after = res.lifecycle.get_state_as_of(
        effective_at=date(2027, 6, 30),
        as_of=UTCTimestamp(datetime(2027, 7, 1, 12, 0, tzinfo=timezone.utc)),
    )
    assert "OBS.DEL.1" in [str(i) for i in st_after.completed_event_ids]

    # Simulate hypothetical lifecycle progression without mutating original
    sim_ev = LifecycleEvent(
        event_id="SIM.SETT.1",
        instrument_id="SYNTH.CRUDE.2027M",
        event_type=LifecycleEventType.FINAL_SETTLEMENT,
        status=LifecycleEventStatus.COMPLETED,
        occurred_at=date(2027, 7, 2),
    )
    sim = engine.simulate(lifecycle=res.lifecycle, events=(sim_ev,), until=date(2027, 7, 5))
    assert len(sim.applied_events) == 1
    assert len(sim.simulated_lifecycle.events) == len(res.lifecycle.events) + 1
    assert len(res.lifecycle.events) == len(sim.initial_lifecycle.events)

    # Lossless JSON / bytes serialisation & registry snapshot restore
    raw_bytes = to_bytes(res.lifecycle)
    restored = from_bytes(raw_bytes)
    assert isinstance(restored, InstrumentLifecycle)
    assert restored.fingerprint() == res.lifecycle.fingerprint()
    assert content_hash(restored) == content_hash(res.lifecycle)
    assert canonicalise(from_json(to_json(res.lifecycle))) == canonicalise(res.lifecycle)

    reg_snap = engine.registry.create_snapshot()
    engine.registry.unregister_lifecycle(str(lifecycle.lifecycle_id))
    assert not engine.registry.contains(str(lifecycle.lifecycle_id))
    engine.registry.restore_snapshot(reg_snap)
    assert engine.registry.contains(str(lifecycle.lifecycle_id))

    # Versioning bi-temporal resolution
    v1 = VersionedLifecycleRecord(
        version=LifecycleVersion(
            version="1.0.0",
            effective_from=date(2027, 1, 1),
            known_from=UTCTimestamp(datetime(2027, 1, 1, tzinfo=timezone.utc)),
        ),
        payload=lifecycle,
    )
    v2 = VersionedLifecycleRecord(
        version=LifecycleVersion(
            version="1.1.0",
            effective_from=date(2027, 1, 1),
            known_from=UTCTimestamp(datetime(2027, 5, 1, tzinfo=timezone.utc)),
        ),
        payload=res.lifecycle,
    )
    assert (
        resolve_version_as_of(
            (v1, v2),
            effective_at=date(2027, 4, 1),
            as_of=UTCTimestamp(datetime(2027, 4, 1, tzinfo=timezone.utc)),
        ).version.version
        == "1.0.0"
    )
    assert (
        resolve_version_as_of(
            (v1, v2),
            effective_at=date(2027, 4, 1),
            as_of=UTCTimestamp(datetime(2027, 5, 2, tzinfo=timezone.utc)),
        ).version.version
        == "1.1.0"
    )


def test_section_29_no_circular_core_dependency_on_lifecycle() -> None:
    """Verify Core packages (units, calendar, conventions) never import instruments.lifecycle."""
    core_root = Path(__file__).resolve().parents[4] / "src" / "commodex" / "core"
    for py_file in core_root.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        assert "instruments.lifecycle" not in text, f"Circular import detected in {py_file}"
