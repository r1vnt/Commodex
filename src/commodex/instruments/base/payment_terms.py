"""Contractual payment release conditions shared by spot and forward settlement.

These describe when payment and delivery may be released relative to each
other. No instruction to pay or transfer is sent.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ...core.conventions.payment.documentary import CashAgainstDocumentsRule
from .exceptions import InstrumentValidationError

__all__ = ["CashAgainstDocumentsRule", "PaymentCondition", "SettlementConditions"]


class PaymentCondition(StrEnum):
    AGAINST_DELIVERY = "against_delivery"
    DELIVERY_VERSUS_PAYMENT = "delivery_versus_payment"
    ADVANCE = "advance"
    AFTER_DELIVERY = "after_delivery"
    DOCUMENTS = "documents"
    INSPECTION = "inspection"
    ACCEPTANCE = "acceptance"
    INVOICE = "invoice"
    UNCONDITIONAL = "unconditional"


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementConditions:
    condition: PaymentCondition
    documents: CashAgainstDocumentsRule | None = None

    def __post_init__(self):
        object.__setattr__(self, "condition", PaymentCondition(self.condition))
        if self.documents is not None and not isinstance(self.documents, CashAgainstDocumentsRule):
            raise TypeError("Expected a cash-against-documents rule")
        if self.condition == PaymentCondition.DOCUMENTS and self.documents is None:
            raise InstrumentValidationError("Specify the required documents")

    def release_blocks(self, *, delivered, accepted, inspected, paid, invoiced, supplied_documents, dvp_reference):
        """Return outstanding payment and delivery prerequisites independently."""
        payment, delivery = [], []
        if self.documents:
            payment.extend(doc for doc in self.documents.required_documents if doc not in supplied_documents)
        if self.condition in (PaymentCondition.AGAINST_DELIVERY, PaymentCondition.AFTER_DELIVERY) and not delivered:
            payment.append("delivery")
        if self.condition == PaymentCondition.ACCEPTANCE and not accepted:
            payment.append("acceptance")
        if self.condition == PaymentCondition.INSPECTION and not inspected:
            payment.append("inspection")
        if self.condition == PaymentCondition.INVOICE and not invoiced:
            payment.append("invoice")
        if self.condition == PaymentCondition.ADVANCE and not paid:
            delivery.append("advance_payment")
        if self.condition == PaymentCondition.DELIVERY_VERSUS_PAYMENT and not dvp_reference:
            payment.append("linked_dvp_confirmation")
            delivery.append("linked_dvp_confirmation")
        return tuple(payment), tuple(delivery)
