"""Payment-by-payment history of an obligation, with the running balance after each step.

:func:`payment_history` replays one obligation's allocation entries (receipts
and reversals) from an :class:`~.allocation.AllocationResult`, starting from
its effective due amount. :func:`partially_paid` returns the history of
every obligation that is partly paid. A balance below zero means overpaid:
it is shown, never floored at zero.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..enums import PaymentStatus
from ..identifiers import CurrencyCode, PaymentId
from .allocation import AllocationResult
from .allocations import allocations_by_obligation

__all__ = (
    "PartialPaymentHistory",
    "PaymentStep",
    "partially_paid",
    "payment_history",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentStep:
    """One receipt (positive) or reversal (negative) and the balance left after it."""

    allocation_id: str
    event_id: str
    payment_id: PaymentId
    signed_amount: Decimal
    balance_after: Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class PartialPaymentHistory:
    """An obligation's payments in order, from its effective due amount to what is left."""

    obligation_key: str
    currency: CurrencyCode
    effective_due_amount: Decimal
    payment_status: PaymentStatus
    steps: tuple[PaymentStep, ...]

    @property
    def outstanding_amount(self) -> Decimal:
        return self.steps[-1].balance_after if self.steps else self.effective_due_amount

    @property
    def paid_amount(self) -> Decimal:
        return self.effective_due_amount - self.outstanding_amount

    @property
    def receipt_count(self) -> int:
        return sum(1 for s in self.steps if s.signed_amount > _ZERO)

    @property
    def paid_ratio(self) -> Decimal | None:
        """Share of the effective due amount paid so far, or None when nothing was due."""
        if self.effective_due_amount == _ZERO:
            return None
        return self.paid_amount / self.effective_due_amount


def payment_history(result: AllocationResult, obligation_key: str) -> PartialPaymentHistory:
    """The step-by-step history of one obligation. Unknown keys raise ``KeyError``."""
    entries = allocations_by_obligation(result)
    if obligation_key not in result.positions:
        raise KeyError(f"Unknown obligation_key {obligation_key!r}")
    pos = result.positions[obligation_key]
    balance = pos.effective_due_amount
    steps = []
    for e in entries[obligation_key]:
        balance -= e.signed_amount
        steps.append(PaymentStep(allocation_id=e.allocation_id, event_id=e.event_id, payment_id=e.payment_id,
                                 signed_amount=e.signed_amount, balance_after=balance))
    return PartialPaymentHistory(obligation_key=obligation_key, currency=pos.currency,
                                 effective_due_amount=pos.effective_due_amount,
                                 payment_status=pos.payment_status, steps=tuple(steps))


def partially_paid(result: AllocationResult) -> tuple[PartialPaymentHistory, ...]:
    """Histories of every partly paid obligation, in position order."""
    return tuple(
        payment_history(result, k)
        for k, pos in result.positions.items()
        if pos.payment_status is PaymentStatus.PARTIALLY_PAID
    )
