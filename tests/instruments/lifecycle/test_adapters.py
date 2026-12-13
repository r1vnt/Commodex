"""Tests for Section 25 — External lifecycle adapters (commodex.instruments.lifecycle.adapters)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from commodex.core.calendar.types import UTCTimestamp
from commodex.instruments.lifecycle.adapters import (
    AmendmentProvider,
    CallbackDeliveryProvider,
    CallbackEventProvider,
    CallbackFixingProvider,
    CallbackNoticeProvider,
    CallbackScheduleProvider,
    CallbackSettlementProvider,
    CompositeConflictPolicy,
    CompositeLifecycleAdapter,
    CsvLifecycleAdapter,
    CustomLifecycleAdapter,
    DeliveryEventProvider,
    ExerciseEventProvider,
    FilteredEventProvider,
    FixingEventProvider,
    HistoricalLifecycleProvider,
    InMemoryDeliveryProvider,
    InMemoryExerciseProvider,
    InMemoryFixingProvider,
    InMemoryLifecycleAdapter,
    InMemoryNominationProvider,
    InMemoryNoticeProvider,
    InMemoryPaymentProvider,
    InMemorySettlementProvider,
    JsonLifecycleAdapter,
    LifecycleAdapterError,
    LifecycleEventProvider,
    LifecycleProviderRegistry,
    LifecycleScheduleProvider,
    MappingLifecycleAdapter,
    NominationEventProvider,
    NoticeProvider,
    PaymentEventProvider,
    SettlementEventProvider,
    capture_adapter_snapshot,
)
from commodex.instruments.lifecycle.delivery import DeliveryLifecycleStatus, DeliveryRecord
from commodex.instruments.lifecycle.enums import (
    LifecycleEventCategory,
    LifecycleEventStatus,
    LifecycleEventType,
)
from commodex.instruments.lifecycle.events.serialisation import event_to_dict
from commodex.instruments.lifecycle.exercise import (
    AssignmentRecord,
    ExerciseMethod,
    ExerciseRecord,
    ExerciseStyle,
)
from commodex.instruments.lifecycle.fixing import ObservedFixingRecord
from commodex.instruments.lifecycle.nominations import (
    AllocationBasis,
    AllocationRecord,
    NominationKind,
    NominationRecord,
    NominationStatus,
)
from commodex.instruments.lifecycle.notices import create_delivery_notice
from commodex.instruments.lifecycle.settlement import (
    SettlementDateSchedule,
    SettlementLifecycleEventKind,
    SettlementLifecycleRecord,
    SettlementLifecycleStatus,
    SettlementMethod,
)
from commodex.instruments.lifecycle.types import LifecycleEvent, LifecycleSchedule


def test_section_25_1_all_eleven_provider_protocols_and_point_in_time_memory_adapter() -> None:
    """Verify all 11 Section 25.1 protocols and strict point-in-time knowledge filtering."""
    inst = "SYNTH.GAS.202706"
    ev_early = LifecycleEvent(
        event_id="EV.1",
        instrument_id=inst,
        event_type=LifecycleEventType.FIRST_TRADE,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=date(2027, 1, 5),
        recorded_at=UTCTimestamp(datetime(2027, 1, 5, 9, 0, tzinfo=timezone.utc)),
    )
    ev_pay = LifecycleEvent(
        event_id="EV.PAY",
        instrument_id=inst,
        event_type=LifecycleEventType.PAYMENT_RECEIVED,
        status=LifecycleEventStatus.COMPLETED,
        occurred_at=date(2027, 6, 5),
        recorded_at=UTCTimestamp(datetime(2027, 6, 5, 16, 0, tzinfo=timezone.utc)),
    )
    ev_amend = LifecycleEvent(
        event_id="EV.AMD",
        instrument_id=inst,
        event_type=LifecycleEventType.AMENDMENT,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=date(2027, 3, 10),
        recorded_at=UTCTimestamp(datetime(2027, 3, 10, 12, 0, tzinfo=timezone.utc)),
    )
    sched = LifecycleSchedule(
        schedule_id="SCH.1",
        lifecycle_id="LC.1",
        instrument_id=inst,
        events=(ev_early, ev_pay),
        as_of=UTCTimestamp(datetime(2027, 1, 5, 9, 0, tzinfo=timezone.utc)),
    )
    notice = create_delivery_notice(
        notice_id="NOT.1",
        instrument_id=inst,
        issuer_id="SELLER",
        notice_at=date(2027, 5, 25),
        quantity=Decimal("1000"),
        quantity_unit="MWh",
        delivery_location="TTF",
    )
    ex = ExerciseRecord(
        exercise_id="EX.1",
        instrument_id=inst,
        holder_id="HOLDER",
        exercised_quantity=Decimal("10"),
        quantity_unit="contracts",
        exercise_at=date(2027, 5, 20),
        style=ExerciseStyle.EUROPEAN,
        method=ExerciseMethod.AUTOMATIC,
        source_id="clearing",
    )
    asg = AssignmentRecord(
        assignment_id="ASG.1",
        exercise_id="EX.1",
        instrument_id=inst,
        writer_id="WRITER",
        assigned_quantity=Decimal("10"),
        quantity_unit="contracts",
        assigned_at=date(2027, 5, 20),
        source_id="clearing",
    )
    delivery = DeliveryRecord(
        delivery_id="DEL.1",
        instrument_id=inst,
        quantity=Decimal("1000"),
        quantity_unit="MWh",
        delivered_at=date(2027, 6, 1),
        delivery_location="TTF",
        status=DeliveryLifecycleStatus.ACCEPTED,
        source_id="tso",
    )
    nom = NominationRecord(
        nomination_id="NOM.1",
        instrument_id=inst,
        kind=NominationKind.INITIAL,
        status=NominationStatus.CONFIRMED,
        nominating_party_id="SHIPPER",
        nominated_quantity=Decimal("1000"),
        quantity_unit="MWh",
        submitted_at=date(2027, 5, 31),
    )
    alloc = AllocationRecord(
        allocation_id="ALLOC.1",
        instrument_id=inst,
        party_id="SHIPPER",
        allocated_quantity=Decimal("995"),
        quantity_unit="MWh",
        basis=AllocationBasis.OPERATOR_REPORTED,
        allocated_at=date(2027, 6, 2),
        operator_id="TSO",
        source_id="tso",
    )
    fixing = ObservedFixingRecord(
        observation_id="OBS.1",
        fixing_id="FIX.1",
        instrument_id=inst,
        benchmark_id="BENCH.TTF",
        fixing_date=date(2027, 6, 1),
        price=Decimal("32.50"),
        received_at=date(2027, 6, 1),
        published_at=UTCTimestamp(datetime(2027, 6, 1, 17, 0, tzinfo=timezone.utc)),
        source_id="pra",
    )
    sett = SettlementLifecycleRecord(
        record_id="SETT.1",
        instrument_id=inst,
        event_kind=SettlementLifecycleEventKind.SETTLEMENT_CONFIRMATION,
        method=SettlementMethod.CASH,
        status=SettlementLifecycleStatus.CONFIRMED,
        dates=SettlementDateSchedule(cash_payment_date=date(2027, 6, 5)),
        source_id="clearing",
    )

    mem = InMemoryLifecycleAdapter(
        provider_id="mem.all",
        events=(ev_early, ev_pay, ev_amend),
        schedules=(sched,),
        notices=(notice,),
        exercises=(ex,),
        assignments=(asg,),
        deliveries=(delivery,),
        nominations=(nom,),
        allocations=(alloc,),
        fixings=(fixing,),
        settlements=(sett,),
    )

    # All 11 protocols satisfied
    for proto in (
        LifecycleEventProvider,
        LifecycleScheduleProvider,
        NoticeProvider,
        ExerciseEventProvider,
        DeliveryEventProvider,
        NominationEventProvider,
        FixingEventProvider,
        SettlementEventProvider,
        PaymentEventProvider,
        AmendmentProvider,
        HistoricalLifecycleProvider,
    ):
        assert isinstance(mem, proto)

    # Point-in-time query as of March 1 excludes March 10 amendment and June 5 payment (no look-ahead)
    hist_mar1 = mem.get_historical_events(
        inst, as_of=UTCTimestamp(datetime(2027, 3, 1, 0, 0, tzinfo=timezone.utc))
    )
    assert [str(e.event_id) for e in hist_mar1] == ["EV.1"]

    assert mem.get_schedule(inst) == sched
    assert len(mem.get_notices(inst)) == 1
    assert len(mem.get_exercises(inst)) == 1 and len(mem.get_assignments(inst)) == 1
    assert len(mem.get_deliveries(inst)) == 1
    assert len(mem.get_nominations(inst)) == 1 and len(mem.get_allocations(inst)) == 1
    assert len(mem.get_fixings(inst)) == 1
    # Fixing not yet published at 15:00 UTC (published 17:00 UTC)
    assert (
        mem.get_fixings(
            inst, as_of=UTCTimestamp(datetime(2027, 6, 1, 15, 0, tzinfo=timezone.utc))
        )
        == ()
    )
    assert len(mem.get_settlements(inst)) == 1
    assert [str(e.event_id) for e in mem.get_payment_events(inst)] == ["EV.PAY"]
    assert [str(e.event_id) for e in mem.get_amendments(inst)] == ["EV.AMD"]


def test_mapping_json_csv_snapshot_composite_domain_and_custom_adapters(tmp_path: Path) -> None:
    """Verify Mapping, JSON/JSONL, CSV, Snapshot, Composite, domain providers, and Custom adapters."""
    inst = "SYNTH.OIL.202707"
    ev1 = LifecycleEvent(
        event_id="EV.LIST",
        instrument_id=inst,
        event_type=LifecycleEventType.LISTING,
        status=LifecycleEventStatus.COMPLETED,
        scheduled_at=date(2027, 1, 2),
        occurred_at=date(2027, 1, 2),
        calendar_id="ICE.OIL",
    )
    ev2 = LifecycleEvent(
        event_id="EV.EXP",
        instrument_id=inst,
        event_type=LifecycleEventType.EXPIRY,
        status=LifecycleEventStatus.SCHEDULED,
        scheduled_at=date(2027, 6, 30),
        calendar_id="ICE.OIL",
    )

    # 1. Mapping adapter (accepts both LifecycleEvent objects and raw dicts)
    map_adapter = MappingLifecycleAdapter({inst: [ev1, event_to_dict(ev2)]})
    assert len(map_adapter.get_events(inst)) == 2

    # 2. JSON & JSONL file round-trip
    json_adapter = JsonLifecycleAdapter((ev1, ev2), provider_id="json.oil")
    json_file = tmp_path / "events.json"
    json_file.write_text(json_adapter.to_json_text(), encoding="utf-8")
    reloaded_json = JsonLifecycleAdapter.from_file(json_file)
    assert [str(e.event_id) for e in reloaded_json.get_events(inst)] == ["EV.LIST", "EV.EXP"]

    # 3. CSV adapter with custom column map & extra payload column
    csv_text = (
        "id,contract,kind,state,sched,venue_code\n"
        "EV.CSV.1,SYNTH.OIL.202707,last_trade,scheduled,2027-06-30,SYNTH_EX\n"
    )
    csv_adapter = CsvLifecycleAdapter.from_csv_text(
        csv_text,
        column_map={
            "id": "event_id",
            "contract": "instrument_id",
            "kind": "event_type",
            "state": "status",
            "sched": "scheduled_at",
        },
    )
    csv_evs = csv_adapter.get_events(inst)
    assert len(csv_evs) == 1
    assert csv_evs[0].event_type is LifecycleEventType.LAST_TRADE
    assert csv_evs[0].payload["venue_code"] == "SYNTH_EX"

    # 4. Snapshot immutability & deterministic fingerprint even after live provider changes
    live = InMemoryLifecycleAdapter(provider_id="live.feed", events=(ev1,))
    snap = capture_adapter_snapshot(live, (inst,), snapshot_id="SNAP.001")
    live.add_event(ev2)  # mutate live source after capture
    assert len(live.get_events(inst)) == 2
    assert len(snap.get_events(inst)) == 1
    assert len(snap.fingerprint) == 64

    # 5. Composite adapter routing across heterogeneous domain providers + conflict detection
    filtered = FilteredEventProvider(reloaded_json, categories=(LifecycleEventCategory.EXPIRY,))
    assert [str(e.event_id) for e in filtered.get_events(inst)] == ["EV.EXP"]

    cb_ev = CallbackEventProvider("cb.ev", lambda i: (ev1,) if i == inst else ())
    cb_sch = CallbackScheduleProvider("cb.sch", lambda i, as_of: None)
    assert isinstance(cb_sch, LifecycleScheduleProvider)
    assert isinstance(InMemoryNoticeProvider(), NoticeProvider)
    assert isinstance(CallbackNoticeProvider("cb.not", lambda i: ()), NoticeProvider)
    assert isinstance(InMemoryFixingProvider(), FixingEventProvider)
    assert isinstance(CallbackFixingProvider("cb.fx", lambda i: ()), FixingEventProvider)
    assert isinstance(InMemoryDeliveryProvider(), DeliveryEventProvider)
    assert isinstance(CallbackDeliveryProvider("cb.del", lambda i: ()), DeliveryEventProvider)
    assert isinstance(InMemoryNominationProvider(), NominationEventProvider)
    assert isinstance(InMemorySettlementProvider(), SettlementEventProvider)
    assert isinstance(CallbackSettlementProvider("cb.set", lambda i: ()), SettlementEventProvider)
    assert isinstance(InMemoryPaymentProvider(), PaymentEventProvider)
    assert isinstance(InMemoryExerciseProvider(), ExerciseEventProvider)

    comp = CompositeLifecycleAdapter(
        (cb_ev, filtered, csv_adapter),
        conflict_policy=CompositeConflictPolicy.RAISE_ON_CONFLICT,
    )
    assert [str(e.event_id) for e in comp.get_events(inst)] == ["EV.LIST", "EV.EXP", "EV.CSV.1"]

    # Conflicting duplicate event_id triggers LifecycleAdapterError under RAISE_ON_CONFLICT
    ev1_conflict = LifecycleEvent(
        event_id="EV.LIST",
        instrument_id=inst,
        event_type=LifecycleEventType.LISTING,
        status=LifecycleEventStatus.CANCELLED,
        scheduled_at=date(2027, 1, 3),
    )
    conflict_comp = CompositeLifecycleAdapter(
        (cb_ev, InMemoryLifecycleAdapter(provider_id="conflict", events=(ev1_conflict,))),
        conflict_policy=CompositeConflictPolicy.RAISE_ON_CONFLICT,
    )
    with pytest.raises(LifecycleAdapterError, match="Conflicting lifecycle event"):
        conflict_comp.get_events(inst)

    # 6. CustomLifecycleAdapter + LifecycleProviderRegistry
    custom = CustomLifecycleAdapter(
        provider_id="custom.erp",
        events_fn=lambda i: (ev2,) if i == inst else (),
    )
    registry = LifecycleProviderRegistry()
    registry.register_provider(cb_ev)
    registry.register_provider(custom)
    assert registry.list_providers(protocol=LifecycleEventProvider) == ("cb.ev", "custom.erp")
    reg_comp = registry.build_composite()
    assert [str(e.event_id) for e in reg_comp.get_events(inst)] == ["EV.LIST", "EV.EXP"]
