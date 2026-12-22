"""Queries, checks and ageing over collections of invoices.

* :func:`active_invoices`, :func:`invoices_for_obligation` and
  :func:`invoice_lineage` navigate a set of invoices without a ledger.
* :func:`validate_invoice` reports commercial inconsistencies that the
  :class:`~.models.Invoice` constructor does not reject, such as a due date
  before the invoice date or obligation links that don't add up to the lines.
* :func:`age_invoices` buckets outstanding receivables by days past due.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ..enums import RecordStatus
from ..identifiers import CurrencyCode, InvoiceId, ObligationId
from .enums import InvoiceFinality, InvoiceType
from .models import Invoice

__all__ = [
    "AgingBucket",
    "InvoiceAging",
    "InvoiceIssue",
    "IssueLevel",
    "NOTE_TYPES",
    "active_invoices",
    "age_invoices",
    "days_past_due",
    "invoice_lineage",
    "invoices_for_obligation",
    "validate_invoice",
]

_ZERO = Decimal("0")
NOTE_TYPES = frozenset({InvoiceType.CREDIT_NOTE, InvoiceType.DEBIT_NOTE})


def _check(invoices: Iterable[Invoice]) -> list[Invoice]:
    out = list(invoices)
    for inv in out:
        if not isinstance(inv, Invoice):
            raise TypeError(f"Expected Invoice, got {type(inv).__name__}")
    return out


def active_invoices(invoices: Iterable[Invoice], *, include_notes: bool = True) -> tuple[Invoice, ...]:
    """Invoices not superseded, optionally without credit and debit notes."""
    return tuple(
        inv for inv in _check(invoices)
        if inv.record_status is not RecordStatus.SUPERSEDED and (include_notes or inv.invoice_type not in NOTE_TYPES)
    )


def invoices_for_obligation(invoices: Iterable[Invoice], obligation_id: ObligationId | str) -> tuple[Invoice, ...]:
    """Invoices referencing the obligation through a link or a line item."""
    oid = ObligationId(str(obligation_id))
    return tuple(inv for inv in _check(invoices) if oid in inv.referenced_obligation_ids)


def invoice_lineage(invoices: Iterable[Invoice], invoice_id: InvoiceId | str) -> tuple[Invoice, ...]:
    """The invoice and every invoice it revises, transitively, oldest first.

    Follows ``revision.prior_invoice_ids`` (provisional to final, original to
    corrected, invoice to note). Priors missing from ``invoices`` are skipped.
    """
    by_id = {inv.invoice_id: inv for inv in _check(invoices)}
    start = InvoiceId(str(invoice_id))
    if start not in by_id:
        raise KeyError(f"Unknown invoice {start}")
    seen: dict[InvoiceId, None] = {}

    def walk(iid: InvoiceId) -> None:
        if iid in seen or iid not in by_id:
            return
        inv = by_id[iid]
        for prior in (inv.revision.prior_invoice_ids if inv.revision else ()):
            walk(prior)
        seen[iid] = None

    walk(start)
    return tuple(by_id[i] for i in seen)


class IssueLevel(StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class InvoiceIssue:
    invoice_id: InvoiceId
    code: str
    level: IssueLevel
    message: str


def validate_invoice(invoice: Invoice) -> tuple[InvoiceIssue, ...]:
    """Commercial consistency checks. Errors make the invoice unfit to issue; warnings need review."""
    if not isinstance(invoice, Invoice):
        raise TypeError(f"Expected Invoice, got {type(invoice).__name__}")
    issues: list[InvoiceIssue] = []

    def add(code: str, level: IssueLevel, message: str) -> None:
        issues.append(InvoiceIssue(invoice.invoice_id, code, level, message))

    if invoice.due_date is not None and invoice.due_date < invoice.invoice_date:
        add("DUE_BEFORE_INVOICE_DATE", IssueLevel.ERROR, "Due date precedes invoice date")
    if invoice.seller.party_id == invoice.buyer.party_id:
        add("SAME_PARTY", IssueLevel.ERROR, "Seller and buyer are the same party")
    if invoice.invoice_type in NOTE_TYPES and not (invoice.revision and invoice.revision.prior_invoice_ids):
        add("NOTE_WITHOUT_TARGET", IssueLevel.ERROR, f"{invoice.invoice_type.value} references no invoice")
    expected_finality = {
        InvoiceType.PROVISIONAL: InvoiceFinality.PROVISIONAL,
        InvoiceType.FINAL: InvoiceFinality.FINAL,
    }.get(invoice.invoice_type)
    if expected_finality is not None and invoice.finality is not expected_finality:
        add("FINALITY_MISMATCH", IssueLevel.ERROR,
            f"{invoice.invoice_type.value} invoice has {invoice.finality.value} finality")
    if invoice.prior_provisional_invoiced_amount and invoice.invoice_type is not InvoiceType.FINAL:
        add("PROVISIONAL_DEDUCTION_ON_NON_FINAL", IssueLevel.WARNING,
            "Prior provisional amount deducted on an invoice that is not a final invoice")
    if invoice.total_invoice_amount == _ZERO:
        add("ZERO_TOTAL", IssueLevel.WARNING, "Invoice total is zero")
    billed = [lk.billed_amount for lk in invoice.linked_obligations if lk.billed_amount is not None]
    if billed and len(billed) == len(invoice.linked_obligations):
        line_total = sum((i.total_amount for i in invoice.line_items), _ZERO)
        if sum(billed, _ZERO) != line_total:
            add("LINKS_DO_NOT_MATCH_LINES", IssueLevel.WARNING,
                f"Obligation links bill {sum(billed, _ZERO)} but line items total {line_total}")
    if not invoice.referenced_obligation_ids and invoice.invoice_type not in NOTE_TYPES:
        add("NO_OBLIGATION", IssueLevel.WARNING, "Invoice references no contractual obligation")
    return tuple(issues)


def days_past_due(invoice: Invoice, as_of: date) -> int | None:
    """Days since the due date (negative if not yet due), None without a due date."""
    if type(as_of) is not date:
        raise TypeError("as_of must be a datetime.date")
    return (as_of - invoice.due_date).days if invoice.due_date is not None else None


@dataclass(frozen=True, slots=True)
class AgingBucket:
    """Outstanding receivables in one ageing band of one currency."""

    label: str
    currency: CurrencyCode
    outstanding: Decimal
    invoice_ids: tuple[InvoiceId, ...]


@dataclass(frozen=True, slots=True)
class InvoiceAging:
    as_of: date
    buckets: Mapping[CurrencyCode, tuple[AgingBucket, ...]]

    def total(self, currency: CurrencyCode | str) -> Decimal:
        return sum((b.outstanding for b in self.buckets.get(CurrencyCode(str(currency)), ())), _ZERO)


def age_invoices(
    invoices: Iterable[Invoice],
    as_of: date,
    *,
    bands: Sequence[int] = (30, 60, 90),
) -> InvoiceAging:
    """Bucket active invoices with a non-zero outstanding balance by days past due.

    Bands are upper bounds in days: ``(30, 60, 90)`` gives "current",
    "1-30", "31-60", "61-90", "90+", plus "no_due_date". Every band appears for
    every currency so reports line up. Credit balances (negative outstanding)
    are included with their sign.
    """
    limits = tuple(bands)
    if any(b <= 0 for b in limits) or list(limits) != sorted(set(limits)):
        raise ValueError("bands must be strictly increasing positive day counts")
    labels = ["current"]
    lower = 1
    for upper in limits:
        labels.append(f"{lower}-{upper}")
        lower = upper + 1
    labels += [f"{limits[-1]}+" if limits else "past_due", "no_due_date"]

    acc: dict[CurrencyCode, dict[str, tuple[Decimal, list[InvoiceId]]]] = {}
    for inv in active_invoices(invoices):
        outstanding = inv.outstanding_amount
        if outstanding == _ZERO:
            continue
        dpd = days_past_due(inv, as_of)
        if dpd is None:
            label = "no_due_date"
        elif dpd <= 0:
            label = "current"
        else:
            label = next((labels[i + 1] for i, upper in enumerate(limits) if dpd <= upper), labels[-2])
        bucket = acc.setdefault(inv.currency, {lab: (_ZERO, []) for lab in labels})
        amount, ids = bucket[label]
        ids.append(inv.invoice_id)
        bucket[label] = (amount + outstanding, ids)
    return InvoiceAging(as_of, MappingProxyType({
        ccy: tuple(AgingBucket(lab, ccy, amt, tuple(ids)) for lab, (amt, ids) in rows.items())
        for ccy, rows in sorted(acc.items(), key=lambda kv: str(kv[0]))
    }))
