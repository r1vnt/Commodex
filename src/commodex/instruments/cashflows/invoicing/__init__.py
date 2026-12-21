"""Commercial invoicing separated from contractual obligations and many-to-many payment allocations."""

from __future__ import annotations

from .allocations import (
    InvoiceBalanceSummary,
    InvoicingLedger,
    NoteApplication,
    ObligationBillingSummary,
    ObligationRecord,
    PaymentAllocation,
    PaymentAllocationSummary,
    PaymentRecord,
)
from .builders import (
    CashFlowInvoiceGenerationResult,
    CorrectedInvoiceResult,
    build_commercial_invoice,
    build_consolidated_invoice,
    build_corrected_invoice,
    build_credit_note,
    build_debit_note,
    build_final_invoice,
    build_instalment_invoice,
    build_provisional_invoice,
    build_service_invoice,
    generate_invoice_from_cashflows,
)
from .enums import (
    InvoiceFinality,
    InvoiceLineKind,
    InvoiceType,
    PaymentAllocationStatus,
    SupportingDocumentKind,
)
from .models import (
    Invoice,
    InvoiceLineItem,
    InvoiceRevisionLink,
    ObligationLink,
    PaymentTerms,
    SupportingDocumentReference,
)

__all__ = (
    # enums
    "InvoiceType",
    "InvoiceFinality",
    "InvoiceLineKind",
    "SupportingDocumentKind",
    "PaymentAllocationStatus",
    # models
    "SupportingDocumentReference",
    "PaymentTerms",
    "ObligationLink",
    "InvoiceLineItem",
    "InvoiceRevisionLink",
    "Invoice",
    # builders
    "CorrectedInvoiceResult",
    "CashFlowInvoiceGenerationResult",
    "build_commercial_invoice",
    "build_provisional_invoice",
    "build_final_invoice",
    "build_credit_note",
    "build_debit_note",
    "build_service_invoice",
    "build_instalment_invoice",
    "build_consolidated_invoice",
    "build_corrected_invoice",
    "generate_invoice_from_cashflows",
    # allocations & obligation separation
    "ObligationRecord",
    "PaymentRecord",
    "PaymentAllocation",
    "NoteApplication",
    "InvoiceBalanceSummary",
    "PaymentAllocationSummary",
    "ObligationBillingSummary",
    "InvoicingLedger",
)
