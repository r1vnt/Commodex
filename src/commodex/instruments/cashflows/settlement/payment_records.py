"""Payment lifecycle records: every event sharing a payment id, replayed into one record.

External systems report a payment as a stream of events (instructed,
initiated, confirmed, failed, reversed...). :func:`build_payment_records`
groups them by ``payment_id``, orders them by timestamp (then event id), and
derives where each payment stands.

Amounts follow the same rules as :func:`~.allocation.allocate_settlement_payments`,
so a record and an allocation never disagree about how much money moved:

* executed: confirmed, partial and corrected events;
* reversed: reversed and returned events;
* net: executed minus reversed;
* instructed: the amount of the latest instruction, if any.

Every event of one payment must have the same currency, payer and receiver.
A mismatch raises :class:`~..exceptions.PaymentReconciliationError` rather
than being silently merged.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType

from .. import exceptions as errors
from ..identifiers import CurrencyCode, PaymentId
from ..references import PartyReference
from .enums import PaymentEventKind, PaymentLifecycleState
from .events import SettlementPaymentEvent

__all__ = (
    "SettlementPaymentRecord",
    "build_payment_records",
    "ordered_events",
    "records_in_state",
)

_ZERO = Decimal("0")
_FAILURE_KINDS = frozenset({PaymentEventKind.PAYMENT_FAILED, PaymentEventKind.PAYMENT_REJECTED})
_STATE_KINDS = _FAILURE_KINDS | {
    PaymentEventKind.PAYMENT_INSTRUCTED,
    PaymentEventKind.PAYMENT_INITIATED,
    PaymentEventKind.PAYMENT_CANCELLED,
}


def ordered_events(events: Iterable[SettlementPaymentEvent]) -> tuple[SettlementPaymentEvent, ...]:
    """Events by timestamp, then event id. Duplicate event ids raise."""
    evs = tuple(events)
    seen: set[str] = set()
    for ev in evs:
        if not isinstance(ev, SettlementPaymentEvent):
            raise TypeError(f"Expected SettlementPaymentEvent, got {type(ev).__name__}")
        if ev.event_id in seen:
            raise errors.PaymentReconciliationError(f"Duplicate event_id {ev.event_id!r}", payment_id=ev.payment_id)
        seen.add(ev.event_id)
    return tuple(sorted(evs, key=lambda e: (e.event_timestamp, e.event_id)))


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementPaymentRecord:
    """One payment's events in order, with its derived amounts and state."""

    payment_id: PaymentId
    currency: CurrencyCode
    payer: PartyReference
    receiver: PartyReference
    events: tuple[SettlementPaymentEvent, ...]
    state: PaymentLifecycleState
    instructed_amount: Decimal | None
    executed_amount: Decimal
    reversed_amount: Decimal

    @property
    def net_amount(self) -> Decimal:
        return self.executed_amount - self.reversed_amount

    @property
    def remaining_to_settle(self) -> Decimal | None:
        """Instructed amount not yet settled (never negative), or None when nothing was instructed."""
        if self.instructed_amount is None:
            return None
        return max(self.instructed_amount - self.net_amount, _ZERO)

    @property
    def is_disputed(self) -> bool:
        return any(e.kind is PaymentEventKind.PAYMENT_DISPUTED for e in self.events)

    @property
    def first_event_at(self) -> datetime:
        return self.events[0].event_timestamp

    @property
    def last_event_at(self) -> datetime:
        return self.events[-1].event_timestamp

    @property
    def value_date(self) -> date | None:
        """Value date of the latest executed event that has one."""
        for ev in reversed(self.events):
            if ev.kind.is_executed_receipt and ev.value_date is not None:
                return ev.value_date
        return None

    @property
    def failure_reason(self) -> str | None:
        """Reason on the latest failure or rejection, when the payment is in the FAILED state."""
        if self.state is not PaymentLifecycleState.FAILED:
            return None
        for ev in reversed(self.events):
            if ev.kind in _FAILURE_KINDS:
                return ev.reason
        return None


def _derive_state(
    events: tuple[SettlementPaymentEvent, ...],
    instructed: Decimal | None,
    net: Decimal,
    reversed_amount: Decimal,
) -> PaymentLifecycleState:
    if reversed_amount > _ZERO and net <= _ZERO:
        return PaymentLifecycleState.REVERSED
    if net > _ZERO:
        if instructed is not None and net < instructed:
            return PaymentLifecycleState.PARTIALLY_SETTLED
        return PaymentLifecycleState.SETTLED
    last = next((e.kind for e in reversed(events) if e.kind in _STATE_KINDS), None)
    if last in _FAILURE_KINDS:
        return PaymentLifecycleState.FAILED
    if last is PaymentEventKind.PAYMENT_CANCELLED:
        return PaymentLifecycleState.CANCELLED
    return PaymentLifecycleState.PENDING


def _record(pid: PaymentId, events: tuple[SettlementPaymentEvent, ...]) -> SettlementPaymentRecord:
    first = events[0]
    for ev in events[1:]:
        for name in ("currency", "payer", "receiver"):
            mine, theirs = getattr(ev, name), getattr(first, name)
            same = mine.party_id == theirs.party_id if name != "currency" else mine == theirs
            if not same:
                raise errors.PaymentReconciliationError(
                    f"Payment {pid}: event {ev.event_id!r} has {name} {mine!r}, expected {theirs!r}",
                    payment_id=pid, field=name,
                )
    instructed: Decimal | None = None
    executed = reversed_amount = _ZERO
    for ev in events:
        if ev.kind is PaymentEventKind.PAYMENT_INSTRUCTED:
            instructed = ev.amount
        elif ev.kind.is_executed_receipt:
            executed += ev.amount
        elif ev.kind.is_reversal_or_return:
            reversed_amount += ev.amount
    net = executed - reversed_amount
    return SettlementPaymentRecord(
        payment_id=pid, currency=first.currency, payer=first.payer, receiver=first.receiver, events=events,
        state=_derive_state(events, instructed, net, reversed_amount),
        instructed_amount=instructed, executed_amount=executed, reversed_amount=reversed_amount,
    )


def build_payment_records(events: Iterable[SettlementPaymentEvent]) -> Mapping[PaymentId, SettlementPaymentRecord]:
    """One record per payment id, in order of each payment's first event."""
    grouped: dict[PaymentId, list[SettlementPaymentEvent]] = {}
    for ev in ordered_events(events):
        grouped.setdefault(ev.payment_id, []).append(ev)
    return MappingProxyType({pid: _record(pid, tuple(evs)) for pid, evs in grouped.items()})


def records_in_state(
    records: Mapping[PaymentId, SettlementPaymentRecord] | Iterable[SettlementPaymentRecord],
    *states: PaymentLifecycleState | str,
) -> tuple[SettlementPaymentRecord, ...]:
    """The records in any of ``states``, in their original order."""
    wanted = {s if isinstance(s, PaymentLifecycleState) else PaymentLifecycleState(str(s)) for s in states}
    recs = records.values() if isinstance(records, Mapping) else records
    return tuple(r for r in recs if r.state in wanted)
