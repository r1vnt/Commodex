"""A due milestone is separate from a receipt."""

from .payment_schedule import _record


def mark_payment_due(state, *, obligation_id, occurred_at, source_id="payment_schedule", **details):
    return _record(state, state.schedule(obligation_id).due_kind, obligation_id=obligation_id,
                   occurred_at=occurred_at, source_id=source_id, **details)
