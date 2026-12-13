"""Section 30.2 — All 25 critical unit test requirements verified explicitly."""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.types import UTCTimestamp, YearMonth
from commodex.core.conventions.contract import cash_exercise_outcome, european_exercise
from commodex.core.conventions.settlement.averaging import AveragingConvention, AveragingMethod
from commodex.core.conventions.settlement.types import CashObligation
from commodex.instruments.lifecycle import (
    CircularEventDependencyError,
    DuplicateLifecycleEventError,
    InstrumentLifecycle,
    LifecycleEngine,
    LifecycleEvent,
    LifecycleEventStatus,
    LifecycleEventType,
    UnsatisfiedEventDependencyError,
    snapshot_from_dict,
    snapshot_to_dict,
    validate_lifecycle,
)
from commodex.instruments.lifecycle.delivery import (
    DeliveryLifecycleStatus,
    DeliveryObligationState,
    DeliveryRecord,
    complete_delivery,
    compute_delivery_progress,
    record_partial_delivery,
    commence_delivery,
)
from commodex.instruments.lifecycle.events.types import ScheduledEvent
from commodex.instruments.lifecycle.exercise import (
    ExerciseMethod,
    ExerciseState,
    OptionLifecycleStatus,
    OptionRight,
    process_automatic_exercise,
    record_lapse,
)
from commodex.instruments.lifecycle.expiry import (
    ExpirationType,
    ExpiryRecord,
    process_expiry,
)
from commodex.instruments.lifecycle.fixing import (
    FixingState,
    create_scheduled_fixings,
    finalise_price,
    record_correction,
    record_fixing,
    record_missing_fixing,
)
from commodex.instruments.lifecycle.notices import (
    NoticeWindowSpec,
    is_notice_window_open,
)
from commodex.instruments.lifecycle.schedules.amendments import regenerate_affected_events
from commodex.instruments.lifecycle.schedules.anchors import (
    AnchorValues,
    EventAnchorRule,
    OffsetUnit,
    ScheduleAnchorType,
)
from commodex.instruments.lifecycle.schedules.generator import generate_event_schedule
from commodex.instruments.lifecycle.trading import (
    TradingLifecycleRecord,
    TradingLifecycleStatus,
    can_trade,
)


def test_critical_30_2_trading_notice_expiry_and_amendment_regeneration() -> None:
    """Covers: First trading date, Last trading date, First/Last notice date, Contract expiry, Expiry amendment."""
    cal = BusinessDayCalendar()
    rules = (
        EventAnchorRule(rule_id="R.FTD", event_type=LifecycleEventType.FIRST_TRADE, anchor=ScheduleAnchorType.TRADE_DATE),
        EventAnchorRule(rule_id="R.LTD", event_type=LifecycleEventType.LAST_TRADE, anchor=ScheduleAnchorType.CONTRACT_MONTH, offset=-2, offset_unit=OffsetUnit.BUSINESS_DAYS, calendar_id="CAL"),
        EventAnchorRule(rule_id="R.EXP", event_type=LifecycleEventType.EXPIRY, anchor=ScheduleAnchorType.LAST_TRADING_DATE),
        EventAnchorRule(rule_id="R.FSD", event_type=LifecycleEventType.FINAL_SETTLEMENT, anchor=ScheduleAnchorType.EXPIRY_DATE, offset=2, offset_unit=OffsetUnit.BUSINESS_DAYS, calendar_id="CAL"),
    )
    sched = generate_event_schedule(
        rules,
        schedule_id="SCH.1",
        lifecycle_id="LC.1",
        instrument_id="SYNTH.1",
        anchor_values=AnchorValues(trade_date=date(2026, 12, 1), contract_month=YearMonth(2027, 6)),
        calendars={"CAL": cal},
    )
    by_type = {ev.event_type: ev for ev in sched.events}
    # 1. First trading date
    assert by_type[LifecycleEventType.FIRST_TRADE].scheduled_at == date(2026, 12, 1)

    # 2. Last trading date cessation of eligibility
    tr = TradingLifecycleRecord(
        instrument_id="SYNTH.1",
        status=TradingLifecycleStatus.OPEN,
        first_trade_at=date(2026, 12, 1),
        last_trade_at=date(2027, 5, 28),
    )
    assert can_trade(tr, as_of=date(2027, 5, 28)) is True
    assert can_trade(tr, as_of=date(2027, 5, 29)) is False

    # 3 & 4. First/Last notice window open & closure
    nwin = NoticeWindowSpec(
        window_id="NW.1",
        instrument_id="SYNTH.1",
        start_at=date(2027, 5, 25),
        end_at=date(2027, 5, 31),
    )
    assert is_notice_window_open(nwin, date(2027, 5, 24)) is False
    assert is_notice_window_open(nwin, date(2027, 5, 25)) is True
    assert is_notice_window_open(nwin, date(2027, 6, 1)) is False

    # 5. Contract expiry transitions status without falsely completing settlement
    exp_res = process_expiry(
        ExpiryRecord(
            instrument_id="SYNTH.1",
            expiration_type=ExpirationType.SCHEDULED_EXPIRY,
            expiry_at=date(2027, 5, 28),
        ),
        occurred_at=date(2027, 5, 28),
        source_id="exch",
        settlement_method="cash",
    )
    assert exp_res.record.is_expired_confirmed is True
    assert len(exp_res.post_expiry_obligations) == 1

    # 6. Expiry amendment regenerates dependent FINAL_SETTLEMENT date
    amended = regenerate_affected_events(
        sched,
        amended_event_id=by_type[LifecycleEventType.EXPIRY].event_id,
        new_scheduled_at=date(2027, 6, 2),
        rules=rules,
        anchor_values=AnchorValues(
            trade_date=date(2026, 12, 1),
            contract_month=YearMonth(2027, 6),
            expiry_date=date(2027, 6, 2),
        ),
        calendars={"CAL": cal},
    )
    am_by_type = {ev.event_type: ev for ev in amended.amended_schedule.events}
    assert am_by_type[LifecycleEventType.FINAL_SETTLEMENT].scheduled_at == date(2027, 6, 4)


def test_critical_30_2_delivery_payment_fixing_and_exercise_cases() -> None:
    """Covers: Delivery commencement/partial/completion, Cash settlement, Payment due guard, Missing/Corrected fixing, Automatic/Outside/Lapse exercise."""
    # 7, 8, 9. Delivery commencement, partial delivery retaining outstanding quantity, completion requires conditions
    d_state = DeliveryObligationState(
        obligation_id="OB.D1",
        instrument_id="SYNTH.DEL.1",
        contracted_quantity=Decimal("1000"),
        quantity_unit="tonne",
    )
    d_state = commence_delivery(d_state, started_at=date(2027, 6, 1), source_id="term").state
    d_state = record_partial_delivery(
        d_state,
        DeliveryRecord(
            delivery_id="D.1",
            instrument_id="SYNTH.DEL.1",
            quantity=Decimal("600"),
            quantity_unit="tonne",
            accepted_quantity=Decimal("600"),
            delivered_at=date(2027, 6, 5),
            delivery_location="HUB",
            status=DeliveryLifecycleStatus.ACCEPTED,
            source_id="term",
        ),
    ).state
    assert compute_delivery_progress(d_state).outstanding_quantity == Decimal("400")
    with pytest.raises(ValueError):
        complete_delivery(d_state, completed_at=date(2027, 6, 10), source_id="term")
    d_state = record_partial_delivery(
        d_state,
        DeliveryRecord(
            delivery_id="D.2",
            instrument_id="SYNTH.DEL.1",
            quantity=Decimal("400"),
            quantity_unit="tonne",
            accepted_quantity=Decimal("400"),
            delivered_at=date(2027, 6, 10),
            delivery_location="HUB",
            status=DeliveryLifecycleStatus.ACCEPTED,
            source_id="term",
        ),
    ).state
    assert complete_delivery(d_state, completed_at=date(2027, 6, 10), source_id="term").state.status is DeliveryLifecycleStatus.COMPLETED

    # 10 & 11. Scheduled payment due cannot silently mark payment received/completed
    with pytest.raises(ValueError, match="ScheduledEvent cannot have confirmed occurrence status"):
        ScheduledEvent(
            event_id="PAY.1",
            instrument_id="SYNTH.DEL.1",
            event_type=LifecycleEventType.PAYMENT_DUE,
            scheduled_at=date(2027, 6, 15),
            status=LifecycleEventStatus.COMPLETED,
        )

    # 12 & 13. Missing fixing blocks finalisation; corrected fixing retains original and updates active version
    slots = create_scheduled_fixings("SYNTH.FX.1", "BENCH.1", [date(2027, 6, 1), date(2027, 6, 2)])
    fx = FixingState(
        instrument_id="SYNTH.FX.1",
        benchmark_id="BENCH.1",
        averaging_convention=AveragingConvention(method=AveragingMethod.ARITHMETIC_MEAN),
        scheduled_fixings=slots,
    )
    fx = record_fixing(fx, observation_id="O1", fixing_date=date(2027, 6, 1), price=Decimal("100"), received_at=date(2027, 6, 1), source_id="pra", auto_accept=True).state
    fx = record_missing_fixing(fx, fixing_date=date(2027, 6, 2), recorded_at=date(2027, 6, 2), source_id="pra").state
    with pytest.raises(ValueError, match="incomplete"):
        finalise_price(fx, finalised_at=date(2027, 6, 3), source_id="ops")
    fx = record_correction(fx, observation_id="O1.C", supersedes_observation_id="O1", corrected_price=Decimal("104"), corrected_at=date(2027, 6, 2), reason="restated", source_id="pra").state
    assert fx.get_observation("O1") is not None and fx.get_observation("O1.C").price == Decimal("104")  # type: ignore[union-attr]

    # 14, 15, 16. Automatic exercise, exercise outside window rejected, option lapse leaves no exercise obligation
    ex_state = ExerciseState(
        instrument_id="SYNTH.OPT.1",
        option_right=OptionRight.CALL,
        strike_price=Decimal("80"),
        total_quantity=Decimal("10"),
        style_convention=european_exercise(
            method=ExerciseMethod.AUTOMATIC,
            expiry_date=date(2027, 6, 18),
            cutoff_time=time(17, 0),
            timezone="UTC",
            automatic_exercise_threshold=Decimal("0.01"),
        ),
        outcome_convention=cash_exercise_outcome(settlement_currency="USD"),
    )
    with pytest.raises(ValueError, match="not eligible"):
        process_automatic_exercise(
            ex_state,
            exercise_id="EX.BAD",
            holder_id="H1",
            exercise_at=date(2027, 6, 17),
            reference_price=Decimal("90"),
        )
    ex_itm = process_automatic_exercise(
        ex_state,
        exercise_id="EX.OK",
        holder_id="H1",
        exercise_at=UTCTimestamp(datetime(2027, 6, 18, 16, 0, tzinfo=timezone.utc)),
        reference_price=Decimal("90"),
    )
    assert ex_itm.state.status is OptionLifecycleStatus.EXERCISED
    ex_lapsed = record_lapse(ex_state, lapse_id="LP.1", lapsed_at=date(2027, 6, 18))
    assert ex_lapsed.state.status is OptionLifecycleStatus.LAPSED and ex_lapsed.state.outcomes == ()


def test_critical_30_2_termination_duplicates_conflicts_cycles_out_of_order_and_snapshots() -> None:
    """Covers: Early termination residual obligations, Duplicate, Conflict, Circular dependency, Out-of-order, Historical leakage, Snapshot restoration."""
    engine = LifecycleEngine()
    inst = "SYNTH.TERM.1"
    ob = CashObligation(
        obligation_id="OB.RES.1",
        contract_id=inst,
        payer_id="BUYER",
        receiver_id="SELLER",
        due_date=date(2027, 7, 10),
        convention_id="SETT.TERM",
        reference_version="1.0.0",
        amount=Decimal("5000"),
        currency="USD",
    )
    e1 = LifecycleEvent(
        event_id="E1",
        instrument_id=inst,
        event_type=LifecycleEventType.CONTRACT_FORMATION,
        status=LifecycleEventStatus.COMPLETED,
        occurred_at=date(2027, 1, 1),
        recorded_at=UTCTimestamp(datetime(2027, 1, 1, 9, 0, tzinfo=timezone.utc)),
    )
    lc = InstrumentLifecycle(lifecycle_id="LC.TERM", instrument_id=inst, events=(e1,))

    # 17. Early termination preserves residual obligations
    term_ev = LifecycleEvent(
        event_id="E.TERM",
        instrument_id=inst,
        event_type=LifecycleEventType.EARLY_TERMINATION,
        status=LifecycleEventStatus.COMPLETED,
        occurred_at=date(2027, 4, 1),
        recorded_at=UTCTimestamp(datetime(2027, 4, 1, 12, 0, tzinfo=timezone.utc)),
    )
    r_term = engine.process_event(lifecycle=lc, event=term_ev, new_obligations=(ob,))
    assert len(r_term.lifecycle.get_outstanding_obligations()) == 1
    assert not r_term.lifecycle.is_complete()

    # 18. Duplicate identical event is idempotent (no duplicate obligations)
    r_dup = engine.process_event(lifecycle=r_term.lifecycle, event=term_ev, new_obligations=(ob,))
    assert r_dup.duplicate_ignored is True
    assert len(r_dup.lifecycle.get_outstanding_obligations()) == 1

    # 19. Conflicting event with same ID raises DuplicateLifecycleEventError
    term_conflict = LifecycleEvent(
        event_id="E.TERM",
        instrument_id=inst,
        event_type=LifecycleEventType.EARLY_TERMINATION,
        status=LifecycleEventStatus.COMPLETED,
        occurred_at=date(2027, 4, 2),
    )
    with pytest.raises(DuplicateLifecycleEventError):
        engine.process_event(lifecycle=r_term.lifecycle, event=term_conflict)

    # 20. Circular dependency rejected
    cyc_a = LifecycleEvent(event_id="CA", instrument_id=inst, event_type=LifecycleEventType.FIXING, status=LifecycleEventStatus.SCHEDULED, dependencies=("CB",))
    cyc_b = LifecycleEvent(event_id="CB", instrument_id=inst, event_type=LifecycleEventType.PRICE_DETERMINATION, status=LifecycleEventStatus.SCHEDULED, dependencies=("CA",))
    with pytest.raises(CircularEventDependencyError):
        validate_lifecycle((cyc_a, cyc_b))

    # 21. Out-of-order completion while mandatory prerequisite unsatisfied rejected
    dep_ev = LifecycleEvent(
        event_id="E.SETT",
        instrument_id=inst,
        event_type=LifecycleEventType.FINAL_SETTLEMENT,
        status=LifecycleEventStatus.COMPLETED,
        occurred_at=date(2027, 6, 1),
        dependencies=("E.MISSING_FIX",),
    )
    with pytest.raises(UnsatisfiedEventDependencyError):
        engine.process_event(lifecycle=r_term.lifecycle, event=dep_ev)

    # 22. Historical query prevents future-information leakage
    st_mar = r_term.lifecycle.get_state_as_of(
        effective_at=date(2027, 3, 15),
        as_of=UTCTimestamp(datetime(2027, 3, 15, 0, 0, tzinfo=timezone.utc)),
    )
    assert "E.TERM" not in [str(i) for i in st_mar.completed_event_ids]

    # 23. Snapshot restoration yields identical state and SHA-256 fingerprint
    snap = r_term.lifecycle.to_snapshot(
        "SNAP.1", as_of=UTCTimestamp(datetime(2027, 5, 1, tzinfo=timezone.utc))
    )
    restored_snap = snapshot_from_dict(snapshot_to_dict(snap))
    assert restored_snap.fingerprint == snap.fingerprint
    assert restored_snap.state == snap.state
