"""Record externally supplied invoice adjustment evidence."""

from .payment_schedule import _record
from .types import PaymentEventKind


def adjust_invoice(state, *, obligation_id, record_id, occurred_at, source_id, amount,
        invoice_id, currency=None, evidence_reference=None):
    return _record(state, PaymentEventKind.INVOICE_ADJUSTMENT, obligation_id=obligation_id,
                   record_id=record_id, occurred_at=occurred_at, source_id=source_id,
                   invoice_id=invoice_id, amount=amount, currency=currency, evidence_reference=evidence_reference)
