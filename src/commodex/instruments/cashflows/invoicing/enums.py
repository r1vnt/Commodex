"""Enumerations for commercial invoicing types, finality, line item kinds, documents, and payment allocations."""

from __future__ import annotations

from enum import StrEnum

__all__ = (
    "InvoiceType",
    "InvoiceFinality",
    "InvoiceLineKind",
    "SupportingDocumentKind",
    "PaymentAllocationStatus",
)


class InvoiceType(StrEnum):
    """Commercial invoice classification supporting physical and service commodity billing lifecycles."""

    COMMERCIAL = "commercial"
    PROVISIONAL = "provisional"
    FINAL = "final"
    CREDIT_NOTE = "credit_note"
    DEBIT_NOTE = "debit_note"
    SERVICE = "service"
    INSTALMENT = "instalment"
    CONSOLIDATED = "consolidated"
    CORRECTED = "corrected"


class InvoiceFinality(StrEnum):
    """Whether an invoice reflects provisional estimates or contractually finalised figures."""

    PROVISIONAL = "provisional"
    FINAL = "final"


class InvoiceLineKind(StrEnum):
    """Granular economic classification of an individual invoice line item."""

    COMMODITY = "commodity"
    SERVICE = "service"
    FREIGHT = "freight"
    STORAGE = "storage"
    PROCESSING = "processing"
    CAPACITY = "capacity"
    INSTALMENT = "instalment"
    DISCOUNT = "discount"
    CREDIT = "credit"
    ADJUSTMENT = "adjustment"
    TRUE_UP = "true_up"
    TAX = "tax"
    DUTY = "duty"
    FEE = "fee"
    PENALTY = "penalty"
    INTEREST = "interest"
    OTHER = "other"


class SupportingDocumentKind(StrEnum):
    """Commercial, operational, assay, customs, or logistics supporting document attached to an invoice."""

    BILL_OF_LADING = "bill_of_lading"
    CERTIFICATE_OF_QUANTITY = "certificate_of_quantity"
    CERTIFICATE_OF_QUALITY = "certificate_of_quality"
    ASSAY_REPORT = "assay_report"
    INSPECTION_CERTIFICATE = "inspection_certificate"
    DELIVERY_CONFIRMATION = "delivery_confirmation"
    METER_TICKET = "meter_ticket"
    WAREHOUSE_RECEIPT = "warehouse_receipt"
    CUSTOMS_DECLARATION = "customs_declaration"
    STATEMENT_OF_FACTS = "statement_of_facts"
    PURCHASE_ORDER = "purchase_order"
    TAX_CERTIFICATE = "tax_certificate"
    OTHER = "other"


class PaymentAllocationStatus(StrEnum):
    """Lifecycle status of an allocation linking a payment to an invoice."""

    PENDING = "pending"
    APPLIED = "applied"
    REVERSED = "reversed"
    DISPUTED = "disputed"
