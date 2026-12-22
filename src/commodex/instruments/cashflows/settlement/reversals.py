"""Linking reversals and returns to the payments they unwind, and creating properly linked reversals.

:func:`link_reversals` pairs each reversal or return with what it unwinds:
the event named by ``prior_event_id`` if there is one, otherwise the
executed events of the same payment. :func:`reversal_issues` reports
problems: a reversal with nothing to unwind, a reversal pointing at an event
that never moved money, or reversals adding up to more than the original.

:func:`reverse_payment` builds a reversal event already linked to its
original (same payment, parties, currency and targets, with
``prior_event_id`` set), so the allocation engine unwinds exactly the
allocations the original made.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal

from .. import exceptions as errors
from ..identifiers import PaymentId
from ..money import _exact_decimal
from .enums import PaymentEventKind
from .events import SettlementPaymentEvent
from .payment_records import ordered_events

__all__ = (
    "ReversalIssue",
    "ReversalLink",
    "link_reversals",
    "reversal_issues",
    "reverse_payment",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class ReversalLink:
    """One reversal or return and the executed amount it unwinds."""

    reversal: SettlementPaymentEvent
    originals: tuple[SettlementPaymentEvent, ...]
    linked_by: Literal["prior_event_id", "payment_id", "none"]

    @property
    def payment_id(self) -> PaymentId:
        return self.reversal.payment_id

    @property
    def reversed_amount(self) -> Decimal:
        return self.reversal.amount

    @property
    def original_amount(self) -> Decimal:
        return sum((e.amount for e in self.originals if e.kind.is_executed_receipt), _ZERO)

    @property
    def is_orphan(self) -> bool:
        """True when nothing executed was found to unwind."""
        return self.original_amount == _ZERO

    @property
    def is_full(self) -> bool:
        """True when this reversal alone unwinds the whole original."""
        return not self.is_orphan and self.reversed_amount >= self.original_amount


def link_reversals(events: Iterable[SettlementPaymentEvent]) -> tuple[ReversalLink, ...]:
    """A link for every reversal or return, in event order.

    Only events earlier in time than the reversal are candidates.
    """
    evs = ordered_events(events)
    by_id = {e.event_id: e for e in evs}
    links: list[ReversalLink] = []
    for i, ev in enumerate(evs):
        if not ev.kind.is_reversal_or_return:
            continue
        earlier = evs[:i]
        if ev.prior_event_id is not None:
            prior = by_id.get(ev.prior_event_id)
            originals = (prior,) if prior is not None and prior in earlier else ()
            links.append(ReversalLink(reversal=ev, originals=originals,
                                      linked_by="prior_event_id" if originals else "none"))
            continue
        same_payment = tuple(e for e in earlier if e.payment_id == ev.payment_id and e.kind.is_executed_receipt)
        links.append(ReversalLink(reversal=ev, originals=same_payment,
                                  linked_by="payment_id" if same_payment else "none"))
    return tuple(links)


@dataclass(frozen=True, slots=True, kw_only=True)
class ReversalIssue:
    """A reversal that does not line up with what it claims to unwind."""

    event_id: str
    payment_id: PaymentId
    code: Literal["orphan", "prior_not_executed", "exceeds_original"]
    message: str


def reversal_issues(events: Iterable[SettlementPaymentEvent]) -> tuple[ReversalIssue, ...]:
    """Problems with reversals, in event order. An empty result means every reversal lines up.

    Reversals linked to the same originals are added together, so two partial
    reversals that jointly exceed the original are reported on the second one.
    """
    evs = ordered_events(events)
    by_id = {e.event_id: e for e in evs}
    issues: list[ReversalIssue] = []
    unwound: dict[tuple[str, ...], Decimal] = {}
    for link in link_reversals(evs):
        ev = link.reversal
        if ev.prior_event_id is not None and ev.prior_event_id in by_id and not by_id[ev.prior_event_id].kind.is_executed_receipt:
            issues.append(ReversalIssue(
                event_id=ev.event_id, payment_id=ev.payment_id, code="prior_not_executed",
                message=f"{ev.event_id} reverses {ev.prior_event_id}, which is a "
                        f"{by_id[ev.prior_event_id].kind.value} event and moved no money",
            ))
            continue
        if link.is_orphan:
            issues.append(ReversalIssue(
                event_id=ev.event_id, payment_id=ev.payment_id, code="orphan",
                message=f"{ev.event_id} has no earlier executed payment to unwind",
            ))
            continue
        key = tuple(o.event_id for o in link.originals)
        total = unwound.get(key, _ZERO) + ev.amount
        unwound[key] = total
        if total > link.original_amount:
            issues.append(ReversalIssue(
                event_id=ev.event_id, payment_id=ev.payment_id, code="exceeds_original",
                message=f"Reversals of {', '.join(key)} total {total}, more than the {link.original_amount} executed",
            ))
    return tuple(issues)


def reverse_payment(
    original: SettlementPaymentEvent,
    *,
    event_id: str,
    event_timestamp: datetime,
    amount: Decimal | int | str | None = None,
    kind: PaymentEventKind | str = PaymentEventKind.PAYMENT_REVERSED,
    reason: str | None = None,
    source_system: str | None = None,
    external_transaction_id: str | None = None,
) -> SettlementPaymentEvent:
    """A reversal (or return) of ``original``, linked to it. ``amount`` defaults to the whole original."""
    if not isinstance(original, SettlementPaymentEvent):
        raise TypeError(f"Expected SettlementPaymentEvent, got {type(original).__name__}")
    k = kind if isinstance(kind, PaymentEventKind) else PaymentEventKind(str(kind))
    if not k.is_reversal_or_return:
        raise ValueError(f"kind must be PAYMENT_REVERSED or PAYMENT_RETURNED, got {k.value}")
    if not original.kind.is_executed_receipt:
        raise errors.PaymentReconciliationError(
            f"Cannot reverse {original.event_id}: a {original.kind.value} event moved no money",
            payment_id=original.payment_id,
        )
    amt = original.amount if amount is None else _exact_decimal(amount, "amount")
    if amt <= _ZERO or amt > original.amount:
        raise errors.PaymentReconciliationError(
            f"Reversal amount must be > 0 and <= the original {original.amount}, got {amt}",
            payment_id=original.payment_id, field="amount",
        )
    return SettlementPaymentEvent(
        event_id=event_id,
        payment_id=original.payment_id,
        kind=k,
        event_timestamp=event_timestamp,
        amount=amt,
        currency=original.currency,
        payer=original.payer,
        receiver=original.receiver,
        source_system=source_system or original.source_system,
        external_transaction_id=external_transaction_id,
        settlement_method=original.settlement_method,
        target_cashflow_id=original.target_cashflow_id,
        target_invoice_id=original.target_invoice_id,
        target_obligation_id=original.target_obligation_id,
        prior_event_id=original.event_id,
        reason=reason,
    )
