from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from commodex.core.conventions import settlement as core
from commodex.instruments.lifecycle import obligations as ob, payments, settlement, termination
from commodex.instruments.lifecycle.base import InstrumentLifecycle
from commodex.instruments.lifecycle.events.types import ObservedEvent, ScheduledEvent


def day(n):
    return date(2027, 1, n)


def event(key, kind="cash_settlement", n=1, **data):
    return ObservedEvent(event_id=key, instrument_id="I", event_type=kind, occurred_at=day(n),
                         source_id="source", payload=data).to_lifecycle_event()


TERMS = dict(contract_id="C", payer_id="A", receiver_id="B", due_date=day(5),
             convention_id="TEST", reference_version="1")
CASH = core.CashObligation(**TERMS, obligation_id="CASH", amount=100, currency="USD")
PHYSICAL = core.PhysicalObligation(
    **TERMS, obligation_id="DEL", quantity=10, quantity_unit="tonne", commodity_id="X",
    delivery_location="HUB", delivery_period=core.SettlementPeriod(day(1), day(6)),
)


def linked(item=CASH, **options):
    return ob.link_obligation(ob.ObligationState("I"), item, event=event("CREATE"), **options)


def test_core_records_and_settlement_creation():
    assert ob.CashObligation is core.CashObligation
    assert ob.PhysicalObligation is core.PhysicalObligation
    result = settlement.record_cash_settlement(
        settlement.SettlementState(instrument_id="I"), record_id="SET",
        dates=settlement.SettlementDateSchedule(settlement_calculation_date=day(1)),
        cash_obligations=[CASH], source_id="source",
    )
    state = ob.link_settlement_obligations(ob.ObligationState("I"), result)
    link, = ob.get_obligations(state, event_id=result.event.event_id)
    assert link.obligation is CASH
    assert link.status == ob.ObligationStatus.PENDING
    assert ob.get_due_obligations(state, as_of=day(4)) == ()
    assert ob.get_due_obligations(state, as_of=day(5))[0].status == ob.ObligationStatus.DUE
    assert ob.get_overdue_obligations(state, as_of=day(5)) == ()
    assert ob.get_overdue_obligations(state, as_of=day(6))[0].status == ob.ObligationStatus.OVERDUE
    with pytest.raises(ValueError, match="Duplicate"):
        ob.link_settlement_obligations(state, result)


def test_cash_partial_then_full_and_historical_visibility():
    pay = payments.schedule_payment(payments.PaymentState("I"), CASH)
    partial = payments.record_partial_payment(pay, record_id="PART", source_id="bank",
                                              occurred_at=day(3), amount=25, obligation_id="CASH")
    state = ob.record_partial_discharge(linked(), "CASH", event=partial.event)
    assert state.get("CASH").status == ob.ObligationStatus.PARTIALLY_DISCHARGED
    assert ob.get_residual_amount(state, "CASH") == 75
    with pytest.raises(ValueError, match="Duplicate"):
        ob.record_partial_discharge(state, "CASH", event=partial.event)
    full = payments.confirm_payment(partial.state, record_id="FULL", source_id="bank",
                                    occurred_at=day(5), amount=75, obligation_id="CASH")
    late = replace(full.event, recorded_at=datetime(2027, 1, 8, tzinfo=UTC))
    done = ob.record_discharge(state, "CASH", event=late)
    assert ob.get_residual_amount(done, "CASH", as_of=day(2)) == 100
    assert ob.get_residual_amount(done, "CASH", as_of=day(7)) == 75
    assert ob.get_residual_amount(done, "CASH") == 0
    assert ob.get_obligations(done, event_id=late.event_id)[0].obligation is CASH
    assert ob.are_all_obligations_discharged(done)
    assert not ob.are_all_obligations_discharged(state)


def test_physical_units_and_independent_balances():
    state = ob.link_obligation(linked(), PHYSICAL, event=event("CREATE"))
    state = ob.record_partial_discharge(state, "DEL", event=event("PART", "partial_delivery", 2),
                                        quantity=2500, quantity_unit="kg")
    assert ob.get_residual_quantity(state, "DEL") == Decimal("7.5")
    assert ob.get_residual_amount(state, "CASH") == 100
    with pytest.raises(ValueError, match="balance"):
        ob.record_partial_discharge(state, "DEL", event=event("BAD", "partial_delivery", 3), quantity=8)
    done = ob.record_discharge(state, "DEL", event=event("LAST", "discharge", 4))
    report = ob.reconcile_obligations(done)
    assert report.resolved == (done.get("DEL"),)
    assert report.outstanding == (done.get("CASH"),)


def test_contingent_waiver_and_cancellation():
    state = linked(condition_id="EX")
    assert not ob.get_due_obligations(state, as_of=day(10))
    assert not ob.are_all_obligations_discharged(state)
    with pytest.raises(ValueError, match="contingency"):
        ob.record_discharge(state, "CASH", event=event("P", "payment_received", 3))
    activated = ob.activate_obligation(state, "CASH", condition_id="EX", event=event("EX", "exercise", 2))
    part = ob.record_partial_discharge(activated, "CASH", amount=20, event=event("P", "payment_received", 3))
    waived = ob.waive_obligation(part, "CASH", event=event("W", "amendment", 4), rule_reference="W1")
    assert ob.get_residual_amount(waived, "CASH", as_of=day(3)) == 80
    assert ob.get_residual_amount(waived, "CASH") == 0
    assert waived.get("CASH").status == ob.ObligationStatus.WAIVED
    cancelled = ob.cancel_obligation(state, "CASH", event=event("L", "lapse", 4), rule_reference="L1")
    assert ob.are_all_obligations_discharged(cancelled)
    with pytest.raises(ValueError, match="resolved"):
        ob.record_discharge(waived, "CASH", event=event("P2", "payment_received", 5))


def test_document_position_and_entitlement_evidence():
    state = ob.link_documentary_obligation(ob.ObligationState("I"), core.DocumentaryRequirement("assay"),
                                            event=event("E"), obligation_id="DOC", due_date=day(5))
    state = ob.link_position_creation(state, event=event("E"), obligation_id="POS",
                                      due_date=day(5), role="buyer")
    state = ob.link_entitlement(state, PHYSICAL, event=event("E"), mechanism="registry_transfer")
    with pytest.raises(ValueError, match="documentary"):
        ob.record_discharge(state, "DOC", event=event("D", "delivery_notice"))
    state = ob.record_discharge(state, "DOC", event=event("D", "delivery_notice", 2,
                                                         document_category="assay", document_id="CERT"))
    state = ob.record_discharge(state, "POS", event=event("P", "position_creation", 2))
    with pytest.raises(ValueError, match="entitlement"):
        ob.record_discharge(state, "DEL", event=event("T", "physical_settlement", 3))
    state = ob.record_discharge(state, "DEL", event=event("T", "physical_settlement", 3,
                                                         entitlement_reference="REG", outstanding_quantity=0))
    assert ob.are_all_obligations_discharged(state)


def test_failed_and_disputed_keep_residual():
    failed = ob.record_failure(linked(), "CASH", event=event("FAIL", "payment_failure", 5))
    assert failed.get("CASH").status == ob.ObligationStatus.FAILED
    disputed = ob.dispute_obligation(failed, "CASH", event=event("DISPUTE", "amendment", 6))
    assert ob.get_overdue_obligations(disputed, as_of=day(7))[0].status == ob.ObligationStatus.DISPUTED
    assert ob.get_residual_amount(disputed, "CASH") == 100


def test_completion_depends_on_resolved_evidence():
    original = linked()
    lifecycle = InstrumentLifecycle(lifecycle_id="L", instrument_id="I", obligations=original,
                                    events=[event("COMPLETE", "completion", 3)])
    assert not lifecycle.is_complete()
    resolved = ob.record_discharge(original, "CASH", event=event("PAID", "payment_received", 5))
    done = replace(lifecycle, obligations=resolved)
    assert done.is_complete() and not done.is_complete(as_of=day(4))
    assert lifecycle.fingerprint() != done.fingerprint()
    ended = termination.TerminationState(instrument_id="I", contract_id="C", contractual_end=day(2),
                                         obligations=(CASH,), linked_obligations=original)
    ended = termination.natural_termination(ended, record_id="END", occurred_at=day(2), source_id="ops").state
    assert not termination.can_complete(ended)
    updated = replace(ended, linked_obligations=resolved)
    assert termination.can_complete(updated)
    with pytest.raises(ValueError, match="Unresolved"):
        termination.complete_contract(updated, record_id="DONE", occurred_at=day(4), source_id="ops")
    assert termination.complete_contract(updated, record_id="DONE", occurred_at=day(5),
                                         source_id="ops").state.is_complete


def test_reject_schedules_mismatches_and_inexact_values():
    scheduled = ScheduledEvent(event_id="DUE", instrument_id="I", event_type="payment_due", scheduled_at=day(5))
    with pytest.raises(ValueError):
        ob.record_discharge(linked(), "CASH", event=scheduled)
    for data in ({"currency": "EUR"}, {"obligation_id": "X"}, {"amount": 90}):
        with pytest.raises(ValueError):
            ob.record_discharge(linked(), "CASH", event=event("BAD", "payment_received", 6, **data))
    with pytest.raises(TypeError):
        ob.record_partial_discharge(linked(), "CASH", amount=0.1, event=event("P", "payment_received"))
    with pytest.raises(ValueError):
        ob.record_discharge(linked(), "CASH", event=replace(event("P", "payment_received"), instrument_id="J"))


def test_receipt_cannot_be_spent_twice_and_end_of_delivery_is_not_discharge():
    state = ob.link_obligation(linked(), replace(CASH, obligation_id="OTHER"), event=event("CREATE"))
    receipt = event("PAID", "payment_received", 2, amount=100)
    updated = ob.record_discharge(state, "CASH", event=receipt)
    with pytest.raises(ValueError, match="Duplicate discharge"):
        ob.record_discharge(updated, "OTHER", event=receipt)
    with pytest.raises(ValueError, match="milestone"):
        ob.record_discharge(linked(PHYSICAL), "DEL", event=event("END", "delivery_end", 4))
