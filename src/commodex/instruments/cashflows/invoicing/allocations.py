"""Strict separation of contractual obligations, commercial invoices, and many-to-many payment allocations."""

from __future__ import annotations

from .. import exceptions as errors

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..base import CashFlow
from ..enums import PaymentStatus, RecordStatus, SettlementMethod
from ..identifiers import (
    CashFlowId,
    CurrencyCode,
    InstrumentId,
    InvoiceId,
    ObligationId,
    PaymentId,
)
from ..money import _exact_decimal
from ..references import PartyReference
from .enums import InvoiceType, PaymentAllocationStatus
from .models import Invoice

__all__ = (
    "ObligationRecord",
    "PaymentRecord",
    "PaymentAllocation",
    "NoteApplication",
    "InvoiceBalanceSummary",
    "PaymentAllocationSummary",
    "ObligationBillingSummary",
    "InvoicingLedger",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObligationRecord:
    """Registered contractual monetary obligation tracked independently from billing invoices and cash payments."""

    obligation_id: ObligationId
    instrument_id: InstrumentId
    currency: CurrencyCode
    amount: Decimal | None
    cashflow_ids: tuple[CashFlowId, ...] = ()
    description: str | None = None

    def __post_init__(self) -> None:
        oid = (
            self.obligation_id
            if isinstance(self.obligation_id, ObligationId)
            else ObligationId(str(self.obligation_id))
        )
        iid = (
            self.instrument_id
            if isinstance(self.instrument_id, InstrumentId)
            else InstrumentId(str(self.instrument_id))
        )
        curr = self.currency if isinstance(self.currency, CurrencyCode) else CurrencyCode(str(self.currency))
        amt = _exact_decimal(self.amount, "ObligationRecord.amount") if self.amount is not None else None
        cfids = tuple(
            cfid if isinstance(cfid, CashFlowId) else CashFlowId(str(cfid))
            for cfid in self.cashflow_ids
        )
        object.__setattr__(self, "obligation_id", oid)
        object.__setattr__(self, "instrument_id", iid)
        object.__setattr__(self, "currency", curr)
        object.__setattr__(self, "amount", amt)
        object.__setattr__(self, "cashflow_ids", cfids)


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentRecord:
    """Actual monetary payment transfer that may settle one or many commercial invoices."""

    payment_id: PaymentId
    payer: PartyReference
    receiver: PartyReference
    payment_date: date
    amount: Decimal
    currency: CurrencyCode
    value_date: date | None = None
    settlement_method: SettlementMethod = SettlementMethod.CASH_WIRE
    external_reference: str | None = None
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        pid = self.payment_id if isinstance(self.payment_id, PaymentId) else PaymentId(str(self.payment_id))
        if type(self.payment_date) is not date:
            raise errors.InvalidPaymentDateError("PaymentRecord.payment_date must be a datetime.date")
        if self.value_date is not None and type(self.value_date) is not date:
            raise TypeError("PaymentRecord.value_date must be a datetime.date or None")
        amt = _exact_decimal(self.amount, "PaymentRecord.amount")
        if amt <= _ZERO:
            raise errors.InvalidCashFlowAmountError(f"PaymentRecord.amount must be > 0, got {amt}")
        curr = self.currency if isinstance(self.currency, CurrencyCode) else CurrencyCode(str(self.currency))
        sm = (
            self.settlement_method
            if isinstance(self.settlement_method, SettlementMethod)
            else SettlementMethod(str(self.settlement_method))
        )
        object.__setattr__(self, "payment_id", pid)
        object.__setattr__(self, "amount", amt)
        object.__setattr__(self, "currency", curr)
        object.__setattr__(self, "settlement_method", sm)
        object.__setattr__(
            self,
            "attributes",
            MappingProxyType({str(k): v for k, v in sorted(self.attributes.items(), key=lambda kv: str(kv[0]))})
            if self.attributes
            else MappingProxyType({}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentAllocation:
    """Explicit allocation of part or all of a :class:`PaymentRecord` to a single :class:`Invoice`."""

    allocation_id: str
    payment_id: PaymentId
    invoice_id: InvoiceId
    allocated_amount: Decimal
    currency: CurrencyCode
    allocation_date: date
    obligation_id: ObligationId | None = None
    cashflow_id: CashFlowId | None = None
    status: PaymentAllocationStatus = PaymentAllocationStatus.APPLIED
    notes: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "allocation_id", _text(self.allocation_id, "allocation_id"))
        pid = self.payment_id if isinstance(self.payment_id, PaymentId) else PaymentId(str(self.payment_id))
        iid = self.invoice_id if isinstance(self.invoice_id, InvoiceId) else InvoiceId(str(self.invoice_id))
        amt = _exact_decimal(self.allocated_amount, "PaymentAllocation.allocated_amount")
        if amt <= _ZERO:
            raise errors.InvalidAllocationError(f"allocated_amount must be > 0, got {amt}")
        curr = self.currency if isinstance(self.currency, CurrencyCode) else CurrencyCode(str(self.currency))
        if type(self.allocation_date) is not date:
            raise TypeError("allocation_date must be a datetime.date")
        st = (
            self.status
            if isinstance(self.status, PaymentAllocationStatus)
            else PaymentAllocationStatus(str(self.status))
        )
        object.__setattr__(self, "payment_id", pid)
        object.__setattr__(self, "invoice_id", iid)
        object.__setattr__(self, "allocated_amount", amt)
        object.__setattr__(self, "currency", curr)
        object.__setattr__(self, "status", st)
        if self.obligation_id is not None and not isinstance(self.obligation_id, ObligationId):
            object.__setattr__(self, "obligation_id", ObligationId(str(self.obligation_id)))
        if self.cashflow_id is not None and not isinstance(self.cashflow_id, CashFlowId):
            object.__setattr__(self, "cashflow_id", CashFlowId(str(self.cashflow_id)))


@dataclass(frozen=True, slots=True, kw_only=True)
class NoteApplication:
    """Application of a credit note or debit note invoice against a target invoice's payable balance."""

    application_id: str
    note_invoice_id: InvoiceId
    target_invoice_id: InvoiceId
    applied_amount: Decimal
    currency: CurrencyCode
    application_date: date

    def __post_init__(self) -> None:
        object.__setattr__(self, "application_id", _text(self.application_id, "application_id"))
        nid = (
            self.note_invoice_id
            if isinstance(self.note_invoice_id, InvoiceId)
            else InvoiceId(str(self.note_invoice_id))
        )
        tid = (
            self.target_invoice_id
            if isinstance(self.target_invoice_id, InvoiceId)
            else InvoiceId(str(self.target_invoice_id))
        )
        amt = _exact_decimal(self.applied_amount, "NoteApplication.applied_amount")
        if amt <= _ZERO:
            raise ValueError(f"applied_amount must be > 0, got {amt}")
        curr = self.currency if isinstance(self.currency, CurrencyCode) else CurrencyCode(str(self.currency))
        if type(self.application_date) is not date:
            raise TypeError("application_date must be a datetime.date")
        object.__setattr__(self, "note_invoice_id", nid)
        object.__setattr__(self, "target_invoice_id", tid)
        object.__setattr__(self, "applied_amount", amt)
        object.__setattr__(self, "currency", curr)


@dataclass(frozen=True, slots=True, kw_only=True)
class InvoiceBalanceSummary:
    """Reconciled balance of an individual invoice after credit/debit notes and payment allocations."""

    invoice_id: InvoiceId
    currency: CurrencyCode
    original_net_payable: Decimal
    applied_credit_notes: Decimal
    applied_debit_notes: Decimal
    adjusted_payable: Decimal
    allocated_payments: Decimal
    outstanding_amount: Decimal
    payment_status: PaymentStatus
    payment_ids: tuple[PaymentId, ...]
    allocation_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentAllocationSummary:
    """Reconciled allocation state of a single actual payment across one or more invoices."""

    payment_id: PaymentId
    currency: CurrencyCode
    payment_amount: Decimal
    total_allocated: Decimal
    unallocated_amount: Decimal
    invoice_ids: tuple[InvoiceId, ...]
    allocation_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class ObligationBillingSummary:
    """Reconciled billing and payment state of a contractual obligation with zero double-counting."""

    obligation_id: ObligationId
    currency: CurrencyCode
    obligation_amount: Decimal | None
    cashflow_ids: tuple[CashFlowId, ...]
    active_invoice_ids: tuple[InvoiceId, ...]
    total_invoiced_amount: Decimal
    unbilled_amount: Decimal | None
    total_paid_amount: Decimal
    remaining_unpaid_amount: Decimal | None


@dataclass(frozen=True, kw_only=True)
class InvoicingLedger:
    """Immutable relational ledger separating obligations, invoices, notes, and many-to-many payment allocations.

    Guarantees:
    - Registering an invoice referencing an existing obligation or cashflow NEVER creates a duplicate obligation.
    - One obligation may be linked to multiple invoices (e.g., provisional + final, or instalments).
    - One invoice may link multiple contractual obligations (e.g., consolidated invoice).
    - One payment may allocate across multiple invoices, and one invoice may be settled by multiple payments.
    """

    obligations: Mapping[ObligationId, ObligationRecord] = field(default_factory=lambda: MappingProxyType({}))
    invoices: Mapping[InvoiceId, Invoice] = field(default_factory=lambda: MappingProxyType({}))
    payments: Mapping[PaymentId, PaymentRecord] = field(default_factory=lambda: MappingProxyType({}))
    allocations: tuple[PaymentAllocation, ...] = ()
    note_applications: tuple[NoteApplication, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "obligations", MappingProxyType(dict(self.obligations)))
        object.__setattr__(self, "invoices", MappingProxyType(dict(self.invoices)))
        object.__setattr__(self, "payments", MappingProxyType(dict(self.payments)))
        object.__setattr__(self, "allocations", tuple(self.allocations))
        object.__setattr__(self, "note_applications", tuple(self.note_applications))

    def with_obligation(self, obligation: ObligationRecord) -> InvoicingLedger:
        """Register a contractual obligation; rejects duplicate obligation IDs."""
        if not isinstance(obligation, ObligationRecord):
            raise TypeError(f"Expected ObligationRecord, got {type(obligation).__name__}")
        if obligation.obligation_id in self.obligations:
            raise ValueError(f"Obligation {obligation.obligation_id} is already registered")
        updated = dict(self.obligations)
        updated[obligation.obligation_id] = obligation
        return replace(self, obligations=updated)

    def with_cashflow_obligation(self, cashflow: CashFlow) -> InvoicingLedger:
        """Register an existing :class:`CashFlow` as an economic obligation without duplicating it on invoicing."""
        if not isinstance(cashflow, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")
        oid = cashflow.obligation_id or ObligationId(f"OBL-{cashflow.cashflow_id}")
        amt = cashflow.amount.value if cashflow.amount.has_value else None
        if oid in self.obligations:
            existing = self.obligations[oid]
            if cashflow.cashflow_id in existing.cashflow_ids:
                return self
            if existing.currency != cashflow.currency:
                raise ValueError(
                    f"CashFlow {cashflow.cashflow_id} currency ({cashflow.currency}) "
                    f"mismatches obligation {oid} currency ({existing.currency})"
                )
            merged_amt = (
                (existing.amount + amt)
                if (existing.amount is not None and amt is not None)
                else None
            )
            updated = dict(self.obligations)
            updated[oid] = replace(
                existing,
                amount=merged_amt,
                cashflow_ids=(*existing.cashflow_ids, cashflow.cashflow_id),
            )
            return replace(self, obligations=updated)

        rec = ObligationRecord(
            obligation_id=oid,
            instrument_id=cashflow.instrument_id,
            currency=cashflow.currency,
            amount=amt,
            cashflow_ids=(cashflow.cashflow_id,),
            description=f"{cashflow.cashflow_type.value}",
        )
        return self.with_obligation(rec)

    def with_invoice(self, invoice: Invoice) -> InvoicingLedger:
        """Register an :class:`Invoice` without duplicating any referenced contractual obligations.

        If `invoice` is a :attr:`InvoiceType.CORRECTED` invoice, any prior invoice IDs already in
        the ledger are automatically marked :attr:`RecordStatus.SUPERSEDED`.
        """
        if not isinstance(invoice, Invoice):
            raise TypeError(f"Expected Invoice, got {type(invoice).__name__}")
        if invoice.invoice_id in self.invoices:
            raise ValueError(f"Invoice {invoice.invoice_id} is already registered")

        updated_invoices = dict(self.invoices)
        if invoice.invoice_type is InvoiceType.CORRECTED and invoice.revision is not None:
            for prior_id in invoice.revision.prior_invoice_ids:
                if prior_id in updated_invoices and updated_invoices[prior_id].record_status is not RecordStatus.SUPERSEDED:
                    updated_invoices[prior_id] = updated_invoices[prior_id].mark_superseded(
                        invoice.invoice_id,
                        reason=invoice.revision.reason,
                    )

        updated_invoices[invoice.invoice_id] = invoice
        return replace(self, invoices=updated_invoices)

    def with_payment(self, payment: PaymentRecord) -> InvoicingLedger:
        """Register an actual monetary payment record."""
        if not isinstance(payment, PaymentRecord):
            raise TypeError(f"Expected PaymentRecord, got {type(payment).__name__}")
        if payment.payment_id in self.payments:
            raise errors.DuplicatePaymentError(f"Payment {payment.payment_id} is already registered", payment_id=payment.payment_id)
        updated = dict(self.payments)
        updated[payment.payment_id] = payment
        return replace(self, payments=updated)

    def with_note_application(self, application: NoteApplication) -> InvoicingLedger:
        """Apply a registered credit note or debit note against a target invoice."""
        if not isinstance(application, NoteApplication):
            raise TypeError(f"Expected NoteApplication, got {type(application).__name__}")
        if application.note_invoice_id not in self.invoices:
            raise KeyError(f"Note invoice {application.note_invoice_id} is not registered")
        if application.target_invoice_id not in self.invoices:
            raise KeyError(f"Target invoice {application.target_invoice_id} is not registered")

        note = self.invoices[application.note_invoice_id]
        target = self.invoices[application.target_invoice_id]
        if note.invoice_type not in {InvoiceType.CREDIT_NOTE, InvoiceType.DEBIT_NOTE}:
            raise ValueError(
                f"Invoice {note.invoice_id} is {note.invoice_type.value}, not a credit_note or debit_note"
            )
        if note.currency != application.currency or target.currency != application.currency:
            raise errors.CurrencyMismatchError("NoteApplication currency must match both note and target invoice currencies")

        already_applied = sum(
            (na.applied_amount for na in self.note_applications if na.note_invoice_id == note.invoice_id),
            _ZERO,
        )
        max_note_amt = abs(note.net_payable_amount)
        if already_applied + application.applied_amount > max_note_amt:
            raise ValueError(
                f"Applying {application.applied_amount} exceeds remaining balance of note {note.invoice_id} "
                f"(already applied={already_applied}, note total={max_note_amt})"
            )
        return replace(self, note_applications=(*self.note_applications, application))

    def with_allocation(self, allocation: PaymentAllocation) -> InvoicingLedger:
        """Allocate part or all of a registered payment to a registered invoice."""
        if not isinstance(allocation, PaymentAllocation):
            raise TypeError(f"Expected PaymentAllocation, got {type(allocation).__name__}")
        if allocation.payment_id not in self.payments:
            raise KeyError(f"Payment {allocation.payment_id} is not registered")
        if allocation.invoice_id not in self.invoices:
            raise KeyError(f"Invoice {allocation.invoice_id} is not registered")
        if any(a.allocation_id == allocation.allocation_id for a in self.allocations):
            raise errors.InvalidAllocationError(f"Allocation {allocation.allocation_id!r} already exists")

        payment = self.payments[allocation.payment_id]
        invoice = self.invoices[allocation.invoice_id]
        if invoice.record_status is RecordStatus.SUPERSEDED:
            raise errors.InvalidAllocationError(f"Cannot allocate payment to superseded invoice {invoice.invoice_id}")
        if payment.currency != allocation.currency or invoice.currency != allocation.currency:
            raise errors.CurrencyMismatchError("PaymentAllocation currency must match both payment and invoice currencies")

        if allocation.status is PaymentAllocationStatus.APPLIED:
            already_allocated = sum(
                (
                    a.allocated_amount
                    for a in self.allocations
                    if a.payment_id == payment.payment_id and a.status is PaymentAllocationStatus.APPLIED
                ),
                _ZERO,
            )
            if already_allocated + allocation.allocated_amount > payment.amount:
                raise errors.InvalidAllocationError(
                    f"Allocating {allocation.allocated_amount} exceeds unallocated balance of payment "
                    f"{payment.payment_id} (allocated={already_allocated}, total={payment.amount})"
                )

        return replace(self, allocations=(*self.allocations, allocation))

    def invoice_balance(self, invoice_id: InvoiceId | str) -> InvoiceBalanceSummary:
        """Compute reconciled payable, applied notes, allocated payments, and outstanding balance for an invoice."""
        iid = invoice_id if isinstance(invoice_id, InvoiceId) else InvoiceId(str(invoice_id))
        if iid not in self.invoices:
            raise KeyError(f"Unknown invoice_id {iid}")
        inv = self.invoices[iid]

        credits = _ZERO
        debits = _ZERO
        for na in self.note_applications:
            if na.target_invoice_id == iid:
                note = self.invoices[na.note_invoice_id]
                if note.invoice_type is InvoiceType.CREDIT_NOTE:
                    credits += na.applied_amount
                elif note.invoice_type is InvoiceType.DEBIT_NOTE:
                    debits += na.applied_amount

        adjusted = inv.net_payable_amount - credits + debits
        applied_allocs = [
            a for a in self.allocations if a.invoice_id == iid and a.status is PaymentAllocationStatus.APPLIED
        ]
        allocated = sum((a.allocated_amount for a in applied_allocs), _ZERO) + inv.paid_amount
        outstanding = (adjusted + allocated) if inv.invoice_type is InvoiceType.CREDIT_NOTE else (adjusted - allocated)

        if adjusted == _ZERO or outstanding == _ZERO:
            pstatus = PaymentStatus.PAID
        elif allocated == _ZERO:
            pstatus = PaymentStatus.UNPAID
        elif (adjusted > _ZERO and outstanding <= _ZERO) or (adjusted < _ZERO and outstanding >= _ZERO):
            pstatus = PaymentStatus.PAID
        else:
            pstatus = PaymentStatus.PARTIALLY_PAID

        payment_ids = tuple(dict.fromkeys(a.payment_id for a in applied_allocs))
        allocation_ids = tuple(a.allocation_id for a in applied_allocs)

        return InvoiceBalanceSummary(
            invoice_id=iid,
            currency=inv.currency,
            original_net_payable=inv.net_payable_amount,
            applied_credit_notes=credits,
            applied_debit_notes=debits,
            adjusted_payable=adjusted,
            allocated_payments=allocated,
            outstanding_amount=outstanding,
            payment_status=pstatus,
            payment_ids=payment_ids,
            allocation_ids=allocation_ids,
        )

    def payment_summary(self, payment_id: PaymentId | str) -> PaymentAllocationSummary:
        """Compute allocated and unallocated amounts for a single payment across all invoices."""
        pid = payment_id if isinstance(payment_id, PaymentId) else PaymentId(str(payment_id))
        if pid not in self.payments:
            raise KeyError(f"Unknown payment_id {pid}")
        pay = self.payments[pid]
        applied_allocs = [
            a for a in self.allocations if a.payment_id == pid and a.status is PaymentAllocationStatus.APPLIED
        ]
        total_alloc = sum((a.allocated_amount for a in applied_allocs), _ZERO)
        return PaymentAllocationSummary(
            payment_id=pid,
            currency=pay.currency,
            payment_amount=pay.amount,
            total_allocated=total_alloc,
            unallocated_amount=pay.amount - total_alloc,
            invoice_ids=tuple(dict.fromkeys(a.invoice_id for a in applied_allocs)),
            allocation_ids=tuple(a.allocation_id for a in applied_allocs),
        )

    def obligation_summary(self, obligation_id: ObligationId | str) -> ObligationBillingSummary:
        """Reconcile billing and payment across all active invoices referencing `obligation_id` without double-counting."""
        oid = obligation_id if isinstance(obligation_id, ObligationId) else ObligationId(str(obligation_id))
        if oid not in self.obligations:
            raise KeyError(f"Unknown obligation_id {oid}")
        ob = self.obligations[oid]

        active_inv_ids: list[InvoiceId] = []
        total_invoiced = _ZERO
        total_paid = _ZERO

        for inv in self.invoices.values():
            if inv.record_status is RecordStatus.SUPERSEDED:
                continue
            if inv.invoice_type in {InvoiceType.CREDIT_NOTE, InvoiceType.DEBIT_NOTE}:
                continue
            if oid not in inv.referenced_obligation_ids:
                continue

            active_inv_ids.append(inv.invoice_id)

            # Determine billed share of this invoice attributable to `oid`
            explicit_links = [lk for lk in inv.linked_obligations if lk.obligation_id == oid and lk.billed_amount is not None]
            if explicit_links and len(inv.referenced_obligation_ids) > 1:
                inv_share_amount = sum((lk.billed_amount for lk in explicit_links if lk.billed_amount is not None), _ZERO)
            elif len(inv.referenced_obligation_ids) == 1:
                inv_share_amount = inv.net_payable_amount
            else:
                inv_share_amount = sum(
                    (item.total_amount for item in inv.line_items if item.obligation_id == oid),
                    _ZERO,
                )

            total_invoiced += inv_share_amount

            # Determine paid amount attributable to `oid` from allocations on `inv`
            inv_allocs = [
                a for a in self.allocations if a.invoice_id == inv.invoice_id and a.status is PaymentAllocationStatus.APPLIED
            ]
            for alloc in inv_allocs:
                if alloc.obligation_id == oid:
                    total_paid += alloc.allocated_amount
                elif alloc.obligation_id is None:
                    if len(inv.referenced_obligation_ids) == 1:
                        total_paid += alloc.allocated_amount
                    elif inv.net_payable_amount != _ZERO:
                        total_paid += (alloc.allocated_amount * inv_share_amount) / inv.net_payable_amount

        unbilled = (ob.amount - total_invoiced) if ob.amount is not None else None
        remaining_unpaid = (ob.amount - total_paid) if ob.amount is not None else None

        return ObligationBillingSummary(
            obligation_id=oid,
            currency=ob.currency,
            obligation_amount=ob.amount,
            cashflow_ids=ob.cashflow_ids,
            active_invoice_ids=tuple(active_inv_ids),
            total_invoiced_amount=total_invoiced,
            unbilled_amount=unbilled,
            total_paid_amount=total_paid,
            remaining_unpaid_amount=remaining_unpaid,
        )
