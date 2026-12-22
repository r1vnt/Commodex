"""Delivery failures, disputes, cancellation and extinguishment.

These are dated changes of the shared lifecycle obligation status, kept in
order on the delivery. Financial consequences (penalties, damages,
replacement cost) are linked obligations handled by settlement.
"""

from __future__ import annotations

from datetime import datetime

from ...lifecycle.obligations.types import ObligationStatus
from .physical import ForwardDelivery
from .status import ObligationStatusChange

__all__ = ["cancel", "dispute", "extinguish", "fail", "resolve_dispute"]


def fail(delivery: ForwardDelivery, *, at: datetime, reason: str) -> ForwardDelivery:
    return delivery.with_status_change(ObligationStatusChange(ObligationStatus.FAILED, at, reason))


def dispute(delivery: ForwardDelivery, *, at: datetime, reason: str) -> ForwardDelivery:
    return delivery.with_status_change(ObligationStatusChange(ObligationStatus.DISPUTED, at, reason))


def resolve_dispute(delivery: ForwardDelivery, *, at: datetime, reason: str) -> ForwardDelivery:
    """Return a disputed obligation to its physical status."""
    if delivery.obligation_status is not ObligationStatus.DISPUTED:
        from ..exceptions import ForwardValidationError

        raise ForwardValidationError("The obligation is not disputed")
    return delivery.with_status_change(ObligationStatusChange(ObligationStatus.DUE, at, reason))


def cancel(delivery: ForwardDelivery, *, at: datetime, reason: str) -> ForwardDelivery:
    return delivery.with_status_change(ObligationStatusChange(ObligationStatus.CANCELLED, at, reason))


def extinguish(delivery: ForwardDelivery, *, at: datetime, by: str, reason: str) -> ForwardDelivery:
    """End the obligation without delivery, e.g. ``by="netting"``, ``"close_out"`` or ``"novation"``."""
    return delivery.with_status_change(ObligationStatusChange(ObligationStatus.DISCHARGED, at, reason, by))
