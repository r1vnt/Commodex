"""Issue debit notes that claim more against an invoice, and apply them in the ledger.

A debit note bills an amount the original invoice missed: demurrage, a
quality premium, an under-invoiced quantity. :func:`debit_note_for_invoice`
builds one from an amount or from itemised charge lines, taking parties,
currency and obligation links from the target. :func:`apply_debit_note`
applies it through the shared :func:`~.credit_notes.apply_note`.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from ..identifiers import InvoiceId
from ..money import _exact_decimal
from .allocations import InvoicingLedger
from .builders import build_debit_note
from .credit_notes import _links_for, apply_note
from .enums import InvoiceLineKind, InvoiceType
from .models import Invoice, InvoiceLineItem

__all__ = ["apply_debit_note", "debit_note_for_invoice"]

_ZERO = Decimal("0")


def debit_note_for_invoice(
    target: Invoice,
    *,
    invoice_id: InvoiceId | str,
    invoice_date: date,
    reason: str,
    amount: Decimal | int | str | None = None,
    line_items: Sequence[InvoiceLineItem] | None = None,
    kind: InvoiceLineKind = InvoiceLineKind.ADJUSTMENT,
    **kwargs: Any,
) -> Invoice:
    """A debit note against ``target`` for ``amount`` (one line of ``kind``) or for itemised ``line_items``."""
    if not isinstance(target, Invoice):
        raise TypeError(f"Expected Invoice, got {type(target).__name__}")
    if target.invoice_type in {InvoiceType.CREDIT_NOTE, InvoiceType.DEBIT_NOTE}:
        raise ValueError("Debit notes are issued against invoices, not against other notes")
    if (amount is None) == (line_items is None):
        raise ValueError("Give exactly one of amount or line_items")
    if amount is not None:
        value = _exact_decimal(amount, "amount")
        if value <= _ZERO:
            raise ValueError("Debit amount must be positive")
        lines: tuple[InvoiceLineItem, ...] = (InvoiceLineItem(
            line_item_id="DN-1", kind=kind, description=reason, currency=target.currency, gross_amount=value,
        ),)
    else:
        lines = tuple(line_items)
        if sum((line.total_amount for line in lines), _ZERO) <= _ZERO:
            raise ValueError("A debit note must claim a positive total")
    return build_debit_note(
        invoice_id=invoice_id,
        seller=target.seller,
        buyer=target.buyer,
        invoice_date=invoice_date,
        currency=target.currency,
        line_items=lines,
        target_invoice_ids=(target.invoice_id,),
        reason=reason,
        linked_obligations=kwargs.pop("linked_obligations", _links_for(target)),
        **kwargs,
    )


def apply_debit_note(
    ledger: InvoicingLedger,
    note_id: InvoiceId | str,
    target_id: InvoiceId | str | None = None,
    *,
    application_date: date,
    amount: Decimal | int | str | None = None,
) -> InvoicingLedger:
    """Apply a debit note, by default to the invoice it was issued against."""
    note = ledger.invoices.get(InvoiceId(str(note_id)))
    if note is None:
        raise KeyError(f"Unknown note {note_id}")
    if note.invoice_type is not InvoiceType.DEBIT_NOTE:
        raise ValueError(f"Invoice {note.invoice_id} is not a debit note")
    if target_id is None:
        targets = note.revision.prior_invoice_ids if note.revision else ()
        if len(targets) != 1:
            raise ValueError("The debit note targets several invoices; name one")
        target_id = targets[0]
    return apply_note(ledger, note.invoice_id, target_id, application_date=application_date, amount=amount)
