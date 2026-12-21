"""Builders for all nine commercial invoice types and non-duplicating cashflow-to-invoice generation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Any

from ..base import CashFlow
from ..enums import CashFlowCategory, CashFlowType, InvoiceStatus, RecordStatus
from ..identifiers import (
    AgreementId,
    ContractId,
    CurrencyCode,
    InvoiceId,
    ObligationId,
    TradeId,
)
from ..money import _exact_decimal
from ..references import PartyReference
from .enums import InvoiceFinality, InvoiceLineKind, InvoiceType
from .models import (
    Invoice,
    InvoiceLineItem,
    InvoiceRevisionLink,
    ObligationLink,
    PaymentTerms,
    SupportingDocumentReference,
)

__all__ = (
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
)

_ZERO = Decimal("0")


def _resolve_due(
    invoice_date: date,
    due_date: date | None,
    payment_terms: PaymentTerms | None,
    calendar: Any = None,
) -> date | None:
    if due_date is not None:
        return due_date
    if payment_terms is not None:
        return payment_terms.resolve_due_date(invoice_date, calendar=calendar)
    return None


@dataclass(frozen=True, slots=True, kw_only=True)
class CorrectedInvoiceResult:
    """Result of issuing a corrected invoice, pairing the new amended invoice with the superseded prior invoice."""

    corrected_invoice: Invoice
    superseded_invoice: Invoice


@dataclass(frozen=True, slots=True, kw_only=True)
class CashFlowInvoiceGenerationResult:
    """Result of billing existing :class:`CashFlow` records without creating duplicate economic obligations."""

    invoice: Invoice
    linked_cashflows: tuple[CashFlow, ...]
    created_duplicate_obligations: bool = False


def build_commercial_invoice(
    *,
    invoice_id: InvoiceId | str,
    seller: PartyReference,
    buyer: PartyReference,
    invoice_date: date,
    currency: CurrencyCode | str,
    line_items: Sequence[InvoiceLineItem],
    due_date: date | None = None,
    payment_terms: PaymentTerms | None = None,
    linked_obligations: Sequence[ObligationLink] = (),
    invoice_level_discounts: Decimal = _ZERO,
    invoice_level_credits: Decimal = _ZERO,
    invoice_level_adjustments: Decimal = _ZERO,
    invoice_level_taxes: Decimal = _ZERO,
    invoice_level_other_charges: Decimal = _ZERO,
    supporting_documents: Sequence[SupportingDocumentReference] = (),
    external_invoice_number: str | None = None,
    trade_id: TradeId | str | None = None,
    contract_id: ContractId | str | None = None,
    agreement_id: AgreementId | str | None = None,
    attributes: Mapping[str, Any] | None = None,
    calendar: Any = None,
) -> Invoice:
    """Build a final commercial invoice for contractual commodity consideration."""
    return Invoice(
        invoice_id=invoice_id if isinstance(invoice_id, InvoiceId) else InvoiceId(str(invoice_id)),
        invoice_type=InvoiceType.COMMERCIAL,
        finality=InvoiceFinality.FINAL,
        status=InvoiceStatus.FINAL,
        seller=seller,
        buyer=buyer,
        invoice_date=invoice_date,
        due_date=_resolve_due(invoice_date, due_date, payment_terms, calendar=calendar),
        currency=currency if isinstance(currency, CurrencyCode) else CurrencyCode(str(currency)),
        line_items=tuple(line_items),
        linked_obligations=tuple(linked_obligations),
        payment_terms=payment_terms,
        invoice_level_discounts=invoice_level_discounts,
        invoice_level_credits=invoice_level_credits,
        invoice_level_adjustments=invoice_level_adjustments,
        invoice_level_taxes=invoice_level_taxes,
        invoice_level_other_charges=invoice_level_other_charges,
        supporting_documents=tuple(supporting_documents),
        external_invoice_number=external_invoice_number,
        trade_id=trade_id if trade_id is None or isinstance(trade_id, TradeId) else TradeId(str(trade_id)),
        contract_id=contract_id if contract_id is None or isinstance(contract_id, ContractId) else ContractId(str(contract_id)),
        agreement_id=agreement_id if agreement_id is None or isinstance(agreement_id, AgreementId) else AgreementId(str(agreement_id)),
        attributes=attributes or {},
    )


def build_provisional_invoice(
    *,
    invoice_id: InvoiceId | str,
    seller: PartyReference,
    buyer: PartyReference,
    invoice_date: date,
    currency: CurrencyCode | str,
    line_items: Sequence[InvoiceLineItem],
    due_date: date | None = None,
    payment_terms: PaymentTerms | None = None,
    linked_obligations: Sequence[ObligationLink] = (),
    provisional_percentage: Decimal | None = None,
    invoice_level_discounts: Decimal = _ZERO,
    invoice_level_credits: Decimal = _ZERO,
    invoice_level_adjustments: Decimal = _ZERO,
    invoice_level_taxes: Decimal = _ZERO,
    invoice_level_other_charges: Decimal = _ZERO,
    supporting_documents: Sequence[SupportingDocumentReference] = (),
    external_invoice_number: str | None = None,
    trade_id: TradeId | str | None = None,
    contract_id: ContractId | str | None = None,
    agreement_id: AgreementId | str | None = None,
    attributes: Mapping[str, Any] | None = None,
    calendar: Any = None,
) -> Invoice:
    """Build a provisional invoice issued before final assay, quantity, or benchmark determination."""
    merged_attrs = dict(attributes or {})
    if provisional_percentage is not None:
        pct = _exact_decimal(provisional_percentage, "provisional_percentage")
        if pct <= _ZERO or pct > Decimal("1"):
            raise ValueError(f"provisional_percentage must be in (0, 1], got {pct}")
        merged_attrs["provisional_percentage"] = str(pct)

    return Invoice(
        invoice_id=invoice_id if isinstance(invoice_id, InvoiceId) else InvoiceId(str(invoice_id)),
        invoice_type=InvoiceType.PROVISIONAL,
        finality=InvoiceFinality.PROVISIONAL,
        status=InvoiceStatus.PROVISIONAL,
        seller=seller,
        buyer=buyer,
        invoice_date=invoice_date,
        due_date=_resolve_due(invoice_date, due_date, payment_terms, calendar=calendar),
        currency=currency if isinstance(currency, CurrencyCode) else CurrencyCode(str(currency)),
        line_items=tuple(line_items),
        linked_obligations=tuple(linked_obligations),
        payment_terms=payment_terms,
        invoice_level_discounts=invoice_level_discounts,
        invoice_level_credits=invoice_level_credits,
        invoice_level_adjustments=invoice_level_adjustments,
        invoice_level_taxes=invoice_level_taxes,
        invoice_level_other_charges=invoice_level_other_charges,
        supporting_documents=tuple(supporting_documents),
        external_invoice_number=external_invoice_number,
        trade_id=trade_id if trade_id is None or isinstance(trade_id, TradeId) else TradeId(str(trade_id)),
        contract_id=contract_id if contract_id is None or isinstance(contract_id, ContractId) else ContractId(str(contract_id)),
        agreement_id=agreement_id if agreement_id is None or isinstance(agreement_id, AgreementId) else AgreementId(str(agreement_id)),
        attributes=merged_attrs,
    )


def build_final_invoice(
    *,
    invoice_id: InvoiceId | str,
    seller: PartyReference,
    buyer: PartyReference,
    invoice_date: date,
    currency: CurrencyCode | str,
    line_items: Sequence[InvoiceLineItem],
    prior_provisional_invoices: Sequence[Invoice] = (),
    due_date: date | None = None,
    payment_terms: PaymentTerms | None = None,
    linked_obligations: Sequence[ObligationLink] = (),
    invoice_level_discounts: Decimal = _ZERO,
    invoice_level_credits: Decimal = _ZERO,
    invoice_level_adjustments: Decimal = _ZERO,
    invoice_level_taxes: Decimal = _ZERO,
    invoice_level_other_charges: Decimal = _ZERO,
    supporting_documents: Sequence[SupportingDocumentReference] = (),
    external_invoice_number: str | None = None,
    trade_id: TradeId | str | None = None,
    contract_id: ContractId | str | None = None,
    agreement_id: AgreementId | str | None = None,
    attributes: Mapping[str, Any] | None = None,
    calendar: Any = None,
) -> Invoice:
    """Build a final invoice deducting any prior provisional invoices to determine the net true-up payable."""
    curr = currency if isinstance(currency, CurrencyCode) else CurrencyCode(str(currency))
    prior_total = _ZERO
    prior_ids: list[InvoiceId] = []
    for p_inv in prior_provisional_invoices:
        if not isinstance(p_inv, Invoice):
            raise TypeError(f"Expected Invoice in prior_provisional_invoices, got {type(p_inv).__name__}")
        if p_inv.currency != curr:
            raise ValueError(
                f"Prior provisional invoice {p_inv.invoice_id} currency ({p_inv.currency}) does not match ({curr})"
            )
        if not p_inv.is_provisional:
            raise ValueError(
                f"Invoice {p_inv.invoice_id} in prior_provisional_invoices must have PROVISIONAL finality"
            )
        prior_total += p_inv.net_payable_amount
        prior_ids.append(p_inv.invoice_id)

    revision = (
        InvoiceRevisionLink(
            prior_invoice_ids=tuple(prior_ids),
            reason="Final invoice reconciling prior provisional invoice(s)",
        )
        if prior_ids
        else None
    )
    return Invoice(
        invoice_id=invoice_id if isinstance(invoice_id, InvoiceId) else InvoiceId(str(invoice_id)),
        invoice_type=InvoiceType.FINAL,
        finality=InvoiceFinality.FINAL,
        status=InvoiceStatus.FINAL,
        seller=seller,
        buyer=buyer,
        invoice_date=invoice_date,
        due_date=_resolve_due(invoice_date, due_date, payment_terms, calendar=calendar),
        currency=curr,
        line_items=tuple(line_items),
        linked_obligations=tuple(linked_obligations),
        payment_terms=payment_terms,
        invoice_level_discounts=invoice_level_discounts,
        invoice_level_credits=invoice_level_credits,
        invoice_level_adjustments=invoice_level_adjustments,
        invoice_level_taxes=invoice_level_taxes,
        invoice_level_other_charges=invoice_level_other_charges,
        prior_provisional_invoiced_amount=prior_total,
        supporting_documents=tuple(supporting_documents),
        revision=revision,
        external_invoice_number=external_invoice_number,
        trade_id=trade_id if trade_id is None or isinstance(trade_id, TradeId) else TradeId(str(trade_id)),
        contract_id=contract_id if contract_id is None or isinstance(contract_id, ContractId) else ContractId(str(contract_id)),
        agreement_id=agreement_id if agreement_id is None or isinstance(agreement_id, AgreementId) else AgreementId(str(agreement_id)),
        attributes=attributes or {},
    )


def build_credit_note(
    *,
    invoice_id: InvoiceId | str,
    seller: PartyReference,
    buyer: PartyReference,
    invoice_date: date,
    currency: CurrencyCode | str,
    line_items: Sequence[InvoiceLineItem],
    target_invoice_ids: Sequence[InvoiceId | str],
    reason: str,
    due_date: date | None = None,
    payment_terms: PaymentTerms | None = None,
    linked_obligations: Sequence[ObligationLink] = (),
    invoice_level_taxes: Decimal = _ZERO,
    supporting_documents: Sequence[SupportingDocumentReference] = (),
    external_invoice_number: str | None = None,
    attributes: Mapping[str, Any] | None = None,
    calendar: Any = None,
) -> Invoice:
    """Build a commercial credit note reducing payable consideration on one or more referenced invoices."""
    if not target_invoice_ids:
        raise ValueError("Credit note must reference at least one target_invoice_id")
    return Invoice(
        invoice_id=invoice_id if isinstance(invoice_id, InvoiceId) else InvoiceId(str(invoice_id)),
        invoice_type=InvoiceType.CREDIT_NOTE,
        finality=InvoiceFinality.FINAL,
        status=InvoiceStatus.CREDIT_NOTED,
        seller=seller,
        buyer=buyer,
        invoice_date=invoice_date,
        due_date=_resolve_due(invoice_date, due_date, payment_terms, calendar=calendar),
        currency=currency if isinstance(currency, CurrencyCode) else CurrencyCode(str(currency)),
        line_items=tuple(line_items),
        linked_obligations=tuple(linked_obligations),
        payment_terms=payment_terms,
        invoice_level_taxes=invoice_level_taxes,
        supporting_documents=tuple(supporting_documents),
        revision=InvoiceRevisionLink(
            prior_invoice_ids=tuple(
                tid if isinstance(tid, InvoiceId) else InvoiceId(str(tid)) for tid in target_invoice_ids
            ),
            reason=reason,
        ),
        external_invoice_number=external_invoice_number,
        attributes=attributes or {},
    )


def build_debit_note(
    *,
    invoice_id: InvoiceId | str,
    seller: PartyReference,
    buyer: PartyReference,
    invoice_date: date,
    currency: CurrencyCode | str,
    line_items: Sequence[InvoiceLineItem],
    target_invoice_ids: Sequence[InvoiceId | str],
    reason: str,
    due_date: date | None = None,
    payment_terms: PaymentTerms | None = None,
    linked_obligations: Sequence[ObligationLink] = (),
    invoice_level_taxes: Decimal = _ZERO,
    supporting_documents: Sequence[SupportingDocumentReference] = (),
    external_invoice_number: str | None = None,
    attributes: Mapping[str, Any] | None = None,
    calendar: Any = None,
) -> Invoice:
    """Build a commercial debit note claiming additional payable consideration against referenced invoice(s)."""
    if not target_invoice_ids:
        raise ValueError("Debit note must reference at least one target_invoice_id")
    return Invoice(
        invoice_id=invoice_id if isinstance(invoice_id, InvoiceId) else InvoiceId(str(invoice_id)),
        invoice_type=InvoiceType.DEBIT_NOTE,
        finality=InvoiceFinality.FINAL,
        status=InvoiceStatus.FINAL,
        seller=seller,
        buyer=buyer,
        invoice_date=invoice_date,
        due_date=_resolve_due(invoice_date, due_date, payment_terms, calendar=calendar),
        currency=currency if isinstance(currency, CurrencyCode) else CurrencyCode(str(currency)),
        line_items=tuple(line_items),
        linked_obligations=tuple(linked_obligations),
        payment_terms=payment_terms,
        invoice_level_taxes=invoice_level_taxes,
        supporting_documents=tuple(supporting_documents),
        revision=InvoiceRevisionLink(
            prior_invoice_ids=tuple(
                tid if isinstance(tid, InvoiceId) else InvoiceId(str(tid)) for tid in target_invoice_ids
            ),
            reason=reason,
        ),
        external_invoice_number=external_invoice_number,
        attributes=attributes or {},
    )


def build_service_invoice(
    *,
    invoice_id: InvoiceId | str,
    service_provider: PartyReference,
    customer: PartyReference,
    invoice_date: date,
    currency: CurrencyCode | str,
    line_items: Sequence[InvoiceLineItem],
    due_date: date | None = None,
    payment_terms: PaymentTerms | None = None,
    linked_obligations: Sequence[ObligationLink] = (),
    finality: InvoiceFinality = InvoiceFinality.FINAL,
    invoice_level_discounts: Decimal = _ZERO,
    invoice_level_taxes: Decimal = _ZERO,
    invoice_level_other_charges: Decimal = _ZERO,
    supporting_documents: Sequence[SupportingDocumentReference] = (),
    external_invoice_number: str | None = None,
    agreement_id: AgreementId | str | None = None,
    attributes: Mapping[str, Any] | None = None,
    calendar: Any = None,
) -> Invoice:
    """Build a service invoice for storage, transportation, freight, terminal, or processing services."""
    fin = finality if isinstance(finality, InvoiceFinality) else InvoiceFinality(str(finality))
    return Invoice(
        invoice_id=invoice_id if isinstance(invoice_id, InvoiceId) else InvoiceId(str(invoice_id)),
        invoice_type=InvoiceType.SERVICE,
        finality=fin,
        status=InvoiceStatus.PROVISIONAL if fin is InvoiceFinality.PROVISIONAL else InvoiceStatus.FINAL,
        seller=service_provider,
        buyer=customer,
        invoice_date=invoice_date,
        due_date=_resolve_due(invoice_date, due_date, payment_terms, calendar=calendar),
        currency=currency if isinstance(currency, CurrencyCode) else CurrencyCode(str(currency)),
        line_items=tuple(line_items),
        linked_obligations=tuple(linked_obligations),
        payment_terms=payment_terms,
        invoice_level_discounts=invoice_level_discounts,
        invoice_level_taxes=invoice_level_taxes,
        invoice_level_other_charges=invoice_level_other_charges,
        supporting_documents=tuple(supporting_documents),
        external_invoice_number=external_invoice_number,
        agreement_id=agreement_id if agreement_id is None or isinstance(agreement_id, AgreementId) else AgreementId(str(agreement_id)),
        attributes=attributes or {},
    )


def build_instalment_invoice(
    *,
    invoice_id: InvoiceId | str,
    seller: PartyReference,
    buyer: PartyReference,
    invoice_date: date,
    currency: CurrencyCode | str,
    line_items: Sequence[InvoiceLineItem],
    instalment_number: int,
    total_instalments: int,
    linked_obligations: Sequence[ObligationLink] = (),
    due_date: date | None = None,
    payment_terms: PaymentTerms | None = None,
    finality: InvoiceFinality = InvoiceFinality.FINAL,
    invoice_level_taxes: Decimal = _ZERO,
    supporting_documents: Sequence[SupportingDocumentReference] = (),
    external_invoice_number: str | None = None,
    attributes: Mapping[str, Any] | None = None,
    calendar: Any = None,
) -> Invoice:
    """Build an instalment invoice billing a partial scheduled payment of an underlying obligation."""
    if not isinstance(instalment_number, int) or isinstance(instalment_number, bool) or instalment_number < 1:
        raise ValueError("instalment_number must be an integer >= 1")
    if not isinstance(total_instalments, int) or isinstance(total_instalments, bool) or total_instalments < instalment_number:
        raise ValueError("total_instalments must be an integer >= instalment_number")

    merged_attrs = {
        **dict(attributes or {}),
        "instalment_number": instalment_number,
        "total_instalments": total_instalments,
    }
    fin = finality if isinstance(finality, InvoiceFinality) else InvoiceFinality(str(finality))
    return Invoice(
        invoice_id=invoice_id if isinstance(invoice_id, InvoiceId) else InvoiceId(str(invoice_id)),
        invoice_type=InvoiceType.INSTALMENT,
        finality=fin,
        status=InvoiceStatus.PROVISIONAL if fin is InvoiceFinality.PROVISIONAL else InvoiceStatus.FINAL,
        seller=seller,
        buyer=buyer,
        invoice_date=invoice_date,
        due_date=_resolve_due(invoice_date, due_date, payment_terms, calendar=calendar),
        currency=currency if isinstance(currency, CurrencyCode) else CurrencyCode(str(currency)),
        line_items=tuple(line_items),
        linked_obligations=tuple(linked_obligations),
        payment_terms=payment_terms,
        invoice_level_taxes=invoice_level_taxes,
        supporting_documents=tuple(supporting_documents),
        external_invoice_number=external_invoice_number,
        attributes=merged_attrs,
    )


def build_consolidated_invoice(
    *,
    invoice_id: InvoiceId | str,
    seller: PartyReference,
    buyer: PartyReference,
    invoice_date: date,
    currency: CurrencyCode | str,
    line_items: Sequence[InvoiceLineItem],
    linked_obligations: Sequence[ObligationLink],
    due_date: date | None = None,
    payment_terms: PaymentTerms | None = None,
    finality: InvoiceFinality = InvoiceFinality.FINAL,
    invoice_level_discounts: Decimal = _ZERO,
    invoice_level_credits: Decimal = _ZERO,
    invoice_level_adjustments: Decimal = _ZERO,
    invoice_level_taxes: Decimal = _ZERO,
    invoice_level_other_charges: Decimal = _ZERO,
    supporting_documents: Sequence[SupportingDocumentReference] = (),
    external_invoice_number: str | None = None,
    agreement_id: AgreementId | str | None = None,
    attributes: Mapping[str, Any] | None = None,
    calendar: Any = None,
) -> Invoice:
    """Build a consolidated invoice grouping multiple contractual obligations into one billing statement."""
    links = tuple(linked_obligations)
    if len({lk.obligation_id for lk in links}) < 2:
        raise ValueError("Consolidated invoice must link at least two distinct contractual obligations")
    fin = finality if isinstance(finality, InvoiceFinality) else InvoiceFinality(str(finality))
    return Invoice(
        invoice_id=invoice_id if isinstance(invoice_id, InvoiceId) else InvoiceId(str(invoice_id)),
        invoice_type=InvoiceType.CONSOLIDATED,
        finality=fin,
        status=InvoiceStatus.PROVISIONAL if fin is InvoiceFinality.PROVISIONAL else InvoiceStatus.FINAL,
        seller=seller,
        buyer=buyer,
        invoice_date=invoice_date,
        due_date=_resolve_due(invoice_date, due_date, payment_terms, calendar=calendar),
        currency=currency if isinstance(currency, CurrencyCode) else CurrencyCode(str(currency)),
        line_items=tuple(line_items),
        linked_obligations=links,
        payment_terms=payment_terms,
        invoice_level_discounts=invoice_level_discounts,
        invoice_level_credits=invoice_level_credits,
        invoice_level_adjustments=invoice_level_adjustments,
        invoice_level_taxes=invoice_level_taxes,
        invoice_level_other_charges=invoice_level_other_charges,
        supporting_documents=tuple(supporting_documents),
        external_invoice_number=external_invoice_number,
        agreement_id=agreement_id if agreement_id is None or isinstance(agreement_id, AgreementId) else AgreementId(str(agreement_id)),
        attributes=attributes or {},
    )


def build_corrected_invoice(
    prior_invoice: Invoice,
    *,
    new_invoice_id: InvoiceId | str,
    invoice_date: date,
    reason: str,
    line_items: Sequence[InvoiceLineItem] | None = None,
    due_date: date | None = None,
    payment_terms: PaymentTerms | None = None,
    finality: InvoiceFinality | None = None,
    invoice_level_discounts: Decimal | None = None,
    invoice_level_credits: Decimal | None = None,
    invoice_level_adjustments: Decimal | None = None,
    invoice_level_taxes: Decimal | None = None,
    invoice_level_other_charges: Decimal | None = None,
    supporting_documents: Sequence[SupportingDocumentReference] | None = None,
    external_invoice_number: str | None = None,
    attributes: Mapping[str, Any] | None = None,
    calendar: Any = None,
) -> CorrectedInvoiceResult:
    """Issue a corrected replacement invoice incrementing version and superseding `prior_invoice`."""
    if not isinstance(prior_invoice, Invoice):
        raise TypeError(f"Expected Invoice, got {type(prior_invoice).__name__}")
    if prior_invoice.record_status is RecordStatus.SUPERSEDED:
        raise ValueError(f"Invoice {prior_invoice.invoice_id} is already superseded")

    new_id = new_invoice_id if isinstance(new_invoice_id, InvoiceId) else InvoiceId(str(new_invoice_id))
    fin = finality if finality is not None else prior_invoice.finality
    terms = payment_terms if payment_terms is not None else prior_invoice.payment_terms
    resolved_due = _resolve_due(
        invoice_date,
        due_date if due_date is not None else prior_invoice.due_date,
        terms,
        calendar=calendar,
    )
    prior_chain = (
        *(prior_invoice.revision.prior_invoice_ids if prior_invoice.revision is not None else ()),
        prior_invoice.invoice_id,
    )
    corrected = Invoice(
        invoice_id=new_id,
        version=prior_invoice.version + 1,
        invoice_type=InvoiceType.CORRECTED,
        finality=fin,
        status=InvoiceStatus.PROVISIONAL if fin is InvoiceFinality.PROVISIONAL else InvoiceStatus.FINAL,
        record_status=RecordStatus.AMENDED,
        seller=prior_invoice.seller,
        buyer=prior_invoice.buyer,
        invoice_date=invoice_date,
        due_date=resolved_due,
        currency=prior_invoice.currency,
        line_items=tuple(line_items) if line_items is not None else prior_invoice.line_items,
        linked_obligations=prior_invoice.linked_obligations,
        payment_terms=terms,
        invoice_level_discounts=(
            invoice_level_discounts if invoice_level_discounts is not None else prior_invoice.invoice_level_discounts
        ),
        invoice_level_credits=(
            invoice_level_credits if invoice_level_credits is not None else prior_invoice.invoice_level_credits
        ),
        invoice_level_adjustments=(
            invoice_level_adjustments
            if invoice_level_adjustments is not None
            else prior_invoice.invoice_level_adjustments
        ),
        invoice_level_taxes=(
            invoice_level_taxes if invoice_level_taxes is not None else prior_invoice.invoice_level_taxes
        ),
        invoice_level_other_charges=(
            invoice_level_other_charges
            if invoice_level_other_charges is not None
            else prior_invoice.invoice_level_other_charges
        ),
        prior_provisional_invoiced_amount=prior_invoice.prior_provisional_invoiced_amount,
        supporting_documents=(
            tuple(supporting_documents) if supporting_documents is not None else prior_invoice.supporting_documents
        ),
        revision=InvoiceRevisionLink(prior_invoice_ids=prior_chain, reason=reason),
        external_invoice_number=external_invoice_number or prior_invoice.external_invoice_number,
        trade_id=prior_invoice.trade_id,
        contract_id=prior_invoice.contract_id,
        agreement_id=prior_invoice.agreement_id,
        attributes={**dict(prior_invoice.attributes), **dict(attributes or {}), "correction_reason": reason},
    )
    superseded = prior_invoice.mark_superseded(new_id, reason=reason)
    return CorrectedInvoiceResult(corrected_invoice=corrected, superseded_invoice=superseded)


def _line_kind_for_cashflow(cf: CashFlow) -> InvoiceLineKind:
    cft = cf.cashflow_type
    if cft in {CashFlowType.TAX, CashFlowType.LEVY, CashFlowType.WITHHOLDING, CashFlowType.GROSS_UP}:
        return InvoiceLineKind.TAX
    if cft is CashFlowType.DUTY:
        return InvoiceLineKind.DUTY
    if cft in {CashFlowType.FREIGHT, CashFlowType.CHARTER_HIRE, CashFlowType.DEMURRAGE, CashFlowType.DESPATCH}:
        return InvoiceLineKind.FREIGHT
    if cft is CashFlowType.STORAGE_FEE:
        return InvoiceLineKind.STORAGE
    if cft is CashFlowType.PROCESSING_FEE:
        return InvoiceLineKind.PROCESSING
    if cft in {CashFlowType.DISCOUNT}:
        return InvoiceLineKind.DISCOUNT
    if cft in {CashFlowType.REBATE, CashFlowType.REFUND}:
        return InvoiceLineKind.CREDIT
    if cft in {CashFlowType.TRUE_UP}:
        return InvoiceLineKind.TRUE_UP
    if cft in {CashFlowType.PENALTY, CashFlowType.DAMAGES}:
        return InvoiceLineKind.PENALTY
    if cft in {CashFlowType.INTEREST, CashFlowType.LATE_PAYMENT}:
        return InvoiceLineKind.INTEREST
    if cf.category is CashFlowCategory.COMMODITY_PURCHASE:
        return InvoiceLineKind.COMMODITY
    if cf.category in {CashFlowCategory.LOGISTICS, CashFlowCategory.CAPACITY}:
        return InvoiceLineKind.SERVICE
    if cf.category is CashFlowCategory.COMMERCIAL_CHARGES:
        return InvoiceLineKind.FEE
    return InvoiceLineKind.OTHER


def generate_invoice_from_cashflows(
    cashflows: Sequence[CashFlow],
    *,
    invoice_id: InvoiceId | str,
    seller: PartyReference,
    buyer: PartyReference,
    invoice_date: date,
    invoice_type: InvoiceType | None = None,
    finality: InvoiceFinality = InvoiceFinality.FINAL,
    due_date: date | None = None,
    payment_terms: PaymentTerms | None = None,
    supporting_documents: Sequence[SupportingDocumentReference] = (),
    external_invoice_number: str | None = None,
    calendar: Any = None,
) -> CashFlowInvoiceGenerationResult:
    """Generate an :class:`Invoice` referencing existing :class:`CashFlow` objects without creating duplicate obligations.

    Every included :class:`CashFlow` must share the same currency and have a resolved numeric value.
    Returns both the generated :class:`Invoice` and updated copies of the input cashflows carrying an
    :class:`InvoiceReference` in their metadata.
    """
    cfs = tuple(cashflows)
    if not cfs:
        raise ValueError("generate_invoice_from_cashflows requires at least one CashFlow")

    currency = cfs[0].currency
    line_items: list[InvoiceLineItem] = []
    links: list[ObligationLink] = []
    unique_obligations: set[ObligationId] = set()

    for idx, cf in enumerate(cfs):
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow at index {idx}, got {type(cf).__name__}")
        if cf.currency != currency:
            raise ValueError(
                f"CashFlow {cf.cashflow_id} currency ({cf.currency}) does not match invoice currency ({currency})"
            )
        if not cf.amount.has_value or cf.amount.value is None:
            raise ValueError(
                f"CashFlow {cf.cashflow_id} has no resolved numeric amount (certainty={cf.amount.certainty.value!r}); "
                "cannot generate invoice line item without a resolved or provisional amount"
            )
        # Signed amount from seller's receivable perspective (positive = buyer owes seller, negative = credit to buyer)
        if cf.payer is not None and cf.receiver is not None:
            if cf.payer.party_id == buyer.party_id and cf.receiver.party_id == seller.party_id:
                signed_amt = cf.amount.value
            elif cf.payer.party_id == seller.party_id and cf.receiver.party_id == buyer.party_id:
                signed_amt = -cf.amount.value
            else:
                raise ValueError(
                    f"CashFlow {cf.cashflow_id} parties ({cf.payer.party_id} -> {cf.receiver.party_id}) "
                    f"do not match invoice buyer/seller ({buyer.party_id} / {seller.party_id})"
                )
        else:
            signed_amt = cf.amount.value

        oid = cf.obligation_id or ObligationId(f"OBL-{cf.cashflow_id}")
        unique_obligations.add(oid)
        line_id = f"LINE-{idx + 1}"
        line_kind = _line_kind_for_cashflow(cf)

        if line_kind is InvoiceLineKind.TAX:
            item = InvoiceLineItem(
                line_item_id=line_id,
                kind=line_kind,
                description=f"{cf.cashflow_type.value} ({cf.cashflow_id})",
                currency=currency,
                gross_amount=_ZERO,
                tax_amount=abs(signed_amt),
                obligation_id=oid,
                cashflow_id=cf.cashflow_id,
                instrument_id=cf.instrument_id,
                commodity_id=cf.metadata.commodity_id,
                delivery_period=cf.metadata.delivery_period,
                delivery_location_id=cf.metadata.delivery_location_id,
            )
        elif line_kind in {InvoiceLineKind.DISCOUNT, InvoiceLineKind.CREDIT} and signed_amt < _ZERO:
            item = InvoiceLineItem(
                line_item_id=line_id,
                kind=line_kind,
                description=f"{cf.cashflow_type.value} ({cf.cashflow_id})",
                currency=currency,
                gross_amount=_ZERO,
                discount_amount=abs(signed_amt) if line_kind is InvoiceLineKind.DISCOUNT else _ZERO,
                credit_amount=abs(signed_amt) if line_kind is InvoiceLineKind.CREDIT else _ZERO,
                obligation_id=oid,
                cashflow_id=cf.cashflow_id,
                instrument_id=cf.instrument_id,
                commodity_id=cf.metadata.commodity_id,
            )
        else:
            item = InvoiceLineItem(
                line_item_id=line_id,
                kind=line_kind,
                description=f"{cf.cashflow_type.value} ({cf.cashflow_id})",
                currency=currency,
                gross_amount=signed_amt,
                obligation_id=oid,
                cashflow_id=cf.cashflow_id,
                instrument_id=cf.instrument_id,
                commodity_id=cf.metadata.commodity_id,
                delivery_period=cf.metadata.delivery_period,
                delivery_location_id=cf.metadata.delivery_location_id,
            )
        line_items.append(item)
        links.append(
            ObligationLink(
                obligation_id=oid,
                instrument_id=cf.instrument_id,
                cashflow_id=cf.cashflow_id,
                leg_id=cf.leg_id,
                billed_amount=signed_amt,
            )
        )

    fin = finality if isinstance(finality, InvoiceFinality) else InvoiceFinality(str(finality))
    resolved_type = invoice_type
    if resolved_type is None:
        if len(unique_obligations) > 1:
            resolved_type = InvoiceType.CONSOLIDATED
        elif fin is InvoiceFinality.PROVISIONAL:
            resolved_type = InvoiceType.PROVISIONAL
        else:
            resolved_type = InvoiceType.COMMERCIAL

    inv = Invoice(
        invoice_id=invoice_id if isinstance(invoice_id, InvoiceId) else InvoiceId(str(invoice_id)),
        invoice_type=resolved_type,
        finality=fin,
        status=InvoiceStatus.PROVISIONAL if fin is InvoiceFinality.PROVISIONAL else InvoiceStatus.FINAL,
        seller=seller,
        buyer=buyer,
        invoice_date=invoice_date,
        due_date=_resolve_due(invoice_date, due_date, payment_terms, calendar=calendar),
        currency=currency,
        line_items=tuple(line_items),
        linked_obligations=tuple(links),
        payment_terms=payment_terms,
        supporting_documents=tuple(supporting_documents),
        external_invoice_number=external_invoice_number,
    )

    updated_cfs: list[CashFlow] = []
    for idx, cf in enumerate(cfs):
        inv_ref = inv.to_reference(line_item_id=f"LINE-{idx + 1}")
        updated_meta = replace(cf.metadata, invoice_reference=inv_ref)
        updated_state = (
            replace(cf.state, invoice_status=inv.status)
            if cf.state is not None
            else None
        )
        updated_cfs.append(replace(cf, metadata=updated_meta, state=updated_state))

    return CashFlowInvoiceGenerationResult(
        invoice=inv,
        linked_cashflows=tuple(updated_cfs),
        created_duplicate_obligations=False,
    )
