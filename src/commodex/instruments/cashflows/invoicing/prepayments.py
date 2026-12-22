"""Prepayments and payments on account: money received before there is an invoice to settle.

A prepayment is recorded as an ordinary :class:`~.allocations.PaymentRecord`
that stays (partly) unallocated. Keeping it that way, rather than deducting it
as a credit line on a later invoice, means it is counted once: as a payment
applied to the invoice when that invoice arrives.

* :func:`prepayment_balances` shows unapplied cash per payer, receiver and currency;
* :func:`apply_prepayments` applies a payer's unapplied payments to one
  invoice, oldest payment first, until the invoice is settled or the cash runs out.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from ..enums import RecordStatus
from ..identifiers import CurrencyCode, InvoiceId, PaymentId
from .allocations import InvoicingLedger, PaymentAllocation
from .enums import InvoiceType

__all__ = [
    "PrepaymentBalance",
    "apply_prepayments",
    "prepayment_balances",
    "unapplied_payments",
]

_ZERO = Decimal("0")


def unapplied_payments(
    ledger: InvoicingLedger,
    *,
    payer_id: str | None = None,
    receiver_id: str | None = None,
    currency: CurrencyCode | str | None = None,
) -> tuple[tuple[PaymentId, Decimal], ...]:
    """``(payment_id, unallocated)`` for payments with cash left, oldest payment date first."""
    ccy = CurrencyCode(str(currency)) if currency is not None else None
    out = []
    for pay in sorted(ledger.payments.values(), key=lambda p: (p.payment_date, str(p.payment_id))):
        if payer_id is not None and pay.payer.party_id != payer_id:
            continue
        if receiver_id is not None and pay.receiver.party_id != receiver_id:
            continue
        if ccy is not None and pay.currency != ccy:
            continue
        left = ledger.payment_summary(pay.payment_id).unallocated_amount
        if left > _ZERO:
            out.append((pay.payment_id, left))
    return tuple(out)


@dataclass(frozen=True, slots=True)
class PrepaymentBalance:
    payer_id: str
    receiver_id: str
    currency: CurrencyCode
    unapplied_amount: Decimal
    payment_ids: tuple[PaymentId, ...]


def prepayment_balances(ledger: InvoicingLedger) -> Mapping[tuple[str, str, CurrencyCode], PrepaymentBalance]:
    """Unapplied cash grouped by ``(payer, receiver, currency)``, keys sorted."""
    acc: dict[tuple[str, str, CurrencyCode], tuple[Decimal, list[PaymentId]]] = {}
    for pid, left in unapplied_payments(ledger):
        pay = ledger.payments[pid]
        key = (pay.payer.party_id, pay.receiver.party_id, pay.currency)
        total, ids = acc.get(key, (_ZERO, []))
        ids.append(pid)
        acc[key] = (total + left, ids)
    return MappingProxyType({
        key: PrepaymentBalance(key[0], key[1], key[2], total, tuple(ids))
        for key, (total, ids) in sorted(acc.items(), key=lambda kv: (kv[0][0], kv[0][1], str(kv[0][2])))
    })


def apply_prepayments(
    ledger: InvoicingLedger,
    invoice_id: InvoiceId | str,
    *,
    allocation_date: date,
) -> tuple[InvoicingLedger, tuple[PaymentAllocation, ...]]:
    """Apply the buyer's unapplied payments to ``invoice_id``, oldest first.

    Only payments from the invoice's buyer to its seller in its currency are
    used. Returns the new ledger and the allocations made; nothing is made
    when the invoice is settled, superseded, a note, or there is no cash.
    """
    iid = InvoiceId(str(invoice_id))
    inv = ledger.invoices.get(iid)
    if inv is None:
        raise KeyError(f"Unknown invoice {iid}")
    if inv.record_status is RecordStatus.SUPERSEDED or inv.invoice_type in {InvoiceType.CREDIT_NOTE, InvoiceType.DEBIT_NOTE}:
        return ledger, ()
    outstanding = ledger.invoice_balance(iid).outstanding_amount
    made: list[PaymentAllocation] = []
    for pid, left in unapplied_payments(
        ledger, payer_id=inv.buyer.party_id, receiver_id=inv.seller.party_id, currency=inv.currency,
    ):
        if outstanding <= _ZERO:
            break
        amount = min(left, outstanding)
        obligations = inv.referenced_obligation_ids
        alloc = PaymentAllocation(
            allocation_id=f"PREPAY-{pid}-{iid}-{sum(1 for a in ledger.allocations if a.payment_id == pid) + 1}",
            payment_id=pid,
            invoice_id=iid,
            allocated_amount=amount,
            currency=inv.currency,
            allocation_date=allocation_date,
            obligation_id=obligations[0] if len(obligations) == 1 else None,
            notes="prepayment applied",
        )
        ledger = ledger.with_allocation(alloc)
        made.append(alloc)
        outstanding -= amount
    return ledger, tuple(made)
