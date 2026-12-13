"""Record externally supplied final invoice evidence."""

from .payment_schedule import _record
from .types import PaymentEventKind


def issue_invoice(state, *, obligation_id, record_id, occurred_at, source_id, amount,
        currency=None, evidence_reference=None):
    return _record(state, PaymentEventKind.INVOICE_ISSUED, obligation_id=obligation_id,
                   record_id=record_id, occurred_at=occurred_at, source_id=source_id,
                   amount=amount, currency=currency, evidence_reference=evidence_reference)


def issue_final_invoice(state, *, obligation_id, record_id, occurred_at, source_id, amount,
        currency=None, evidence_reference=None):
    return _record(state, PaymentEventKind.FINAL_INVOICE, obligation_id=obligation_id,
                   record_id=record_id, occurred_at=occurred_at, source_id=source_id,
                   amount=amount, currency=currency, evidence_reference=evidence_reference)
