"""Enumerations for settlement payment events, allocation strategies, and reconciliation classifications."""

from __future__ import annotations

from enum import StrEnum

__all__ = (
    "PaymentEventKind",
    "AllocationStrategy",
    "ReconciliationClassification",
    "PaymentLifecycleState",
)


class PaymentEventKind(StrEnum):
    """External monetary settlement lifecycle events."""

    PAYMENT_INSTRUCTED = "payment_instructed"
    PAYMENT_INITIATED = "payment_initiated"
    PAYMENT_CONFIRMED = "payment_confirmed"
    PARTIAL_PAYMENT = "partial_payment"
    PAYMENT_FAILED = "payment_failed"
    PAYMENT_REJECTED = "payment_rejected"
    PAYMENT_REVERSED = "payment_reversed"
    PAYMENT_RETURNED = "payment_returned"
    PAYMENT_DISPUTED = "payment_disputed"
    PAYMENT_CANCELLED = "payment_cancelled"
    PAYMENT_CORRECTED = "payment_corrected"

    @property
    def is_executed_receipt(self) -> bool:
        """True only for events evidencing confirmed monetary execution."""
        return self in {
            PaymentEventKind.PAYMENT_CONFIRMED,
            PaymentEventKind.PARTIAL_PAYMENT,
            PaymentEventKind.PAYMENT_CORRECTED,
        }

    @property
    def is_reversal_or_return(self) -> bool:
        """True for events unwinding a previously confirmed monetary transfer."""
        return self in {
            PaymentEventKind.PAYMENT_REVERSED,
            PaymentEventKind.PAYMENT_RETURNED,
        }


class AllocationStrategy(StrEnum):
    """Supported rules for allocating monetary payments against due obligations."""

    SPECIFIC_CASHFLOW = "specific_cashflow"
    SPECIFIC_INVOICE = "specific_invoice"
    PROPORTIONAL = "proportional"
    OLDEST_FIRST = "oldest_first"
    CONTRACTUAL_PRIORITY = "contractual_priority"
    EXPLICIT_USER = "explicit_user"


class ReconciliationClassification(StrEnum):
    """Detailed reconciliation outcomes comparing external payment evidence against expected obligations."""

    FULLY_MATCHED = "fully_matched"
    PARTIALLY_MATCHED = "partially_matched"
    UNMATCHED = "unmatched"
    DUPLICATE = "duplicate"
    OVERPAID = "overpaid"
    UNDERPAID = "underpaid"
    CURRENCY_MISMATCH = "currency_mismatch"
    AMOUNT_MISMATCH = "amount_mismatch"
    DATE_MISMATCH = "date_mismatch"
    COUNTERPARTY_MISMATCH = "counterparty_mismatch"
    DISPUTED = "disputed"
    REVERSED = "reversed"


class PaymentLifecycleState(StrEnum):
    """Where one payment (all events sharing a payment id) stands after its events are replayed."""

    PENDING = "pending"
    PARTIALLY_SETTLED = "partially_settled"
    SETTLED = "settled"
    FAILED = "failed"
    CANCELLED = "cancelled"
    REVERSED = "reversed"
