"""Validation for contractual payment conventions."""

from __future__ import annotations

from .enums import PaymentTermType
from .types import PaymentConvention

__all__ = [
    "PaymentValidationError",
    "validate_payment_convention",
]


class PaymentValidationError(ValueError):
    """Structured validation error for contractual payment conventions."""

    def __init__(self, category: str, message: str):
        self.category = category
        super().__init__(f"{category}: {message}")


def validate_payment_convention(
    convention: PaymentConvention,
    *,
    require_calendar_for_business_days: bool = False,
) -> None:
    """Validate term-specific rules and lag configuration on a :class:`PaymentConvention`."""
    if not isinstance(convention, PaymentConvention):
        raise PaymentValidationError("structural", "Expected a PaymentConvention")

    term = convention.term_type
    if term is PaymentTermType.LETTER_OF_CREDIT and convention.letter_of_credit is None:
        raise PaymentValidationError(
            "documentary", "LETTER_OF_CREDIT convention requires letter_of_credit terms"
        )
    if (
        term is PaymentTermType.DOCUMENTARY_COLLECTION
        and convention.documentary_collection is None
    ):
        raise PaymentValidationError(
            "documentary",
            "DOCUMENTARY_COLLECTION convention requires documentary_collection terms",
        )
    if term is PaymentTermType.CASH_AGAINST_DOCUMENTS and convention.cash_against_documents is None:
        raise PaymentValidationError(
            "documentary",
            "CASH_AGAINST_DOCUMENTS convention requires cash_against_documents terms",
        )
    if term is PaymentTermType.INSTALMENT_PAYMENT and convention.instalments is None:
        raise PaymentValidationError(
            "instalments", "INSTALMENT_PAYMENT convention requires an InstalmentScheduleConvention"
        )
    if term is PaymentTermType.DEFERRED_PAYMENT and convention.deferred_payment is None:
        raise PaymentValidationError(
            "deferred", "DEFERRED_PAYMENT convention requires a DeferredPaymentRule"
        )
    if term is PaymentTermType.ADVANCE_PAYMENT and convention.prepayment is None:
        raise PaymentValidationError(
            "prepayment", "ADVANCE_PAYMENT convention requires a PrepaymentRule"
        )

    if (
        require_calendar_for_business_days
        and convention.lag_rule.is_business_day_lag
        and convention.payment_calendar_id is None
    ):
        raise PaymentValidationError(
            "calendar",
            "Business-day payment lag requires an explicit payment_calendar_id",
        )
