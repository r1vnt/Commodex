"""Immutable commercial invoice objects, line items, payment terms, supporting documents, and obligation links."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import InvoiceStatus, RecordStatus, SettlementMethod
from ..identifiers import (
    AgreementId,
    CashFlowId,
    CommodityId,
    ContractId,
    CurrencyCode,
    InstrumentId,
    InvoiceId,
    LegId,
    LocationId,
    ObligationId,
    TradeId,
)
from ..metadata import DateWindow
from ..money import Money, _exact_decimal
from ..references import AgreementReference, InvoiceReference, PartyReference
from ..schedules.payment_lags import PaymentLag, apply_payment_lag
from .enums import InvoiceFinality, InvoiceLineKind, InvoiceType, SupportingDocumentKind

__all__ = (
    "SupportingDocumentReference",
    "PaymentTerms",
    "ObligationLink",
    "InvoiceLineItem",
    "InvoiceRevisionLink",
    "Invoice",
)

_ZERO = Decimal("0")


def _freeze_attrs(attrs: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not attrs:
        return MappingProxyType({})
    return MappingProxyType({str(k): v for k, v in sorted(attrs.items(), key=lambda kv: str(kv[0]))})


@dataclass(frozen=True, slots=True, kw_only=True)
class SupportingDocumentReference:
    """Typed reference to a commercial, logistics, inspection, assay, or customs supporting document."""

    document_id: str
    kind: SupportingDocumentKind
    document_number: str | None = None
    issued_date: date | None = None
    issuer: str | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "document_id", _text(self.document_id, "document_id"))
        k = (
            self.kind
            if isinstance(self.kind, SupportingDocumentKind)
            else SupportingDocumentKind(str(self.kind))
        )
        object.__setattr__(self, "kind", k)
        if self.issued_date is not None and type(self.issued_date) is not date:
            raise TypeError("issued_date must be a datetime.date or None")


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentTerms:
    """Contractual billing and payment terms governing an invoice's due date and settlement."""

    terms_code: str
    payment_lag: PaymentLag | None = None
    net_days: int | None = None
    early_payment_discount_rate: Decimal | None = None
    early_payment_days: int | None = None
    settlement_method: SettlementMethod | None = None
    agreement_reference: AgreementReference | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "terms_code", _text(self.terms_code, "terms_code"))
        if self.payment_lag is not None and not isinstance(self.payment_lag, PaymentLag):
            raise TypeError("payment_lag must be a PaymentLag or None")
        if self.net_days is not None:
            if not isinstance(self.net_days, int) or isinstance(self.net_days, bool) or self.net_days < 0:
                raise ValueError("net_days must be a non-negative integer")
        if self.early_payment_discount_rate is not None:
            r = _exact_decimal(self.early_payment_discount_rate, "early_payment_discount_rate")
            if r < _ZERO or r >= Decimal("1"):
                raise ValueError("early_payment_discount_rate must be in [0, 1)")
            object.__setattr__(self, "early_payment_discount_rate", r)
        if self.early_payment_days is not None:
            if not isinstance(self.early_payment_days, int) or isinstance(self.early_payment_days, bool) or self.early_payment_days < 0:
                raise ValueError("early_payment_days must be a non-negative integer")
        if self.settlement_method is not None and not isinstance(self.settlement_method, SettlementMethod):
            object.__setattr__(self, "settlement_method", SettlementMethod(str(self.settlement_method)))

    def resolve_due_date(self, invoice_date: date, *, calendar: Any = None) -> date | None:
        """Compute due date from `invoice_date` using `payment_lag` or `net_days`."""
        if self.payment_lag is not None:
            _, adjusted = apply_payment_lag(invoice_date, self.payment_lag, calendar=calendar)
            return adjusted
        if self.net_days is not None:
            _, adjusted = apply_payment_lag(invoice_date, PaymentLag.calendar_days(self.net_days), calendar=calendar)
            return adjusted
        return None


@dataclass(frozen=True, slots=True, kw_only=True)
class ObligationLink:
    """Non-duplicating link tying an invoice back to an underlying contractual obligation and/or cashflow."""

    obligation_id: ObligationId
    instrument_id: InstrumentId
    cashflow_id: CashFlowId | None = None
    leg_id: LegId | None = None
    billed_amount: Decimal | None = None
    billing_fraction: Decimal | None = None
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
        object.__setattr__(self, "obligation_id", oid)
        object.__setattr__(self, "instrument_id", iid)
        if self.cashflow_id is not None and not isinstance(self.cashflow_id, CashFlowId):
            object.__setattr__(self, "cashflow_id", CashFlowId(str(self.cashflow_id)))
        if self.leg_id is not None and not isinstance(self.leg_id, LegId):
            object.__setattr__(self, "leg_id", LegId(str(self.leg_id)))
        if self.billed_amount is not None:
            object.__setattr__(self, "billed_amount", _exact_decimal(self.billed_amount, "billed_amount"))
        if self.billing_fraction is not None:
            bf = _exact_decimal(self.billing_fraction, "billing_fraction")
            if bf <= _ZERO or bf > Decimal("1"):
                raise ValueError(f"billing_fraction must be in (0, 1], got {bf}")
            object.__setattr__(self, "billing_fraction", bf)


@dataclass(frozen=True, slots=True, kw_only=True)
class InvoiceLineItem:
    """Single commercial invoice line item with quantity, unit price, gross, discounts, adjustments, and taxes."""

    line_item_id: str
    kind: InvoiceLineKind
    description: str
    currency: CurrencyCode
    commodity_quantity: Decimal | None = None
    quantity_unit: str | None = None
    unit_price: Decimal | None = None
    gross_amount: Decimal | None = None
    discount_amount: Decimal = _ZERO
    credit_amount: Decimal = _ZERO
    adjustment_amount: Decimal = _ZERO
    tax_amount: Decimal = _ZERO
    other_charges_amount: Decimal = _ZERO
    obligation_id: ObligationId | None = None
    cashflow_id: CashFlowId | None = None
    instrument_id: InstrumentId | None = None
    commodity_id: CommodityId | None = None
    delivery_period: DateWindow | None = None
    delivery_location_id: LocationId | None = None
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "line_item_id", _text(self.line_item_id, "line_item_id"))
        k = self.kind if isinstance(self.kind, InvoiceLineKind) else InvoiceLineKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "description", _text(self.description, "description"))
        curr = self.currency if isinstance(self.currency, CurrencyCode) else CurrencyCode(str(self.currency))
        object.__setattr__(self, "currency", curr)

        qty: Decimal | None = None
        if self.commodity_quantity is not None:
            qty = _exact_decimal(self.commodity_quantity, "commodity_quantity")
            if qty < _ZERO:
                raise ValueError("commodity_quantity must be >= 0")
        up: Decimal | None = None
        if self.unit_price is not None:
            up = _exact_decimal(self.unit_price, "unit_price")

        if self.gross_amount is not None:
            gross = _exact_decimal(self.gross_amount, "gross_amount")
        elif qty is not None and up is not None:
            gross = qty * up
        else:
            raise ValueError("InvoiceLineItem requires gross_amount or both commodity_quantity and unit_price")

        disc = _exact_decimal(self.discount_amount, "discount_amount")
        cred = _exact_decimal(self.credit_amount, "credit_amount")
        adj = _exact_decimal(self.adjustment_amount, "adjustment_amount")
        tax = _exact_decimal(self.tax_amount, "tax_amount")
        oth = _exact_decimal(self.other_charges_amount, "other_charges_amount")
        if disc < _ZERO or cred < _ZERO or tax < _ZERO or oth < _ZERO:
            raise ValueError("discount_amount, credit_amount, tax_amount, and other_charges_amount must be >= 0")

        object.__setattr__(self, "commodity_quantity", qty)
        object.__setattr__(self, "unit_price", up)
        object.__setattr__(self, "gross_amount", gross)
        object.__setattr__(self, "discount_amount", disc)
        object.__setattr__(self, "credit_amount", cred)
        object.__setattr__(self, "adjustment_amount", adj)
        object.__setattr__(self, "tax_amount", tax)
        object.__setattr__(self, "other_charges_amount", oth)

        if self.obligation_id is not None and not isinstance(self.obligation_id, ObligationId):
            object.__setattr__(self, "obligation_id", ObligationId(str(self.obligation_id)))
        if self.cashflow_id is not None and not isinstance(self.cashflow_id, CashFlowId):
            object.__setattr__(self, "cashflow_id", CashFlowId(str(self.cashflow_id)))
        if self.instrument_id is not None and not isinstance(self.instrument_id, InstrumentId):
            object.__setattr__(self, "instrument_id", InstrumentId(str(self.instrument_id)))
        if self.commodity_id is not None and not isinstance(self.commodity_id, CommodityId):
            object.__setattr__(self, "commodity_id", CommodityId(str(self.commodity_id)))
        if self.delivery_location_id is not None and not isinstance(self.delivery_location_id, LocationId):
            object.__setattr__(self, "delivery_location_id", LocationId(str(self.delivery_location_id)))
        object.__setattr__(self, "attributes", _freeze_attrs(self.attributes))

    @property
    def net_before_tax(self) -> Decimal:
        assert self.gross_amount is not None
        return self.gross_amount - self.discount_amount - self.credit_amount + self.adjustment_amount

    @property
    def total_amount(self) -> Decimal:
        return self.net_before_tax + self.tax_amount + self.other_charges_amount


@dataclass(frozen=True, slots=True, kw_only=True)
class InvoiceRevisionLink:
    """Lineage linking corrected, final, credit-note, or debit-note invoices to prior invoices."""

    prior_invoice_ids: tuple[InvoiceId, ...] = ()
    superseded_by_id: InvoiceId | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        pids = tuple(
            pid if isinstance(pid, InvoiceId) else InvoiceId(str(pid))
            for pid in self.prior_invoice_ids
        )
        object.__setattr__(self, "prior_invoice_ids", pids)
        if self.superseded_by_id is not None and not isinstance(self.superseded_by_id, InvoiceId):
            object.__setattr__(self, "superseded_by_id", InvoiceId(str(self.superseded_by_id)))


@dataclass(frozen=True, kw_only=True)
class Invoice:
    """Immutable commercial invoice strictly separated from contractual obligations and actual payments.

    An invoice references one or more contractual obligations (without duplicating them as new economic
    obligations) and tracks billing-level line items, gross/net consideration, discounts, credits,
    adjustments, taxes, other charges, supporting documents, and outstanding balance.
    """

    invoice_id: InvoiceId
    version: int = 1
    invoice_type: InvoiceType
    finality: InvoiceFinality
    seller: PartyReference
    buyer: PartyReference
    invoice_date: date
    due_date: date | None
    currency: CurrencyCode
    line_items: tuple[InvoiceLineItem, ...]
    linked_obligations: tuple[ObligationLink, ...] = ()
    payment_terms: PaymentTerms | None = None
    invoice_level_discounts: Decimal = _ZERO
    invoice_level_credits: Decimal = _ZERO
    invoice_level_adjustments: Decimal = _ZERO
    invoice_level_taxes: Decimal = _ZERO
    invoice_level_other_charges: Decimal = _ZERO
    prior_provisional_invoiced_amount: Decimal = _ZERO
    paid_amount: Decimal = _ZERO
    supporting_documents: tuple[SupportingDocumentReference, ...] = ()
    status: InvoiceStatus = InvoiceStatus.PROVISIONAL
    record_status: RecordStatus = RecordStatus.ORIGINAL
    revision: InvoiceRevisionLink | None = None
    external_invoice_number: str | None = None
    trade_id: TradeId | None = None
    contract_id: ContractId | None = None
    agreement_id: AgreementId | None = None
    creates_duplicate_obligation: bool = field(default=False, init=False)
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        iid = self.invoice_id if isinstance(self.invoice_id, InvoiceId) else InvoiceId(str(self.invoice_id))
        if not isinstance(self.version, int) or isinstance(self.version, bool) or self.version < 1:
            raise ValueError("Invoice.version must be an integer >= 1")
        it = self.invoice_type if isinstance(self.invoice_type, InvoiceType) else InvoiceType(str(self.invoice_type))
        fin = (
            self.finality
            if isinstance(self.finality, InvoiceFinality)
            else InvoiceFinality(str(self.finality))
        )
        if type(self.invoice_date) is not date:
            raise TypeError("Invoice.invoice_date must be a datetime.date")
        if self.due_date is not None and type(self.due_date) is not date:
            raise TypeError("Invoice.due_date must be a datetime.date or None")
        curr = self.currency if isinstance(self.currency, CurrencyCode) else CurrencyCode(str(self.currency))

        items = tuple(self.line_items)
        if not items:
            raise ValueError("Invoice must contain at least one InvoiceLineItem")
        seen_ids: set[str] = set()
        for item in items:
            if not isinstance(item, InvoiceLineItem):
                raise TypeError(f"Expected InvoiceLineItem, got {type(item).__name__}")
            if item.currency != curr:
                raise ValueError(
                    f"Line item {item.line_item_id!r} currency ({item.currency}) does not match invoice currency ({curr})"
                )
            if item.line_item_id in seen_ids:
                raise ValueError(f"Duplicate line_item_id {item.line_item_id!r} on invoice {iid}")
            seen_ids.add(item.line_item_id)

        links = tuple(self.linked_obligations)
        for lk in links:
            if not isinstance(lk, ObligationLink):
                raise TypeError(f"Expected ObligationLink, got {type(lk).__name__}")

        docs = tuple(self.supporting_documents)
        for doc in docs:
            if not isinstance(doc, SupportingDocumentReference):
                raise TypeError(f"Expected SupportingDocumentReference, got {type(doc).__name__}")

        ild = _exact_decimal(self.invoice_level_discounts, "invoice_level_discounts")
        ilc = _exact_decimal(self.invoice_level_credits, "invoice_level_credits")
        ila = _exact_decimal(self.invoice_level_adjustments, "invoice_level_adjustments")
        ilt = _exact_decimal(self.invoice_level_taxes, "invoice_level_taxes")
        ilo = _exact_decimal(self.invoice_level_other_charges, "invoice_level_other_charges")
        ppi = _exact_decimal(self.prior_provisional_invoiced_amount, "prior_provisional_invoiced_amount")
        paid = _exact_decimal(self.paid_amount, "paid_amount")
        if ild < _ZERO or ilc < _ZERO or ilt < _ZERO or ilo < _ZERO or ppi < _ZERO or paid < _ZERO:
            raise ValueError(
                "invoice_level_discounts, invoice_level_credits, invoice_level_taxes, "
                "invoice_level_other_charges, prior_provisional_invoiced_amount, and paid_amount must be >= 0"
            )

        st = self.status if isinstance(self.status, InvoiceStatus) else InvoiceStatus(str(self.status))
        rs = self.record_status if isinstance(self.record_status, RecordStatus) else RecordStatus(str(self.record_status))

        object.__setattr__(self, "invoice_id", iid)
        object.__setattr__(self, "invoice_type", it)
        object.__setattr__(self, "finality", fin)
        object.__setattr__(self, "currency", curr)
        object.__setattr__(self, "line_items", items)
        object.__setattr__(self, "linked_obligations", links)
        object.__setattr__(self, "supporting_documents", docs)
        object.__setattr__(self, "invoice_level_discounts", ild)
        object.__setattr__(self, "invoice_level_credits", ilc)
        object.__setattr__(self, "invoice_level_adjustments", ila)
        object.__setattr__(self, "invoice_level_taxes", ilt)
        object.__setattr__(self, "invoice_level_other_charges", ilo)
        object.__setattr__(self, "prior_provisional_invoiced_amount", ppi)
        object.__setattr__(self, "paid_amount", paid)
        object.__setattr__(self, "status", st)
        object.__setattr__(self, "record_status", rs)
        if self.trade_id is not None and not isinstance(self.trade_id, TradeId):
            object.__setattr__(self, "trade_id", TradeId(str(self.trade_id)))
        if self.contract_id is not None and not isinstance(self.contract_id, ContractId):
            object.__setattr__(self, "contract_id", ContractId(str(self.contract_id)))
        if self.agreement_id is not None and not isinstance(self.agreement_id, AgreementId):
            object.__setattr__(self, "agreement_id", AgreementId(str(self.agreement_id)))
        object.__setattr__(self, "attributes", _freeze_attrs(self.attributes))

    @property
    def commodity_quantities_by_unit(self) -> dict[str, Decimal]:
        """Total commodity quantity across line items grouped by explicit unit."""
        totals: dict[str, Decimal] = {}
        for item in self.line_items:
            if item.commodity_quantity is not None:
                unit = item.quantity_unit or "unit"
                totals[unit] = totals.get(unit, _ZERO) + item.commodity_quantity
        return totals

    @property
    def total_commodity_quantity(self) -> Decimal | None:
        """Total commodity quantity when all quantity-bearing line items share a single unit."""
        by_unit = self.commodity_quantities_by_unit
        if len(by_unit) == 1:
            return next(iter(by_unit.values()))
        return None

    @property
    def average_unit_price(self) -> Decimal | None:
        """Quantity-weighted average unit price across commodity line items sharing one unit."""
        by_unit = self.commodity_quantities_by_unit
        if len(by_unit) != 1:
            return None
        total_qty = next(iter(by_unit.values()))
        if total_qty == _ZERO:
            return None
        commodity_gross = sum(
            (item.gross_amount for item in self.line_items if item.commodity_quantity is not None and item.gross_amount is not None),
            _ZERO,
        )
        return commodity_gross / total_qty

    @property
    def gross_consideration(self) -> Decimal:
        """Sum of gross amounts across all invoice line items."""
        return sum((item.gross_amount for item in self.line_items if item.gross_amount is not None), _ZERO)

    @property
    def total_discounts_and_credits(self) -> Decimal:
        """Combined line-level and invoice-level discounts and credits."""
        line_disc = sum((item.discount_amount + item.credit_amount for item in self.line_items), _ZERO)
        return line_disc + self.invoice_level_discounts + self.invoice_level_credits

    @property
    def total_adjustments(self) -> Decimal:
        """Combined line-level and invoice-level signed adjustments."""
        line_adj = sum((item.adjustment_amount for item in self.line_items), _ZERO)
        return line_adj + self.invoice_level_adjustments

    @property
    def total_taxes(self) -> Decimal:
        """Combined line-level and invoice-level taxes."""
        line_tax = sum((item.tax_amount for item in self.line_items), _ZERO)
        return line_tax + self.invoice_level_taxes

    @property
    def total_other_charges(self) -> Decimal:
        """Combined line-level and invoice-level additional charges."""
        line_oth = sum((item.other_charges_amount for item in self.line_items), _ZERO)
        return line_oth + self.invoice_level_other_charges

    @property
    def total_invoice_amount(self) -> Decimal:
        """Total invoice value before deducting any prior provisional invoices."""
        return (
            self.gross_consideration
            - self.total_discounts_and_credits
            + self.total_adjustments
            + self.total_taxes
            + self.total_other_charges
        )

    @property
    def net_payable_amount(self) -> Decimal:
        """Net amount payable on this invoice after deducting any prior provisional invoiced amount.

        For a :attr:`InvoiceType.CREDIT_NOTE`, this is non-positive (representing a reduction in
        payable consideration owed by the buyer to the seller).
        """
        raw = self.total_invoice_amount - self.prior_provisional_invoiced_amount
        if self.invoice_type is InvoiceType.CREDIT_NOTE and raw > _ZERO:
            return -raw
        return raw

    @property
    def outstanding_amount(self) -> Decimal:
        """Remaining unpaid balance on this invoice (signed: negative indicates credit owed to buyer)."""
        if self.invoice_type is InvoiceType.CREDIT_NOTE:
            return self.net_payable_amount + self.paid_amount
        return self.net_payable_amount - self.paid_amount

    @property
    def total_money(self) -> Money:
        """Net payable invoice amount expressed as :class:`Money`."""
        return Money(self.net_payable_amount, self.currency)

    @property
    def outstanding_money(self) -> Money:
        """Outstanding balance expressed as :class:`Money`."""
        return Money(self.outstanding_amount, self.currency)

    @property
    def referenced_obligation_ids(self) -> tuple[ObligationId, ...]:
        """Deduplicated ordered tuple of all contractual obligation IDs referenced on this invoice."""
        seen: dict[ObligationId, None] = {}
        for lk in self.linked_obligations:
            seen[lk.obligation_id] = None
        for item in self.line_items:
            if item.obligation_id is not None:
                seen[item.obligation_id] = None
        return tuple(seen.keys())

    @property
    def referenced_cashflow_ids(self) -> tuple[CashFlowId, ...]:
        """Deduplicated ordered tuple of all underlying cashflow IDs billed on this invoice."""
        seen: dict[CashFlowId, None] = {}
        for lk in self.linked_obligations:
            if lk.cashflow_id is not None:
                seen[lk.cashflow_id] = None
        for item in self.line_items:
            if item.cashflow_id is not None:
                seen[item.cashflow_id] = None
        return tuple(seen.keys())

    @property
    def is_provisional(self) -> bool:
        return self.finality is InvoiceFinality.PROVISIONAL

    @property
    def is_final(self) -> bool:
        return self.finality is InvoiceFinality.FINAL

    def to_reference(self, *, line_item_id: str | None = None) -> InvoiceReference:
        """Build an :class:`InvoiceReference` suitable for attaching to an underlying :class:`CashFlow`."""
        return InvoiceReference(
            invoice_id=self.invoice_id,
            invoice_kind=self.invoice_type.value,
            line_item_id=line_item_id,
            external_invoice_number=self.external_invoice_number,
        )

    def with_status(self, status: InvoiceStatus) -> Invoice:
        """Return a new :class:`Invoice` with updated :class:`InvoiceStatus`."""
        return replace(self, status=status)

    def with_paid_amount(self, paid_amount: Decimal) -> Invoice:
        """Return a new :class:`Invoice` reflecting updated paid/allocated cash amount."""
        return replace(self, paid_amount=_exact_decimal(paid_amount, "paid_amount"))

    def mark_superseded(self, superseded_by_id: InvoiceId | str, *, reason: str | None = None) -> Invoice:
        """Return a new :class:`Invoice` marked as superseded by a corrected or replacement invoice."""
        prior_ids = self.revision.prior_invoice_ids if self.revision is not None else ()
        return replace(
            self,
            record_status=RecordStatus.SUPERSEDED,
            revision=InvoiceRevisionLink(
                prior_invoice_ids=prior_ids,
                superseded_by_id=superseded_by_id if isinstance(superseded_by_id, InvoiceId) else InvoiceId(str(superseded_by_id)),
                reason=reason or "Superseded by corrected invoice",
            ),
        )
