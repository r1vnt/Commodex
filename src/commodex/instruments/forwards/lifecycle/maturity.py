"""Contractual maturity, settlement events, and the obligations still to be fulfilled after it.

Maturity is a date in the contract; the contract is fulfilled only when every
delivery is finished (accepted, delivered, cancelled or extinguished) and
every settlement is resolved and final. Until then the outstanding items are
listed, never assumed done.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from ...lifecycle.enums import LifecycleEventStatus
from ..delivery.status import ForwardDeliveryStatus
from ..exceptions import ForwardValidationError
from ..settlement.reconciliation import SettlementHistory
from ..settlement.records import SettlementKind, SettlementStatus
from .definitions import ForwardEventType, forward_event

__all__ = ["MaturityState", "maturity_state", "settlement_events"]

_FINISHED = {ForwardDeliveryStatus.ACCEPTED, ForwardDeliveryStatus.DELIVERED, ForwardDeliveryStatus.CANCELLED,
             ForwardDeliveryStatus.EXTINGUISHED}


@dataclass(frozen=True, slots=True)
class MaturityState:
    instrument_id: str
    maturity_date: date | None
    matured: bool
    outstanding_deliveries: tuple[str, ...]
    outstanding_settlements: tuple[str, ...]

    @property
    def fulfilled(self) -> bool:
        return self.matured and not self.outstanding_deliveries and not self.outstanding_settlements

    def events(self, *, at: datetime):
        """Maturity (scheduled or occurred) and, once everything is done, obligation fulfilment."""
        key = self.instrument_id
        events = []
        if self.maturity_date is not None:
            events.append(forward_event(
                ForwardEventType.MATURITY, event_id=f"{key}:maturity", instrument_id=key,
                status=LifecycleEventStatus.OCCURRED if self.matured else LifecycleEventStatus.SCHEDULED,
                scheduled_at=self.maturity_date))
        if self.fulfilled:
            events.append(forward_event(ForwardEventType.OBLIGATION_FULFILMENT, event_id=f"{key}:fulfilment",
                                        instrument_id=key, status=LifecycleEventStatus.COMPLETED, occurred_at=at,
                                        dependencies=(f"{key}:maturity",) if self.maturity_date else ()))
        return tuple(events)


def maturity_state(instrument, *, as_of: datetime, deliveries=(), history: SettlementHistory | None = None):
    if not isinstance(as_of, datetime) or as_of.tzinfo is None:
        raise ForwardValidationError("as_of must be a timezone-aware datetime")
    maturity = instrument.maturity_date
    matured = maturity is not None and as_of.date() >= maturity
    open_deliveries = tuple(d.obligation.obligation_id for d in deliveries if d.status(as_of=as_of) not in _FINISHED)
    open_settlements = ()
    if history is not None:
        roots = dict.fromkeys(history.root(r.settlement_id) for r in history.records)
        open_settlements = tuple(root for root in roots if not history.is_final(root))
    return MaturityState(str(instrument.instrument_id), maturity, matured, open_deliveries, open_settlements)


_SETTLEMENT_EVENT = {
    SettlementKind.PROVISIONAL: ForwardEventType.PROVISIONAL_PAYMENT,
    SettlementKind.FINAL: ForwardEventType.FINAL_PAYMENT,
    SettlementKind.PERIODIC: ForwardEventType.FINAL_PAYMENT,
    SettlementKind.DELIVERY_PAYMENT: ForwardEventType.FINAL_PAYMENT,
    SettlementKind.FINAL_ADJUSTMENT: ForwardEventType.SETTLEMENT_RECONCILIATION,
    SettlementKind.CORRECTION: ForwardEventType.SETTLEMENT_RECONCILIATION,
}


def settlement_events(history: SettlementHistory, *, recorded_at: datetime | None = None):
    """Provisional payment, final payment and reconciliation events for the settlement records.

    Unresolved settlements are pending; other kinds (advance, interim, early
    termination) have their own lifecycle events and are skipped here.
    """
    events = []
    for record in history.records:
        kind = _SETTLEMENT_EVENT.get(record.kind)
        if kind is None:
            continue
        status = (LifecycleEventStatus.PENDING if record.status is SettlementStatus.UNRESOLVED
                  else LifecycleEventStatus.DUE)
        payload = {"settlement_id": record.settlement_id, "settlement_kind": record.kind.value,
                   "settlement_status": record.status.value}
        if record.amount is not None:
            payload |= {"amount": str(record.amount.amount), "currency": record.amount.currency}
        if record.supersedes:
            payload["supersedes"] = record.supersedes
        events.append(forward_event(kind, event_id=f"{record.instrument_id}:settlement:{record.settlement_id}",
                                    instrument_id=record.instrument_id, status=status,
                                    scheduled_at=record.payment_date, recorded_at=recorded_at, payload=payload))
    return tuple(events)
