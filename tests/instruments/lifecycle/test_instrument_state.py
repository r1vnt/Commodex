from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from commodex.instruments.lifecycle import obligations, payments, settlement, state as s
from commodex.instruments.lifecycle.events.corrections import supersede_event
from commodex.instruments.lifecycle.types import LifecycleEvent, LifecycleWindow

DAY = date(2027, 1, 10)
NEXT = DAY + timedelta(days=1)


def initial(**terms):
    return s.InstrumentState(instrument_id="I", **terms)


def event(kind, key="E", day=DAY, **payload):
    return LifecycleEvent(event_id=key, instrument_id="I", event_type=kind, status="completed",
                          occurred_at=day, payload=payload)


def test_independent_dimensions_and_residual_performance():
    view = initial(trading="closed", contractual="matured", pricing="finalised",
                   delivery="in_progress", obligation="outstanding",
                   outstanding_obligation_ids=["A", "B"])
    assert s.is_matured(view) and not s.is_tradeable(view)
    assert s.is_deliverable(view) and s.is_settleable(view)
    assert not s.is_complete(view)
    ended = s.apply_transition(view, "contractual", "terminated")
    assert s.is_terminated(ended) and s.is_deliverable(ended)
    for dimension, target, evidence in (
        ("delivery", "complete", "performance_confirmed"),
        ("payment", "paid", "payment_confirmed"),
        ("settlement", "complete", "settlement_confirmed"),
    ):
        assert target in s.get_blocked_transitions(ended, dimension)
        assert target in s.get_allowed_transitions(ended, dimension, **{evidence: True})
        with pytest.raises(ValueError):
            s.apply_transition(ended, dimension, target)
        ended = s.apply_transition(ended, dimension, target, **{evidence: True})
    assert not s.can_transition(ended, "obligation", "discharged", obligations_resolved=True)
    partial = s.derive_state(ended, [event("discharge", obligation_id="A")])
    assert not s.is_complete(partial)
    done = s.derive_state(partial, [event("discharge", "B", obligation_id="B")])
    assert s.is_complete(done)
    assert s.apply_transition(done, "record", "archived").record == "archived"


def test_exercise_window():
    window = LifecycleWindow(window_id="W", window_type="exercise", start=DAY, end=NEXT)
    option = initial(exercise="eligible", exercise_window=window)
    late = NEXT + timedelta(days=1)
    assert s.is_exercisable(option, at=NEXT)
    assert not s.is_exercisable(option, at=late)
    assert not s.can_transition(option, "exercise", "exercised", at=late)
    assert s.can_transition(option, "exercise", "exercised", at=late, exercise_authorisation="X")
    assert not s.can_transition(initial(), "exercise", "exercised", exercise_authorisation="X")


def test_delisting_and_relisting():
    view = initial(trading="suspended", listing="delisted")
    assert not s.can_transition(view, "trading", "open")
    assert not s.can_transition(view, "listing", "listed")
    listed = s.apply_transition(view, "listing", "listed", relisting_reference="venue decision")
    closing = s.apply_transition(listed, "trading", "close_only")
    assert s.is_tradeable(closing, closing=True)
    assert not s.is_tradeable(closing)
    assert s.is_tradeable(initial(trading="open"))
    assert not s.is_tradeable(initial(trading="open", listing_required=True))


def test_replay_late_correction_with_supersession_and_duplicate():
    original = event("trading_open")
    correction = supersede_event(
        original, new_event_id="REV", reason="wrong day", occurred_at=NEXT,
        recorded_at=datetime(2027, 1, 12, 10, tzinfo=UTC),
    ).replacement_event
    machine = s.InstrumentStateMachine(initial()).apply_event(original)
    assert machine.apply_event(original) is machine
    amended = machine.apply_event(correction)
    assert s.get_state_as_of(amended, DAY).trading == "open"
    assert s.get_state(amended).trading == "open"
    assert amended.events == (original, correction)
    with pytest.raises(ValueError):
        amended.apply_event(replace(original, occurred_at=NEXT))
    with pytest.raises(ValueError):
        amended.apply_event(replace(original, instrument_id="other"))


def test_correction_replays_later_changes():
    machine = s.InstrumentStateMachine(initial()).apply_transition(
        "trading", "open", event_id="A", occurred_at=DAY,
    ).apply_transition("trading", "suspended", event_id="B", occurred_at=NEXT)
    amended = machine.apply_transition(
        "trading", "closed", event_id="C", occurred_at=NEXT, supersedes_event_id="B",
        recorded_at=datetime(2027, 1, 12, 10, tzinfo=UTC),
    )
    assert amended.get_state_as_of(datetime(2027, 1, 12, 9, tzinfo=UTC)).trading == "suspended"
    assert amended.get_state_as_of(datetime(2027, 1, 12, 10, tzinfo=UTC)).trading == "closed"
    assert machine.get_state().trading == "suspended"
    with pytest.raises(ValueError):
        machine.apply_transition("trading", "closed", event_id="X", occurred_at=DAY,
                                 supersedes_event_id="A")


def test_fixings_and_forecasts():
    baseline = initial(mandatory_fixings=["F"])
    final = event("price_determination", "P", NEXT, fixing_event_kind="final_price_confirmed")
    assert not s.can_transition(baseline, "pricing", "finalised")
    with pytest.raises(ValueError):
        s.derive_state(baseline, [final])
    accepted = event("fixing", fixing_id="F", fixing_event_kind="fixing_accepted")
    assert s.derive_state(baseline, [final, accepted]).pricing == "finalised"
    forecast = replace(final, status="scheduled", scheduled_at=NEXT, occurred_at=None)
    assert s.derive_state(baseline, [forecast]) == baseline


def test_multi_payment_reconciliation_and_replay():
    state = payments.PaymentState("I")
    for key in ("A", "B"):
        cash = payments.CashObligation(obligation_id=key, contract_id="C", payer_id="A",
                                       receiver_id="B", due_date=NEXT, amount=100, currency="USD",
                                       convention_id="TEST", reference_version="1")
        state = payments.schedule_payment(state, cash)
    first = payments.confirm_payment(state, obligation_id="A", record_id="1", amount=100,
                                     occurred_at=DAY, source_id="bank")
    second = payments.confirm_payment(first.state, obligation_id="B", record_id="2", amount=100,
                                      occurred_at=NEXT, source_id="bank")
    view = initial(contractual="matured", settlement="not_applicable", pricing="not_applicable")
    machine = s.InstrumentStateMachine(view, (first.event, second.event))
    assert machine.get_state_as_of(DAY) == s.snapshot(view, payments=first.state)
    assert machine.get_state() == s.snapshot(view, payments=second.state)
    assert s.is_complete(machine.get_state())
    assert not s.is_complete(machine.get_state_as_of(DAY))


def cash():
    return payments.CashObligation(obligation_id="O", contract_id="C", payer_id="A", receiver_id="B",
                                   due_date=DAY, amount=100, currency="USD", convention_id="TEST",
                                   reference_version="1")


def test_same_day_invoice_reopens_after_payment():
    terms = dict(obligation_id="O", occurred_at=DAY, source_id="external")
    scheduled = payments.schedule_payment(payments.PaymentState("I"), cash())
    invoice = payments.issue_invoice(scheduled, amount=100, record_id="I", **terms)
    paid = payments.confirm_payment(invoice.state, amount=100, record_id="P", **terms)
    debit = payments.issue_debit_note(paid.state, invoice_id="I", amount=10, record_id="D", **terms)
    assert s.derive_state(initial(), [paid.event, invoice.event]).payment == "paid"
    reopened = s.derive_state(initial(), [paid.event, debit.event, invoice.event])
    assert reopened.payment == "partial"
    assert reopened == s.snapshot(initial(), payments=debit.state)


def test_settlement_creates_obligation_and_waiver_does_not_imply_payment():
    result = settlement.record_cash_settlement(
        settlement.SettlementState(instrument_id="I"), record_id="S",
        dates=settlement.SettlementDateSchedule(settlement_calculation_date=DAY),
        cash_obligations=[cash()], source_id="external",
    )
    linked = obligations.link_settlement_obligations(obligations.ObligationState("I"), result)
    view = s.derive_state(initial(), [result.event])
    assert view.outstanding_obligation_ids == {"O"}
    assert s.snapshot(initial(), settlement=result.state, obligations=linked) == view
    waived = obligations.waive_obligation(linked, "O", event=event("amendment", day=NEXT),
                                          rule_reference="contract")
    after = s.snapshot(view, obligations=waived)
    assert not after.has_outstanding_obligations and after.payment == "pending"


def test_deadline_blocks_late_exercise_even_without_a_window():
    option = initial(exercise="eligible")
    deadline = event("exercise_deadline")
    late = event("exercise", "X", NEXT)
    with pytest.raises(ValueError):
        s.derive_state(option, [deadline, late])
    authorised = replace(late, payload={"exercise_authorisation": "notice"})
    assert s.derive_state(option, [deadline, authorised]).exercise == "exercised"
