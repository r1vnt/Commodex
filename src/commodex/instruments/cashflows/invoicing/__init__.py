"""Commercial invoicing separated from contractual obligations and many-to-many payment allocations."""

from __future__ import annotations

from .adjustments import (
    AdjustmentKind,
    InvoiceAdjustment,
    adjustment_lines,
    adjustments_total,
    settle_adjustments,
)
from .allocation import (
    AllocationStrategy,
    allocate_payment,
    eligible_invoices,
    plan_payment_allocation,
)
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
from .credit_notes import apply_note, credit_note_for_invoice, note_remaining
from .debit_notes import apply_debit_note, debit_note_for_invoice
from .enums import (
    InvoiceFinality,
    InvoiceLineKind,
    InvoiceType,
    PaymentAllocationStatus,
    SupportingDocumentKind,
)
from .final_invoices import (
    FinalInvoiceResult,
    TrueUpBreakdown,
    TrueUpDirection,
    build_final_from_provisionals,
    compute_true_up,
)
from .invoices import (
    NOTE_TYPES,
    AgingBucket,
    InvoiceAging,
    InvoiceIssue,
    IssueLevel,
    active_invoices,
    age_invoices,
    days_past_due,
    invoice_lineage,
    invoices_for_obligation,
    validate_invoice,
)
from .line_items import (
    CHARGE_KINDS,
    charge_line,
    commodity_line,
    credit_line,
    discount_line,
    line_totals_by_kind,
    renumber_lines,
    scale_line_item,
    tax_line,
)
from .models import (
    Invoice,
    InvoiceLineItem,
    InvoiceRevisionLink,
    ObligationLink,
    PaymentTerms,
    SupportingDocumentReference,
)

from .prepayments import (
    PrepaymentBalance,
    apply_prepayments,
    prepayment_balances,
    unapplied_payments,
)
from .provisional_invoices import (
    build_provisional_from_estimate,
    finalised_provisional_ids,
    open_provisional_invoices,
    provisional_exposure,
    provisional_percentage_of,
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
    # line items
    "CHARGE_KINDS",
    "commodity_line",
    "charge_line",
    "tax_line",
    "discount_line",
    "credit_line",
    "scale_line_item",
    "renumber_lines",
    "line_totals_by_kind",
    # invoice queries & checks
    "NOTE_TYPES",
    "IssueLevel",
    "InvoiceIssue",
    "AgingBucket",
    "InvoiceAging",
    "active_invoices",
    "invoices_for_obligation",
    "invoice_lineage",
    "validate_invoice",
    "days_past_due",
    "age_invoices",
    # provisional & final
    "provisional_percentage_of",
    "build_provisional_from_estimate",
    "finalised_provisional_ids",
    "open_provisional_invoices",
    "provisional_exposure",
    "TrueUpDirection",
    "TrueUpBreakdown",
    "FinalInvoiceResult",
    "compute_true_up",
    "build_final_from_provisionals",
    # notes & adjustments
    "credit_note_for_invoice",
    "debit_note_for_invoice",
    "note_remaining",
    "apply_note",
    "apply_debit_note",
    "AdjustmentKind",
    "InvoiceAdjustment",
    "adjustments_total",
    "adjustment_lines",
    "settle_adjustments",
    # payment allocation & prepayments
    "AllocationStrategy",
    "eligible_invoices",
    "plan_payment_allocation",
    "allocate_payment",
    "PrepaymentBalance",
    "unapplied_payments",
    "prepayment_balances",
    "apply_prepayments",
)
