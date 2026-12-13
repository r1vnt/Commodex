from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.core.conventions.payment import PaymentLagRule
from commodex.instruments.lifecycle.enums import LifecycleEventStatus, LifecycleEventType
from commodex.instruments.lifecycle import payments as p
from commodex.instruments.lifecycle.settlement import (
    SettlementDateSchedule, SettlementState, record_option_premium_settlement,
)

DUE = date(2027, 1, 10)
BEFORE = DUE - timedelta(days=2)
AFTER = DUE + timedelta(days=1)
CASH = p.CashObligation(
    obligation_id="O", contract_id="C", payer_id="BUYER", receiver_id="SELLER",
    due_date=DUE, amount=100, currency="USD", convention_id="TEST", reference_version="1",
)


def start(**terms):
    return p.schedule_payment(p.PaymentState("I"), CASH, **terms)


def evidence(record_id, day=DUE):
    return dict(obligation_id="O", occurred_at=day, record_id=record_id, source_id="external")


def test_provisional_payment_stays_open_after_delivery_and_final_replaces_total():
    original = start(invoice_required=True)
    first = p.issue_provisional_invoice(original, amount=80, **evidence("INV1", BEFORE))
    paid = p.confirm_payment(first.state, amount=80, **evidence("TRANSFER"))
    assert paid.state.reconcile().balance("O").outstanding == 0
    assert not paid.state.is_complete
    final = p.issue_final_invoice(paid.state, amount=110, **evidence("INV2", AFTER))
    assert final.state.reconcile().balance("O").true_up_pending
    result = p.record_final_true_up(final.state, **evidence("DIFF", AFTER))
    assert result.record.amount == 30
    assert result.event.event_type == LifecycleEventType.TRUE_UP
    assert result.state.reconcile().balance("O").outstanding == 30
    with pytest.raises(ValueError, match="True-up"):
        p.record_final_true_up(result.state, **evidence("DOUBLE", AFTER))
    closed = p.confirm_payment(result.state, amount=30, **evidence("BALANCE", AFTER))
    assert closed.state.is_complete
    assert closed.state.reconcile(as_of=DUE).balance("O").invoice_pending
    assert original.records == ()


def test_refund_and_prepayment():
    prepaid = p.record_prepayment(start(), amount=100, **evidence("ADVANCE", BEFORE))
    first = p.issue_provisional_invoice(prepaid.state, amount=100, **evidence("INV1"))
    final = p.issue_final_invoice(first.state, amount=90, **evidence("INV2"))
    result = p.record_final_true_up(final.state, **evidence("DIFF"))
    assert result.record.amount == -10
    assert result.state.reconcile().balance("O").refund_due == 10
    assert not result.state.is_complete
    assert p.confirm_refund(result.state, amount=10, **evidence("RETURN")).state.is_complete


def test_notes_can_reopen_an_invoice():
    issued = p.issue_invoice(start(), amount=100, **evidence("DOC"))
    credit = p.issue_credit_note(issued.state, invoice_id="DOC", amount=5, **evidence("CR"))
    adjusted = p.adjust_invoice(credit.state, invoice_id="DOC", amount=-2, **evidence("ADJ"))
    paid = p.confirm_payment(adjusted.state, amount=93, **evidence("BANK"))
    assert paid.state.is_complete
    debit = p.issue_debit_note(paid.state, invoice_id="DOC", amount=4, **evidence("DR"))
    assert debit.state.reconcile().balance("O").outstanding == 4
    with pytest.raises(ValueError, match="invoice"):
        p.issue_credit_note(debit.state, invoice_id="OTHER", amount=1, **evidence("BAD"))


def test_scheduled_due_failed_partial_and_overdue():
    scheduled = start()
    event, = p.scheduled_payment_events(scheduled)
    assert event.status == LifecycleEventStatus.SCHEDULED and event.occurred_at is None
    due = p.mark_payment_due(scheduled, **evidence("DUE"))
    failed = p.record_payment_failure(due.state, reason="rejected", **evidence("FAIL"))
    assert failed.event.status == LifecycleEventStatus.FAILED
    assert failed.state.reconcile().balance("O").outstanding == 100
    part = p.record_partial_payment(failed.state, amount=Decimal("49.97"), **evidence("PART"))
    assert p.overdue_payments(part.state, as_of=DUE) == ()
    late, = p.overdue_payments(part.state, as_of=AFTER)
    assert late.outstanding == Decimal("50.03")
    flag = p.mark_payment_overdue(part.state, **evidence("LATE", AFTER))
    assert flag.event.payload["payment_event_kind"] == "payment_overdue"
    done = p.confirm_payment(flag.state, amount=late.outstanding, evidence_reference="BANK:123",
                             **evidence("RETRY", AFTER))
    assert done.state.is_complete
    assert not p.overdue_payments(done.state, as_of=AFTER)
    assert done.event.payload["evidence_reference"] == "BANK:123"


def test_premium_from_settlement():
    settlement = record_option_premium_settlement(
        SettlementState(instrument_id="I"), record_id="PREM", cash_obligations=[CASH],
        dates=SettlementDateSchedule(settlement_due_date=DUE),
    )
    state = p.payment_state_from_settlement(settlement.state)
    assert state == p.schedule_premium_payment(p.PaymentState("I"), CASH)
    result = p.mark_payment_due(state, **evidence("PREM"))
    assert result.record.kind == p.PaymentEventKind.PREMIUM_DUE
    assert not result.state.is_complete


def test_instalment_rounding_and_independent_due_dates():
    convention = p.InstalmentScheduleConvention([
        p.InstalmentMilestone(key, Decimal("0.5"), "trade_date", PaymentLagRule())
        for key in ("A", "B")
    ])
    parent = replace(CASH, amount=Decimal("100.01"))
    state = p.schedule_instalments(p.PaymentState("I"), parent, convention,
                                   due_dates={"A": DUE, "B": AFTER})
    assert [s.obligation.amount for s in state.schedules] == [Decimal("50.01"), Decimal("50")]
    assert len(p.overdue_payments(state, as_of=AFTER)) == 1
    result = p.mark_payment_due(state, record_id="M", obligation_id="O:A", occurred_at=DUE)
    assert result.record.kind == p.PaymentEventKind.INSTALMENT_DUE
    with pytest.raises(ValueError, match="original"):
        p.schedule_payment(state, parent)


def test_precise_deadlines_and_duplicate_evidence():
    at = datetime(2027, 1, 10, 15, tzinfo=UTC)
    state = start(due_at=at)
    assert not p.overdue_payments(state, as_of=at)
    assert p.overdue_payments(state, as_of=at + timedelta(seconds=1))
    with pytest.raises(TypeError, match="implicitly"):
        p.overdue_payments(state, as_of=DUE)
    part = p.record_partial_payment(state, amount=20, **evidence("A", at))
    with pytest.raises(ValueError, match="Duplicate"):
        p.confirm_payment(part.state, amount=20, **evidence("A", at))


@pytest.mark.parametrize("action,options", [
    (p.confirm_payment, {"amount": 101}),
    (p.confirm_payment, {"amount": 1, "currency": "EUR"}),
    (p.record_partial_payment, {"amount": 100}),
    (p.record_prepayment, {"amount": 1}),
    (p.confirm_payment, {"amount": Decimal("NaN")}),
    (p.mark_payment_overdue, {}),
    (p.record_payment_failure, {"reason": " "}),
])
def test_invalid_evidence(action, options):
    with pytest.raises(ValueError):
        action(start(), **evidence("BAD"), **options)
