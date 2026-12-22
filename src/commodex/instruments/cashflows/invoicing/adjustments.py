"""Commercial adjustments to issued invoices, settled through credit or debit notes.

Once issued, an invoice is not edited. Post-delivery changes (an assay
penalty, a quantity correction, a price revision, demurrage) are recorded as
:class:`InvoiceAdjustment` values. :func:`settle_adjustments` nets them and
issues the matching note: a credit note when the net reduces what the buyer
owes, a debit note when it increases it, nothing when it is zero. Each
adjustment becomes its own line, so the note shows how the net was reached.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..identifiers import CurrencyCode, InvoiceId
from ..money import _exact_decimal
from .credit_notes import credit_note_for_invoice
from .debit_notes import debit_note_for_invoice
from .enums import InvoiceLineKind
from .models import Invoice, InvoiceLineItem

__all__ = [
    "AdjustmentKind",
    "InvoiceAdjustment",
    "adjustment_lines",
    "adjustments_total",
    "settle_adjustments",
]

_ZERO = Decimal("0")


class AdjustmentKind(StrEnum):
    QUALITY = "quality"
    QUANTITY = "quantity"
    PRICE = "price"
    DEMURRAGE = "demurrage"
    LOSS = "loss"
    OTHER = "other"


_LINE_KIND = {
    AdjustmentKind.DEMURRAGE: InvoiceLineKind.PENALTY,
    AdjustmentKind.QUANTITY: InvoiceLineKind.TRUE_UP,
    AdjustmentKind.PRICE: InvoiceLineKind.TRUE_UP,
}


@dataclass(frozen=True, slots=True)
class InvoiceAdjustment:
    """A signed change to what the buyer owes: positive increases it, negative reduces it."""

    adjustment_id: str
    kind: AdjustmentKind
    amount: Decimal
    currency: CurrencyCode
    description: str
    target_line_item_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "adjustment_id", _text(self.adjustment_id, "adjustment_id"))
        object.__setattr__(self, "kind", AdjustmentKind(self.kind))
        object.__setattr__(self, "amount", _exact_decimal(self.amount, "amount"))
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        object.__setattr__(self, "description", _text(self.description, "description"))
        if self.amount == _ZERO:
            raise ValueError(f"Adjustment {self.adjustment_id} has zero amount")


def adjustments_total(adjustments: Iterable[InvoiceAdjustment], currency: CurrencyCode | str) -> Decimal:
    """Signed sum. Every adjustment must be in ``currency``."""
    ccy = CurrencyCode(str(currency))
    total = _ZERO
    for adj in adjustments:
        if adj.currency != ccy:
            raise ValueError(f"Adjustment {adj.adjustment_id} is in {adj.currency}, not {ccy}")
        total += adj.amount
    return total


def adjustment_lines(
    adjustments: Sequence[InvoiceAdjustment],
    *,
    credit: bool,
    prefix: str,
) -> tuple[InvoiceLineItem, ...]:
    """Lines for a note whose direction is fixed by ``credit``.

    Note lines carry positive totals in the note's direction, so an
    adjustment running the other way (e.g. a small premium inside a larger
    penalty credit) becomes a negative line.
    """
    sign = Decimal(-1) if credit else Decimal(1)
    lines = []
    for i, adj in enumerate(adjustments, 1):
        attrs = {"adjustment_id": adj.adjustment_id, "adjustment_kind": adj.kind.value}
        if adj.target_line_item_id is not None:
            attrs["target_line_item_id"] = adj.target_line_item_id
        lines.append(InvoiceLineItem(
            line_item_id=f"{prefix}-{i}",
            kind=_LINE_KIND.get(adj.kind, InvoiceLineKind.ADJUSTMENT),
            description=adj.description,
            currency=adj.currency,
            gross_amount=adj.amount * sign,
            attributes=attrs,
        ))
    return tuple(lines)


def settle_adjustments(
    target: Invoice,
    adjustments: Sequence[InvoiceAdjustment],
    *,
    note_id: InvoiceId | str,
    note_date: date,
    reason: str | None = None,
    **kwargs: Any,
) -> Invoice | None:
    """The credit or debit note settling the net of ``adjustments`` against ``target``, or None if they net to zero."""
    adjs = tuple(adjustments)
    if not adjs:
        raise ValueError("No adjustments to settle")
    net = adjustments_total(adjs, target.currency)
    if net == _ZERO:
        return None
    text = reason or "; ".join(a.description for a in adjs)
    if net < _ZERO:
        return credit_note_for_invoice(
            target, invoice_id=note_id, invoice_date=note_date, reason=text,
            line_items=adjustment_lines(adjs, credit=True, prefix="CN"), **kwargs,
        )
    return debit_note_for_invoice(
        target, invoice_id=note_id, invoice_date=note_date, reason=text,
        line_items=adjustment_lines(adjs, credit=False, prefix="DN"), **kwargs,
    )
