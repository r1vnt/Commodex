"""Decide how a payment is spread across open invoices, then record it.

:class:`~.allocations.InvoicingLedger` records allocations and checks them,
but someone has to choose them. :func:`plan_payment_allocation` does that with
a stated :class:`AllocationStrategy`:

* ``OLDEST_DUE_FIRST``: settle invoices in due-date order (the usual
  remittance default);
* ``PRO_RATA``: split across invoices in proportion to their outstanding
  balance;
* ``SPECIFIED``: follow the order the payer's remittance advice gives.

Only invoices the payment can actually settle are eligible: the payer is the
buyer, the receiver is the seller, the currency matches, the invoice is not
superseded or a note, and something is still outstanding. A plan never
allocates more than the payment's unallocated amount or an invoice's
outstanding balance. :func:`allocate_payment` plans and records in one step.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import ROUND_DOWN, Decimal
from enum import StrEnum

from ..enums import RecordStatus
from ..identifiers import InvoiceId, PaymentId
from .allocations import InvoicingLedger, PaymentAllocation
from .enums import InvoiceType
from .models import Invoice

__all__ = [
    "AllocationStrategy",
    "allocate_payment",
    "eligible_invoices",
    "plan_payment_allocation",
]

_ZERO = Decimal("0")
_NOTES = {InvoiceType.CREDIT_NOTE, InvoiceType.DEBIT_NOTE}


class AllocationStrategy(StrEnum):
    OLDEST_DUE_FIRST = "oldest_due_first"
    PRO_RATA = "pro_rata"
    SPECIFIED = "specified"


def _due_key(inv: Invoice) -> tuple:
    return (inv.due_date or inv.invoice_date, inv.invoice_date, str(inv.invoice_id))


def eligible_invoices(ledger: InvoicingLedger, payment_id: PaymentId | str) -> tuple[tuple[Invoice, Decimal], ...]:
    """``(invoice, outstanding)`` pairs the payment can settle, oldest due first."""
    pid = PaymentId(str(payment_id))
    payment = ledger.payments.get(pid)
    if payment is None:
        raise KeyError(f"Unknown payment {pid}")
    out = []
    for inv in ledger.invoices.values():
        if (
            inv.invoice_type in _NOTES
            or inv.record_status is RecordStatus.SUPERSEDED
            or inv.currency != payment.currency
            or inv.buyer.party_id != payment.payer.party_id
            or inv.seller.party_id != payment.receiver.party_id
        ):
            continue
        outstanding = ledger.invoice_balance(inv.invoice_id).outstanding_amount
        if outstanding > _ZERO:
            out.append((inv, outstanding))
    out.sort(key=lambda pair: _due_key(pair[0]))
    return tuple(out)


def plan_payment_allocation(
    ledger: InvoicingLedger,
    payment_id: PaymentId | str,
    *,
    allocation_date: date,
    strategy: AllocationStrategy | str = AllocationStrategy.OLDEST_DUE_FIRST,
    invoice_ids: Sequence[InvoiceId | str] | None = None,
    decimal_places: int = 2,
    id_prefix: str | None = None,
) -> tuple[PaymentAllocation, ...]:
    """Allocations for the payment's unallocated amount, without recording them.

    ``invoice_ids`` restricts the candidates (and gives the order for
    ``SPECIFIED``, where it is required). Naming an invoice the payment cannot
    settle raises, so a remittance error is not silently skipped. Pro-rata
    shares are rounded down to ``decimal_places`` and the remainder goes to the
    oldest invoices with room left.
    """
    strat = AllocationStrategy(strategy)
    pid = PaymentId(str(payment_id))
    candidates = eligible_invoices(ledger, pid)
    if invoice_ids is not None:
        wanted = [InvoiceId(str(i)) for i in invoice_ids]
        by_id = {inv.invoice_id: (inv, out) for inv, out in candidates}
        missing = [str(i) for i in wanted if i not in by_id]
        if missing:
            raise ValueError(f"Payment {pid} cannot settle invoice(s) {', '.join(missing)}")
        candidates = tuple(by_id[i] for i in dict.fromkeys(wanted))
        if strat is not AllocationStrategy.SPECIFIED:
            candidates = tuple(sorted(candidates, key=lambda pair: _due_key(pair[0])))
    elif strat is AllocationStrategy.SPECIFIED:
        raise ValueError("SPECIFIED allocation needs invoice_ids")

    available = ledger.payment_summary(pid).unallocated_amount
    amounts: list[Decimal] = []
    total_out = sum((out for _, out in candidates), _ZERO)
    if strat is AllocationStrategy.PRO_RATA and available < total_out:
        step = Decimal(1).scaleb(-decimal_places)
        amounts = [(available * out / total_out).quantize(step, rounding=ROUND_DOWN) for _, out in candidates]
        remainder = available - sum(amounts, _ZERO)
        for i, (_, out) in enumerate(candidates):
            if remainder <= _ZERO:
                break
            extra = min(remainder, out - amounts[i])
            amounts[i] += extra
            remainder -= extra
    else:
        left = available
        for _, out in candidates:
            take = min(left, out)
            amounts.append(take)
            left -= take

    prefix = id_prefix or f"ALLOC-{pid}"
    start = sum(1 for a in ledger.allocations if a.payment_id == pid)
    plan = []
    for (inv, _), amount in zip(candidates, amounts):
        if amount <= _ZERO:
            continue
        obligations = inv.referenced_obligation_ids
        plan.append(PaymentAllocation(
            allocation_id=f"{prefix}-{start + len(plan) + 1}",
            payment_id=pid,
            invoice_id=inv.invoice_id,
            allocated_amount=amount,
            currency=inv.currency,
            allocation_date=allocation_date,
            obligation_id=obligations[0] if len(obligations) == 1 else None,
            notes=f"{strat.value} allocation",
        ))
    return tuple(plan)


def allocate_payment(
    ledger: InvoicingLedger,
    payment_id: PaymentId | str,
    *,
    allocation_date: date,
    strategy: AllocationStrategy | str = AllocationStrategy.OLDEST_DUE_FIRST,
    invoice_ids: Sequence[InvoiceId | str] | None = None,
    decimal_places: int = 2,
) -> tuple[InvoicingLedger, tuple[PaymentAllocation, ...]]:
    """Plan and record; returns the new ledger and the allocations added."""
    plan = plan_payment_allocation(
        ledger, payment_id, allocation_date=allocation_date, strategy=strategy,
        invoice_ids=invoice_ids, decimal_places=decimal_places,
    )
    for alloc in plan:
        ledger = ledger.with_allocation(alloc)
    return ledger, plan
