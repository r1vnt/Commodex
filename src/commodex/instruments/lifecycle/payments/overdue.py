"""Outstanding amounts become overdue strictly after their contractual due point."""

from .payment_schedule import _record
from .types import PaymentEventKind


def overdue_payments(state, *, as_of):
    if as_of is None:
        raise ValueError("An explicit cutoff is required")
    return tuple(b for b in state.reconcile(as_of=as_of).balances if b.overdue)


def mark_payment_overdue(state, *, occurred_at, source_id="payment_schedule", **details):
    return _record(state, PaymentEventKind.PAYMENT_OVERDUE, occurred_at=occurred_at,
                   source_id=source_id, **details)
