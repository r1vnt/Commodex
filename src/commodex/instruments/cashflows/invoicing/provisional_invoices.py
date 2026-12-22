"""Provisional billing: invoice a percentage of an estimate, and track what is still awaiting a final invoice.

Commodity cargoes are often billed before the final quantity, quality or price
is known: the seller invoices, say, 90% of the estimated value at loading and
issues a final invoice once assays and price averages are in. This module
builds that provisional invoice from estimated lines, and tells which
provisional invoices are still open, meaning no active final invoice has
reconciled them.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ..enums import RecordStatus
from ..identifiers import CurrencyCode, InvoiceId, ObligationId
from ..money import _exact_decimal
from ..references import PartyReference
from .builders import build_provisional_invoice
from .enums import InvoiceType
from .line_items import scale_line_item
from .models import Invoice, InvoiceLineItem, ObligationLink, PaymentTerms

__all__ = [
    "build_provisional_from_estimate",
    "finalised_provisional_ids",
    "open_provisional_invoices",
    "provisional_exposure",
    "provisional_percentage_of",
]

_ZERO = Decimal("0")


def provisional_percentage_of(invoice: Invoice) -> Decimal | None:
    """The billed percentage recorded on a provisional invoice, if any."""
    raw = invoice.attributes.get("provisional_percentage")
    return Decimal(str(raw)) if raw is not None else None


def build_provisional_from_estimate(
    estimated_lines: Sequence[InvoiceLineItem],
    *,
    invoice_id: InvoiceId | str,
    seller: PartyReference,
    buyer: PartyReference,
    invoice_date: date,
    percentage: Decimal | int | str = Decimal("1"),
    currency: CurrencyCode | str | None = None,
    linked_obligations: Sequence[ObligationLink] = (),
    payment_terms: PaymentTerms | None = None,
    due_date: date | None = None,
    decimal_places: int | None = None,
    **kwargs: Any,
) -> Invoice:
    """A provisional invoice for ``percentage`` of the estimated lines' value.

    Each line is scaled (amounts only; quantity and price stay as estimated),
    so the invoice shows the full estimated cargo with the billed share.
    Links with a ``billed_amount`` are scaled too, and get the percentage as
    their ``billing_fraction``.
    """
    pct = _exact_decimal(percentage, "percentage")
    if pct <= _ZERO or pct > 1:
        raise ValueError(f"percentage must be in (0, 1], got {pct}")
    lines = tuple(estimated_lines)
    if not lines:
        raise ValueError("A provisional invoice needs at least one estimated line")
    ccy = CurrencyCode(str(currency)) if currency is not None else lines[0].currency
    scaled = tuple(scale_line_item(line, pct, decimal_places=decimal_places) for line in lines)
    links = tuple(
        ObligationLink(
            obligation_id=lk.obligation_id,
            instrument_id=lk.instrument_id,
            cashflow_id=lk.cashflow_id,
            leg_id=lk.leg_id,
            billed_amount=lk.billed_amount * pct if lk.billed_amount is not None else None,
            billing_fraction=pct,
            description=lk.description,
        )
        for lk in linked_obligations
    )
    return build_provisional_invoice(
        invoice_id=invoice_id, seller=seller, buyer=buyer, invoice_date=invoice_date, currency=ccy,
        line_items=scaled, linked_obligations=links, payment_terms=payment_terms, due_date=due_date,
        provisional_percentage=pct, **kwargs,
    )


def finalised_provisional_ids(invoices: Iterable[Invoice]) -> frozenset[InvoiceId]:
    """Provisional invoices already reconciled by an active final invoice."""
    out: set[InvoiceId] = set()
    for inv in invoices:
        if inv.invoice_type is InvoiceType.FINAL and inv.record_status is not RecordStatus.SUPERSEDED and inv.revision:
            out.update(inv.revision.prior_invoice_ids)
    return frozenset(out)


def open_provisional_invoices(invoices: Iterable[Invoice]) -> tuple[Invoice, ...]:
    """Active provisional invoices that no final invoice has reconciled yet."""
    items = list(invoices)
    done = finalised_provisional_ids(items)
    return tuple(
        inv for inv in items
        if inv.is_provisional and inv.record_status is not RecordStatus.SUPERSEDED and inv.invoice_id not in done
    )


def provisional_exposure(invoices: Iterable[Invoice]) -> Mapping[ObligationId | str, Mapping[CurrencyCode, Decimal]]:
    """Amount provisionally billed and not yet finalised, per obligation and currency.

    An invoice covering several obligations is split by its links'
    ``billed_amount`` when every link has one; otherwise it's reported under
    the key ``"unallocated"``.
    """
    out: dict[ObligationId | str, dict[CurrencyCode, Decimal]] = {}

    def add(key: ObligationId | str, ccy: CurrencyCode, amount: Decimal) -> None:
        row = out.setdefault(key, {})
        row[ccy] = row.get(ccy, _ZERO) + amount

    for inv in open_provisional_invoices(invoices):
        obligations = inv.referenced_obligation_ids
        links = inv.linked_obligations
        if len(obligations) == 1:
            add(obligations[0], inv.currency, inv.net_payable_amount)
        elif links and all(lk.billed_amount is not None for lk in links):
            for lk in links:
                add(lk.obligation_id, inv.currency, lk.billed_amount)
        else:
            add("unallocated", inv.currency, inv.net_payable_amount)
    return MappingProxyType({k: MappingProxyType(v) for k, v in sorted(out.items(), key=lambda kv: str(kv[0]))})
