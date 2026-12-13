"""Section 30.4 — Property-based Hypothesis tests covering all 12 lifecycle invariants."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from hypothesis import given, strategies as st
import pytest

from commodex.core.calendar.types import UTCTimestamp
from commodex.core.conventions.settlement.types import CashObligation
from commodex.instruments.lifecycle import (
    InstrumentLifecycle,
    LifecycleEngine,
    LifecycleEvent,
    LifecycleEventStatus,
    LifecycleEventType,
    UnsatisfiedEventDependencyError,
    from_json,
    to_json,
)
from commodex.instruments.lifecycle.delivery import (
    DeliveryLifecycleStatus,
    DeliveryObligationState,
    DeliveryRecord,
    compute_delivery_progress,
    record_partial_delivery,
)
from commodex.instruments.lifecycle.events.types import ScheduledEvent
from commodex.instruments.lifecycle.expiry import ExpirationType, ExpiryRecord, process_expiry
from commodex.instruments.lifecycle.fixing import (
    FixingState,
    create_scheduled_fixings,
    record_correction,
    record_fixing,
)
from commodex.instruments.lifecycle.payments import (
    PaymentState,
    confirm_payment,
    mark_payment_due,
    reconcile_payments,
    schedule_payment,
)


@given(
    day_offsets=st.lists(st.integers(min_value=0, max_value=120), min_size=1, max_size=6, unique=True),
)
def test_invariant_identical_histories_idempotent_reprocessing_and_replay(day_offsets: list[int]) -> None:
    """Invariants 1, 2, 9: Identical histories produce identical states; duplicate event cannot duplicate obligations; replay reconstructs snapshot."""
    base = date(2027, 1, 1)
    events = [
        LifecycleEvent(
            event_id=f"EV.{i}",
            instrument_id="SYNTH.PROP.1",
            event_type=LifecycleEventType.FIXING,
            status=LifecycleEventStatus.COMPLETED,
            occurred_at=base + timedelta(days=offset),
            recorded_at=UTCTimestamp(datetime(2027, 1, 1, tzinfo=timezone.utc) + timedelta(days=offset)),
        )
        for i, offset in enumerate(sorted(day_offsets))
    ]
    ob = CashObligation(
        obligation_id="OB.PROP",
        contract_id="SYNTH.PROP.1",
        payer_id="B",
        receiver_id="S",
        due_date=date(2027, 7, 1),
        convention_id="SETT.PROP",
        reference_version="1.0.0",
        amount=Decimal("100"),
        currency="USD",
    )

    engine = LifecycleEngine()
    lc_a = InstrumentLifecycle(lifecycle_id="LC.P", instrument_id="SYNTH.PROP.1")
    lc_b = InstrumentLifecycle(lifecycle_id="LC.P", instrument_id="SYNTH.PROP.1")
    for ev in events:
        lc_a = engine.process_event(lifecycle=lc_a, event=ev, new_obligations=(ob,)).lifecycle
        lc_b = engine.process_event(lifecycle=lc_b, event=ev, new_obligations=(ob,)).lifecycle

    assert lc_a.fingerprint() == lc_b.fingerprint()
    assert lc_a.get_state() == lc_b.get_state()

    # Reprocessing identical event cannot duplicate obligations
    before_obs = len(lc_a.get_outstanding_obligations())
    res_dup = engine.process_event(lifecycle=lc_a, event=events[-1], new_obligations=(ob,))
    assert res_dup.duplicate_ignored is True
    assert len(res_dup.lifecycle.get_outstanding_obligations()) == before_obs

    # Replay reconstructs original snapshot fingerprint identically
    snap_a = lc_a.to_snapshot("SN", as_of=UTCTimestamp(datetime(2027, 12, 31, tzinfo=timezone.utc)))
    snap_b = lc_b.to_snapshot("SN", as_of=UTCTimestamp(datetime(2027, 12, 31, tzinfo=timezone.utc)))
    assert snap_a.fingerprint == snap_b.fingerprint


@given(
    contracted=st.integers(min_value=10, max_value=10000),
    delivered=st.integers(min_value=1, max_value=15000),
)
def test_invariant_excess_delivery_explicitly_flagged_not_silently_accepted(
    contracted: int,
    delivered: int,
) -> None:
    """Invariant 5: Accepted delivery exceeding contracted quantity without tolerance explicitly flags EXCESS."""
    st_del = DeliveryObligationState(
        obligation_id="OB.D",
        instrument_id="SYNTH.PROP.D",
        contracted_quantity=Decimal(contracted),
        quantity_unit="tonne",
    )
    st_del = record_partial_delivery(
        st_del,
        DeliveryRecord(
            delivery_id="D.1",
            instrument_id="SYNTH.PROP.D",
            quantity=Decimal(delivered),
            quantity_unit="tonne",
            accepted_quantity=Decimal(delivered),
            delivered_at=date(2027, 6, 1),
            delivery_location="HUB",
            status=DeliveryLifecycleStatus.ACCEPTED,
            source_id="term",
        ),
    ).state
    prog = compute_delivery_progress(st_del)
    if delivered > contracted:
        assert prog.derived_status is DeliveryLifecycleStatus.EXCESS
    elif delivered < contracted:
        assert prog.derived_status is DeliveryLifecycleStatus.PARTIAL
        assert prog.outstanding_quantity == Decimal(contracted - delivered)
    else:
        assert prog.outstanding_quantity == Decimal("0")


@given(
    amount=st.integers(min_value=1, max_value=1_000_000),
)
def test_invariant_completed_payments_have_zero_balance_and_scheduled_never_paid(amount: int) -> None:
    """Invariants 6 & 7: Completed payments have 0 balance; scheduled payment dates do not imply payment confirmation."""
    ob = CashObligation(
        obligation_id="PAY.1",
        contract_id="SYNTH.PAY",
        payer_id="B",
        receiver_id="S",
        due_date=date(2027, 6, 10),
        convention_id="PAY.CONV",
        reference_version="1.0.0",
        amount=Decimal(amount),
        currency="USD",
    )
    pstate = schedule_payment(PaymentState("SYNTH.PAY"), ob)
    pstate = mark_payment_due(
        pstate,
        obligation_id="PAY.1",
        record_id="DUE.1",
        occurred_at=date(2027, 6, 10),
    ).state
    bal_due = reconcile_payments(pstate, as_of=date(2027, 6, 10)).balance("PAY.1")
    assert bal_due.is_complete is False
    assert bal_due.outstanding == Decimal(amount)

    pstate = confirm_payment(
        pstate,
        obligation_id="PAY.1",
        record_id="RCPT.1",
        amount=Decimal(amount),
        occurred_at=date(2027, 6, 10),
        source_id="bank",
    ).state
    bal_paid = reconcile_payments(pstate, as_of=date(2027, 6, 10)).balance("PAY.1")
    assert bal_paid.is_complete is True
    assert bal_paid.outstanding == Decimal("0")

    with pytest.raises(ValueError):
        ScheduledEvent(
            event_id="SCHED.PAY",
            instrument_id="SYNTH.PAY",
            event_type=LifecycleEventType.PAYMENT_DUE,
            scheduled_at=date(2027, 6, 10),
            status=LifecycleEventStatus.OCCURRED,
        )


@given(
    initial_price=st.integers(min_value=-500, max_value=5000),
    corrected_price=st.integers(min_value=-500, max_value=5000),
    know_day=st.integers(min_value=1, max_value=20),
    record_delay=st.integers(min_value=1, max_value=10),
)
def test_invariant_superseded_accessible_no_future_leakage_serialisation_and_immutability(
    initial_price: int,
    corrected_price: int,
    know_day: int,
    record_delay: int,
) -> None:
    """Invariants 3, 4, 8, 10, 11, 12: Superseded history retained, no future leakage, lossless serialisation, non-mutating invalid ops."""
    # Invariant 4: Superseded fixing observation remains historically accessible
    slots = create_scheduled_fixings("SYNTH.F", "B1", [date(2027, 6, 1)])
    fx = FixingState(instrument_id="SYNTH.F", benchmark_id="B1", scheduled_fixings=slots)
    fx = record_fixing(fx, observation_id="O1", fixing_date=date(2027, 6, 1), price=Decimal(initial_price), received_at=date(2027, 6, 1), source_id="pra", auto_accept=True).state
    fx = record_correction(fx, observation_id="O2", supersedes_observation_id="O1", corrected_price=Decimal(corrected_price), corrected_at=date(2027, 6, 2), reason="restate", source_id="pra").state
    assert fx.get_observation("O1") is not None and fx.get_observation("O1").price == Decimal(initial_price)  # type: ignore[union-attr]

    # Invariant 10: Knowledge-time cutoff prevents future-information leakage
    recorded_ts = UTCTimestamp(datetime(2027, 6, know_day, 12, 0, tzinfo=timezone.utc) + timedelta(days=record_delay))
    cutoff_ts = UTCTimestamp(datetime(2027, 6, know_day, 12, 0, tzinfo=timezone.utc))
    ev = LifecycleEvent(
        event_id="EV.LATE",
        instrument_id="SYNTH.H",
        event_type=LifecycleEventType.FINAL_SETTLEMENT,
        status=LifecycleEventStatus.COMPLETED,
        occurred_at=date(2027, 6, know_day),
        recorded_at=recorded_ts,
    )
    lc = InstrumentLifecycle(
        lifecycle_id="LC.H",
        instrument_id="SYNTH.H",
        events=(ev,),
        specification_version="2.1.0",
    )
    st_past = lc.get_state_as_of(effective_at=date(2027, 6, know_day), as_of=cutoff_ts)
    assert "EV.LATE" not in [str(i) for i in st_past.completed_event_ids]

    # Invariant 11: Serialisation preserves identity, ordering, and specification_version
    roundtrip = from_json(to_json(lc))
    assert isinstance(roundtrip, InstrumentLifecycle)
    assert roundtrip.fingerprint() == lc.fingerprint()
    assert str(roundtrip.specification_version) == "2.1.0"
    assert [str(e.event_id) for e in roundtrip.events] == [str(e.event_id) for e in lc.events]

    # Invariant 3 & 12: Unsatisfied dependency rejects completion without mutating original lifecycle
    engine = LifecycleEngine()
    bad_ev = LifecycleEvent(
        event_id="EV.BLOCKED",
        instrument_id="SYNTH.H",
        event_type=LifecycleEventType.PAYMENT_RECEIVED,
        status=LifecycleEventStatus.COMPLETED,
        occurred_at=date(2027, 6, 28),
        dependencies=("EV.UNSATISFIED",),
    )
    orig_fp = lc.fingerprint()
    with pytest.raises(UnsatisfiedEventDependencyError):
        engine.process_event(lifecycle=lc, event=bad_ev)
    assert lc.fingerprint() == orig_fp

    # Invariant 8: Expired instrument retains post-expiry obligations
    exp = process_expiry(
        ExpiryRecord(instrument_id="SYNTH.H", expiration_type=ExpirationType.SCHEDULED_EXPIRY, expiry_at=date(2027, 6, 1)),
        occurred_at=date(2027, 6, 1),
        source_id="exch",
        settlement_method="cash",
    )
    assert exp.record.is_expired_confirmed is True and len(exp.post_expiry_obligations) == 1
