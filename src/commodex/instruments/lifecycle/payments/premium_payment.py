"""Option premium due independently of exercise and expiry."""

from .payment_schedule import schedule_payment
from .types import PaymentKind


def schedule_premium_payment(state, obligation, **terms):
    return schedule_payment(state, obligation, kind=PaymentKind.PREMIUM, **terms)
