"""Failure evidence leaves the outstanding amount unchanged."""

from .payment_schedule import _record
from .types import PaymentEventKind


def record_payment_failure(state, *, reason, **evidence):
    return _record(state, PaymentEventKind.PAYMENT_FAILURE, reason=reason, **evidence)
