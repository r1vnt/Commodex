"""Delivery status of each forward delivery obligation, derived from lifecycle records.

There is deliberately no second state machine here. A forward delivery's
status is *derived* from facts kept in the shared lifecycle structures:

* delivered, accepted and rejected quantities from the lifecycle
  :class:`DeliveryObligationState` (and ``started_at`` for in-progress),
* the effective nomination's lifecycle :class:`NominationStatus`,
* lifecycle inspection records,
* dated changes of the lifecycle :class:`ObligationStatus` (failed, disputed,
  cancelled, discharged); "extinguished" is a discharge by something other
  than delivery, such as netting, close-out or novation.

The mapping back to the instrument-level lifecycle :class:`DeliveryState` is
given by :func:`instrument_delivery_state`, so the instrument state machine
is fed from the same facts.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ...lifecycle.nominations import NominationStatus
from ...lifecycle.obligations.types import ObligationStatus
from ...lifecycle.state.enums import DeliveryState
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError

__all__ = [
    "ForwardDeliveryStatus",
    "ObligationStatusChange",
    "derive_status",
    "instrument_delivery_state",
]


class ForwardDeliveryStatus(StrEnum):
    SCHEDULED = "scheduled"
    AWAITING_NOMINATION = "awaiting_nomination"
    NOMINATED = "nominated"
    CONFIRMED = "confirmed"
    IN_PROGRESS = "in_progress"
    PARTIALLY_DELIVERED = "partially_delivered"
    DELIVERED = "delivered"
    AWAITING_INSPECTION = "awaiting_inspection"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    DISPUTED = "disputed"
    CANCELLED = "cancelled"
    FAILED = "failed"
    EXTINGUISHED = "extinguished"

    @property
    def terminal(self) -> bool:
        return self in (self.ACCEPTED, self.CANCELLED, self.EXTINGUISHED)


_ALLOWED_CHANGES = {
    ObligationStatus.DUE, ObligationStatus.OVERDUE, ObligationStatus.DISPUTED, ObligationStatus.FAILED,
    ObligationStatus.CANCELLED, ObligationStatus.DISCHARGED, ObligationStatus.WAIVED,
}


@dataclass(frozen=True, slots=True)
class ObligationStatusChange:
    """A dated change of the lifecycle obligation status of one delivery.

    ``DUE`` after ``DISPUTED`` resolves the dispute. ``DISCHARGED`` with
    ``extinguished_by`` (``"netting"``, ``"close_out"``, ``"novation"``...)
    extinguishes the obligation without delivery.
    """

    status: ObligationStatus
    at: datetime
    reason: str
    extinguished_by: str | None = None

    def __post_init__(self):
        status = ObligationStatus(self.status)
        if status not in _ALLOWED_CHANGES:
            raise ForwardValidationError(f"{status.value} is set by delivery records, not by a status change")
        object.__setattr__(self, "status", status)
        if not isinstance(self.at, datetime) or self.at.tzinfo is None:
            raise ForwardValidationError("at must be a timezone-aware datetime")
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
        if self.extinguished_by is not None:
            if status is not ObligationStatus.DISCHARGED:
                raise ForwardValidationError("Only a discharge can extinguish an obligation")
            object.__setattr__(self, "extinguished_by", _text(self.extinguished_by, "extinguished_by"))
        elif status is ObligationStatus.DISCHARGED:
            raise ForwardValidationError("Delivery discharges itself; name what extinguished the obligation")


def _latest_change(changes: Iterable[ObligationStatusChange], as_of):
    latest = None
    for change in changes:
        if as_of is None or change.at <= as_of:
            latest = change
    return latest


def derive_status(delivery, *, as_of: datetime | None = None) -> ForwardDeliveryStatus:
    """The status of ``delivery`` (a :class:`ForwardDelivery`) at ``as_of``.

    Precedence: obligation-level outcomes (extinguished, cancelled, failed,
    disputed) first, then acceptance and rejection, then physical progress,
    then nomination.
    """
    change = _latest_change(delivery.status_changes, as_of)
    if change is not None:
        if change.status is ObligationStatus.DISCHARGED:
            return ForwardDeliveryStatus.EXTINGUISHED
        if change.status in (ObligationStatus.CANCELLED, ObligationStatus.WAIVED):
            return ForwardDeliveryStatus.CANCELLED
        if change.status is ObligationStatus.FAILED:
            return ForwardDeliveryStatus.FAILED
        if change.status is ObligationStatus.DISPUTED:
            return ForwardDeliveryStatus.DISPUTED
    obligation = delivery.obligation
    delivered, accepted, rejected = delivery.delivered, delivery.accepted, delivery.rejected
    if not delivered.is_zero():
        if rejected == delivered:
            return ForwardDeliveryStatus.REJECTED
        if obligation.band.minimum.exact <= delivered.exact:
            if not accepted.is_zero() and accepted.exact + rejected.exact >= delivered.exact:
                return ForwardDeliveryStatus.ACCEPTED
            if obligation.inspection_required and not delivery.inspection_passed:
                return ForwardDeliveryStatus.AWAITING_INSPECTION
            return ForwardDeliveryStatus.DELIVERED
        if as_of is not None and not obligation.window.has_ended(as_of):
            return ForwardDeliveryStatus.IN_PROGRESS
        return ForwardDeliveryStatus.PARTIALLY_DELIVERED
    if delivery.state.started_at is not None:
        return ForwardDeliveryStatus.IN_PROGRESS
    if obligation.nomination is None:
        return ForwardDeliveryStatus.SCHEDULED
    view = delivery.nomination_view(as_of=as_of) if as_of is not None else delivery.nomination_view()
    if view.status in (NominationStatus.CONFIRMED, NominationStatus.PARTIALLY_CONFIRMED):
        return ForwardDeliveryStatus.CONFIRMED
    if view.status is NominationStatus.SUBMITTED:
        return ForwardDeliveryStatus.NOMINATED
    return ForwardDeliveryStatus.AWAITING_NOMINATION


_DONE = {ForwardDeliveryStatus.DELIVERED, ForwardDeliveryStatus.ACCEPTED, ForwardDeliveryStatus.AWAITING_INSPECTION,
         ForwardDeliveryStatus.EXTINGUISHED, ForwardDeliveryStatus.CANCELLED}
_NOT_STARTED = {ForwardDeliveryStatus.SCHEDULED, ForwardDeliveryStatus.AWAITING_NOMINATION,
                ForwardDeliveryStatus.NOMINATED, ForwardDeliveryStatus.CONFIRMED}


def instrument_delivery_state(statuses: Iterable[ForwardDeliveryStatus]) -> DeliveryState:
    """The instrument-level lifecycle delivery state implied by its obligations' statuses.

    Rejected, disputed and failed obligations are not complete: they keep the
    instrument in ``PARTIAL`` (or ``PENDING`` if nothing else has moved).
    """
    statuses = [ForwardDeliveryStatus(s) for s in statuses]
    if not statuses:
        return DeliveryState.NOT_APPLICABLE
    if all(s in (ForwardDeliveryStatus.CANCELLED, ForwardDeliveryStatus.EXTINGUISHED) for s in statuses):
        return DeliveryState.NOT_APPLICABLE
    if all(s in _DONE for s in statuses):
        return DeliveryState.COMPLETE
    if all(s in _NOT_STARTED or s in (ForwardDeliveryStatus.CANCELLED, ForwardDeliveryStatus.EXTINGUISHED)
           for s in statuses):
        return DeliveryState.PENDING
    if any(s in _DONE or s is ForwardDeliveryStatus.PARTIALLY_DELIVERED or s is ForwardDeliveryStatus.REJECTED
           for s in statuses):
        return DeliveryState.PARTIAL
    return DeliveryState.IN_PROGRESS
