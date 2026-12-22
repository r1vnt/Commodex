"""Final invoices that reconcile provisional billing, with the true-up shown explicitly.

:func:`~.builders.build_final_invoice` already deducts prior provisional
invoices. :func:`build_final_from_provisionals` adds the workflow around it:
it checks the provisionals belong together (same seller, buyer and currency,
not superseded, not already finalised), takes parties, currency and
obligation links from them, and returns the invoice with a
:class:`TrueUpBreakdown`.

A negative true-up means the provisional billing exceeded the final value:
the seller owes the buyer the difference, and the final invoice's net payable
is negative.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ..enums import RecordStatus
from ..identifiers import CurrencyCode, InvoiceId
from .builders import build_final_invoice
from .models import Invoice, InvoiceLineItem, ObligationLink
from .provisional_invoices import finalised_provisional_ids

__all__ = [
    "FinalInvoiceResult",
    "TrueUpBreakdown",
    "TrueUpDirection",
    "build_final_from_provisionals",
    "compute_true_up",
]

_ZERO = Decimal("0")


class TrueUpDirection(StrEnum):
    BUYER_PAYS = "buyer_pays"
    SELLER_REFUNDS = "seller_refunds"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class TrueUpBreakdown:
    """Final value against provisional billing, in one currency."""

    currency: CurrencyCode
    final_total: Decimal
    provisional_total: Decimal
    provisional_invoice_ids: tuple[InvoiceId, ...]

    @property
    def true_up(self) -> Decimal:
        """Final minus provisional: positive means the buyer pays more."""
        return self.final_total - self.provisional_total

    @property
    def direction(self) -> TrueUpDirection:
        if self.true_up > 0:
            return TrueUpDirection.BUYER_PAYS
        if self.true_up < 0:
            return TrueUpDirection.SELLER_REFUNDS
        return TrueUpDirection.NONE


def compute_true_up(final_lines: Sequence[InvoiceLineItem], provisionals: Sequence[Invoice]) -> TrueUpBreakdown:
    """Final line total against the provisional invoices' net payable."""
    if not final_lines:
        raise ValueError("Final lines are required")
    ccy = final_lines[0].currency
    if any(line.currency != ccy for line in final_lines) or any(p.currency != ccy for p in provisionals):
        raise ValueError("Final lines and provisional invoices must share one currency")
    return TrueUpBreakdown(
        ccy,
        sum((line.total_amount for line in final_lines), _ZERO),
        sum((p.net_payable_amount for p in provisionals), _ZERO),
        tuple(p.invoice_id for p in provisionals),
    )


@dataclass(frozen=True, slots=True)
class FinalInvoiceResult:
    invoice: Invoice
    true_up: TrueUpBreakdown


def build_final_from_provisionals(
    provisionals: Sequence[Invoice],
    final_lines: Sequence[InvoiceLineItem],
    *,
    invoice_id: InvoiceId | str,
    invoice_date: date,
    existing_invoices: Iterable[Invoice] = (),
    linked_obligations: Sequence[ObligationLink] | None = None,
    **kwargs: Any,
) -> FinalInvoiceResult:
    """The final invoice for ``provisionals``, priced by ``final_lines``.

    ``existing_invoices`` lets the check catch provisionals already reconciled
    by another final invoice. Obligation links default to the provisionals'
    links with the billing fraction and amount cleared, since the final invoice
    bills the full value.
    """
    provs = tuple(provisionals)
    if not provs:
        raise ValueError("At least one provisional invoice is required")
    first = provs[0]
    done = finalised_provisional_ids(existing_invoices)
    for p in provs:
        if not isinstance(p, Invoice):
            raise TypeError(f"Expected Invoice, got {type(p).__name__}")
        if not p.is_provisional:
            raise ValueError(f"Invoice {p.invoice_id} is not provisional")
        if p.record_status is RecordStatus.SUPERSEDED:
            raise ValueError(f"Provisional invoice {p.invoice_id} is superseded")
        if p.invoice_id in done:
            raise ValueError(f"Provisional invoice {p.invoice_id} is already finalised")
        if (p.seller.party_id, p.buyer.party_id, p.currency) != (first.seller.party_id, first.buyer.party_id, first.currency):
            raise ValueError(f"Provisional invoice {p.invoice_id} has different parties or currency")
    if len({p.invoice_id for p in provs}) != len(provs):
        raise ValueError("Provisional invoices are repeated")

    breakdown = compute_true_up(tuple(final_lines), provs)
    if linked_obligations is None:
        seen: dict[tuple, ObligationLink] = {}
        for p in provs:
            for lk in p.linked_obligations:
                key = (lk.obligation_id, lk.cashflow_id, lk.leg_id)
                seen.setdefault(key, ObligationLink(
                    obligation_id=lk.obligation_id, instrument_id=lk.instrument_id,
                    cashflow_id=lk.cashflow_id, leg_id=lk.leg_id, description=lk.description,
                ))
        linked_obligations = tuple(seen.values())
    invoice = build_final_invoice(
        invoice_id=invoice_id,
        seller=first.seller,
        buyer=first.buyer,
        invoice_date=invoice_date,
        currency=first.currency,
        line_items=tuple(final_lines),
        prior_provisional_invoices=provs,
        linked_obligations=linked_obligations,
        trade_id=kwargs.pop("trade_id", first.trade_id),
        contract_id=kwargs.pop("contract_id", first.contract_id),
        agreement_id=kwargs.pop("agreement_id", first.agreement_id),
        payment_terms=kwargs.pop("payment_terms", first.payment_terms),
        **kwargs,
    )
    return FinalInvoiceResult(invoice, breakdown)
