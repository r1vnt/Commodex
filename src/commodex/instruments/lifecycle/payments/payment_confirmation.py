"""Record externally supplied payment confirmation evidence."""

from .payment_schedule import _record
from .types import PaymentEventKind


def confirm_payment(state, *, obligation_id, record_id, occurred_at, source_id, amount,
        currency=None, evidence_reference=None):
    return _record(state, PaymentEventKind.PAYMENT_CONFIRMED, obligation_id=obligation_id,
                   record_id=record_id, occurred_at=occurred_at, source_id=source_id,
                   amount=amount, currency=currency, evidence_reference=evidence_reference)


def confirm_refund(state, *, obligation_id, record_id, occurred_at, source_id, amount,
        currency=None, evidence_reference=None):
    return _record(state, PaymentEventKind.REFUND_CONFIRMED, obligation_id=obligation_id,
                   record_id=record_id, occurred_at=occurred_at, source_id=source_id,
                   amount=amount, currency=currency, evidence_reference=evidence_reference)
