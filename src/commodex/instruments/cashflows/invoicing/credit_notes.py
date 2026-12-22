"""Issue credit notes against invoices and apply them in the ledger.

A credit note reduces what the buyer owes. Its lines carry positive amounts,
and :attr:`~.models.Invoice.net_payable_amount` turns the total negative.
Helpers here:

* :func:`credit_note_for_invoice` builds a full reversal (the target's lines
  copied) or a partial credit for a stated amount;
* :func:`note_remaining` and :func:`apply_note` work with any note (credit or
  debit) in an :class:`~.allocations.InvoicingLedger`. When no amount is given,
  :func:`apply_note` applies as much as both the note and the target allow.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from ..identifiers import InvoiceId
from ..money import _exact_decimal
from .allocations import InvoicingLedger, NoteApplication
from .builders import build_credit_note
from .enums import InvoiceLineKind, InvoiceType
from .line_items import renumber_lines
from .models import Invoice, InvoiceLineItem, ObligationLink

__all__ = [
    "apply_note",
    "credit_note_for_invoice",
    "note_remaining",
]

_ZERO = Decimal("0")


def _links_for(target: Invoice) -> tuple[ObligationLink, ...]:
    return tuple(
        ObligationLink(obligation_id=lk.obligation_id, instrument_id=lk.instrument_id, cashflow_id=lk.cashflow_id,
                       leg_id=lk.leg_id, description=lk.description)
        for lk in target.linked_obligations
    )


def credit_note_for_invoice(
    target: Invoice,
    *,
    invoice_id: InvoiceId | str,
    invoice_date: date,
    reason: str,
    amount: Decimal | int | str | None = None,
    line_items: Sequence[InvoiceLineItem] | None = None,
    **kwargs: Any,
) -> Invoice:
    """A credit note against ``target``.

    Give ``amount`` for a single credit line, ``line_items`` for itemised
    credits, or neither for a full reversal of the target's lines. Parties,
    currency and obligation links come from the target. A note cannot credit a
    note: target a regular invoice.
    """
    if not isinstance(target, Invoice):
        raise TypeError(f"Expected Invoice, got {type(target).__name__}")
    if target.invoice_type in {InvoiceType.CREDIT_NOTE, InvoiceType.DEBIT_NOTE}:
        raise ValueError("Credit notes are issued against invoices, not against other notes")
    if amount is not None and line_items is not None:
        raise ValueError("Give amount or line_items, not both")
    if amount is not None:
        value = _exact_decimal(amount, "amount")
        if value <= _ZERO:
            raise ValueError("Credit amount must be positive")
        if value > target.net_payable_amount:
            raise ValueError(f"Credit {value} exceeds the invoice's net payable {target.net_payable_amount}")
        lines: tuple[InvoiceLineItem, ...] = (InvoiceLineItem(
            line_item_id="CN-1", kind=InvoiceLineKind.CREDIT, description=reason,
            currency=target.currency, gross_amount=value,
        ),)
    elif line_items is not None:
        lines = tuple(line_items)
    else:
        lines = renumber_lines(target.line_items, prefix="CN")
    return build_credit_note(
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


def note_remaining(ledger: InvoicingLedger, note_id: InvoiceId | str) -> Decimal:
    """What is left of a credit or debit note after its applications so far."""
    nid = InvoiceId(str(note_id))
    note = ledger.invoices.get(nid)
    if note is None:
        raise KeyError(f"Unknown note {nid}")
    if note.invoice_type not in {InvoiceType.CREDIT_NOTE, InvoiceType.DEBIT_NOTE}:
        raise ValueError(f"Invoice {nid} is not a credit or debit note")
    applied = sum((na.applied_amount for na in ledger.note_applications if na.note_invoice_id == nid), _ZERO)
    return abs(note.net_payable_amount) - applied


def apply_note(
    ledger: InvoicingLedger,
    note_id: InvoiceId | str,
    target_id: InvoiceId | str,
    *,
    application_date: date,
    amount: Decimal | int | str | None = None,
    application_id: str | None = None,
) -> InvoicingLedger:
    """Apply a note to a target invoice and return the updated ledger.

    With no ``amount``, a credit note applies the smaller of its remaining
    balance and the target's outstanding balance, and a debit note applies its
    whole remaining balance. Applying nothing (fully used note, settled target)
    returns the ledger unchanged.
    """
    nid, tid = InvoiceId(str(note_id)), InvoiceId(str(target_id))
    remaining = note_remaining(ledger, nid)
    note = ledger.invoices[nid]
    if amount is not None:
        value = _exact_decimal(amount, "amount")
    elif note.invoice_type is InvoiceType.CREDIT_NOTE:
        value = min(remaining, max(ledger.invoice_balance(tid).outstanding_amount, _ZERO))
    else:
        value = remaining
    if value <= _ZERO:
        return ledger
    app_id = application_id or f"APP-{nid}-{tid}-{sum(1 for na in ledger.note_applications if na.note_invoice_id == nid) + 1}"
    return ledger.with_note_application(NoteApplication(
        application_id=app_id, note_invoice_id=nid, target_invoice_id=tid,
        applied_amount=value, currency=note.currency, application_date=application_date,
    ))
