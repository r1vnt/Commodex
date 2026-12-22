"""Failed, rejected and (optionally) cancelled payments, and whether they were later retried.

A payment counts as failed when its record ends in the FAILED state (or
CANCELLED, if asked): no money has moved, and the last status event is a
failure, rejection or cancellation. A failure is *retried* when a different
payment between the same payer and receiver, in the same currency, for the
same target (cashflow, invoice or obligation id), executes after the
failure. Failures with no retry are what operations needs to chase.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ..identifiers import CashFlowId, CurrencyCode, InvoiceId, ObligationId, PaymentId
from ..references import PartyReference
from .enums import PaymentEventKind, PaymentLifecycleState
from .events import SettlementPaymentEvent
from .payment_records import SettlementPaymentRecord, build_payment_records

__all__ = (
    "FailedPayment",
    "failed_payments",
    "unretried_failures",
)

_STOP_KINDS = frozenset({
    PaymentEventKind.PAYMENT_FAILED, PaymentEventKind.PAYMENT_REJECTED, PaymentEventKind.PAYMENT_CANCELLED,
})


@dataclass(frozen=True, slots=True, kw_only=True)
class FailedPayment:
    """A payment that ended without moving money, and any later payments that retried it."""

    payment_id: PaymentId
    state: PaymentLifecycleState
    kind: PaymentEventKind
    failed_at: datetime
    reason: str | None
    attempted_amount: Decimal
    currency: CurrencyCode
    payer: PartyReference
    receiver: PartyReference
    target_cashflow_id: CashFlowId | None
    target_invoice_id: InvoiceId | None
    target_obligation_id: ObligationId | None
    retried_by: tuple[PaymentId, ...] = ()

    @property
    def is_retried(self) -> bool:
        return bool(self.retried_by)


def _target(record: SettlementPaymentRecord) -> tuple[CashFlowId | None, InvoiceId | None, ObligationId | None]:
    cf = inv = obl = None
    for ev in record.events:
        cf = ev.target_cashflow_id or cf
        inv = ev.target_invoice_id or inv
        obl = ev.target_obligation_id or obl
    return cf, inv, obl


def _same_target(a: tuple, b: tuple) -> bool:
    return any(x is not None and x == y for x, y in zip(a, b))


def failed_payments(
    events: Iterable[SettlementPaymentEvent] | Mapping[PaymentId, SettlementPaymentRecord],
    *,
    include_cancelled: bool = False,
) -> tuple[FailedPayment, ...]:
    """Failed payments in order of failure time. Accepts events or records from :func:`build_payment_records`."""
    records = events if isinstance(events, Mapping) else build_payment_records(events)
    states = {PaymentLifecycleState.FAILED}
    if include_cancelled:
        states.add(PaymentLifecycleState.CANCELLED)
    out: list[FailedPayment] = []
    for rec in records.values():
        if rec.state not in states:
            continue
        stop = next(e for e in reversed(rec.events) if e.kind in _STOP_KINDS)
        target = _target(rec)
        attempted = rec.instructed_amount if rec.instructed_amount is not None else max(e.amount for e in rec.events)
        retries = tuple(
            other.payment_id
            for other in records.values()
            if other.payment_id != rec.payment_id
            and other.currency == rec.currency
            and other.payer.party_id == rec.payer.party_id
            and other.receiver.party_id == rec.receiver.party_id
            and _same_target(_target(other), target)
            and any(e.kind.is_executed_receipt and e.event_timestamp > stop.event_timestamp for e in other.events)
        )
        out.append(FailedPayment(
            payment_id=rec.payment_id, state=rec.state, kind=stop.kind, failed_at=stop.event_timestamp,
            reason=stop.reason, attempted_amount=attempted, currency=rec.currency, payer=rec.payer,
            receiver=rec.receiver, target_cashflow_id=target[0], target_invoice_id=target[1],
            target_obligation_id=target[2], retried_by=retries,
        ))
    return tuple(sorted(out, key=lambda f: (f.failed_at, str(f.payment_id))))


def unretried_failures(
    events: Iterable[SettlementPaymentEvent] | Mapping[PaymentId, SettlementPaymentRecord],
    *,
    include_cancelled: bool = False,
) -> tuple[FailedPayment, ...]:
    """Failed payments that no later payment has replaced."""
    return tuple(f for f in failed_payments(events, include_cancelled=include_cancelled) if not f.is_retried)
