"""Payment schedules consume Core cash obligations with already resolved due dates."""

from dataclasses import replace

from ..enums import LifecycleEventStatus as Status, LifecycleEventType as Event
from ..events.types import ObservedEvent, ScheduledEvent
from .types import (
    PaymentActionResult, PaymentEventKind as Kind, PaymentKind, PaymentRecord, PaymentSchedule,
    PaymentState,
)

_EVENTS = {
    Kind.INVOICE_ISSUED: Event.FINAL_INVOICE,
    Kind.PROVISIONAL_INVOICE: Event.PROVISIONAL_INVOICE,
    Kind.FINAL_INVOICE: Event.FINAL_INVOICE,
    Kind.INVOICE_ADJUSTMENT: Event.INVOICE_ADJUSTMENT,
    Kind.CREDIT_NOTE: Event.INVOICE_ADJUSTMENT,
    Kind.DEBIT_NOTE: Event.INVOICE_ADJUSTMENT,
    Kind.PREMIUM_DUE: Event.PREMIUM_PAYMENT,
    Kind.INSTALMENT_DUE: Event.PAYMENT_DUE,
    Kind.PAYMENT_DUE: Event.PAYMENT_DUE,
    Kind.PAYMENT_OVERDUE: Event.PAYMENT_DUE,
    Kind.PREPAYMENT: Event.PAYMENT_RECEIVED,
    Kind.PARTIAL_PAYMENT: Event.PAYMENT_RECEIVED,
    Kind.PAYMENT_CONFIRMED: Event.PAYMENT_RECEIVED,
    Kind.REFUND_CONFIRMED: Event.PAYMENT_RECEIVED,
    Kind.PAYMENT_FAILURE: Event.PAYMENT_FAILURE,
    Kind.FINAL_TRUE_UP: Event.TRUE_UP,
}


def payment_state_from_settlement(settlement) -> PaymentState:
    """Start tracking active, undischarged monetary obligations from settlement."""
    from ..settlement.types import SettlementLifecycleEventKind, SettlementLifecycleStatus, SettlementState

    if not isinstance(settlement, SettlementState):
        raise TypeError("Expected SettlementState")
    schedules = []
    for record in settlement.active_records():
        if record.status in (SettlementLifecycleStatus.CONFIRMED, SettlementLifecycleStatus.COMPLETED):
            continue
        premium = record.event_kind == SettlementLifecycleEventKind.OPTION_PREMIUM_SETTLEMENT
        for obligation in record.cash_obligations:
            schedules.append(PaymentSchedule(
                obligation, kind=PaymentKind.PREMIUM if premium else PaymentKind.PAYMENT,
                invoice_required=record.is_provisional,
            ))
    return PaymentState(settlement.instrument_id, tuple(schedules))


def schedule_payment(state, obligation, **terms):
    schedule = PaymentSchedule(obligation, **terms)
    return replace(state, schedules=(*state.schedules, schedule))


def scheduled_payment_events(state):
    return tuple(ScheduledEvent(
        event_id=f"PAY:SCHEDULE:{item.obligation_id}", instrument_id=state.instrument_id,
        event_type=_EVENTS[item.due_kind], scheduled_at=item.due_at,
        payload={"obligation_id": item.obligation_id, "payment_event_kind": item.due_kind.value,
                 "currency": item.obligation.currency, "amount": item.obligation.amount},
    ).to_lifecycle_event() for item in state.schedules)


def _record(state, kind, *, obligation_id, record_id, occurred_at, source_id,
            amount=None, currency=None, evidence_reference=None, reason=None, invoice_id=None):
    schedule = state.schedule(obligation_id)
    record = PaymentRecord(
        obligation_id=obligation_id, record_id=record_id, kind=kind, occurred_at=occurred_at,
        source_id=source_id, amount=amount, reason=reason, invoice_id=invoice_id,
        currency=schedule.obligation.currency if currency is None else currency,
        evidence_reference=evidence_reference,
    )
    updated = replace(state, records=(*state.records, record))
    status = Status.OCCURRED
    if kind in (schedule.due_kind, Kind.PAYMENT_OVERDUE):
        status = Status.DUE
    elif kind == Kind.PAYMENT_FAILURE:
        status = Status.FAILED
    # Publish only this obligation's balance. Other schedules may contain later facts.
    balance = updated.reconcile().balance(obligation_id)
    event = ObservedEvent(
        event_id=f"PAY:RECORD:{record.record_id}", instrument_id=state.instrument_id,
        event_type=_EVENTS[kind], occurred_at=record.occurred_at, status=status,
        source_id=record.source_id, evidence_reference=record.evidence_reference,
        payload={"payment_event_kind": kind.value, "record_id": record.record_id,
                 "payment_obligation_ids": tuple(s.obligation_id for s in updated.schedules),
                 "payment_sequence": len(updated.records),
                 "payment_complete": balance.is_complete,
                 "payment_overdue": balance.overdue,
                 "net_confirmed": balance.net_confirmed,
                 "obligation_id": obligation_id, "contract_id": schedule.obligation.contract_id,
                 "amount": record.amount, "currency": record.currency,
                 "invoice_id": record.invoice_id, "reason": record.reason},
    ).to_lifecycle_event()
    return PaymentActionResult(updated, event, record)
