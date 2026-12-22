"""Partial fulfilment and outstanding commitments.

The outstanding commitment compares what has been delivered (and accepted
or rejected) with the original contracted quantity and its tolerance band.
It never lowers the contracted quantity to match what was delivered;
quantity amendments belong in the quantities ledger.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from ..quantities.fixed import QuantityAmount
from .physical import ForwardDelivery

__all__ = ["OutstandingCommitment", "outstanding", "outstanding_total"]


@dataclass(frozen=True, slots=True)
class OutstandingCommitment:
    obligation_id: str
    contracted: QuantityAmount
    minimum: QuantityAmount
    maximum: QuantityAmount
    delivered: QuantityAmount
    accepted: QuantityAmount
    rejected: QuantityAmount
    deadline: datetime
    as_of: datetime

    @property
    def outstanding(self) -> QuantityAmount:
        """Contracted quantity not yet delivered net of rejections (never negative)."""
        gap = self.contracted - (self.delivered - self.rejected)
        return gap if gap.magnitude > 0 else QuantityAmount.zero(gap.unit)

    @property
    def outstanding_to_minimum(self) -> QuantityAmount:
        """What must still be delivered to reach the bottom of the tolerance band."""
        gap = self.minimum - (self.delivered - self.rejected)
        return gap if gap.magnitude > 0 else QuantityAmount.zero(gap.unit)

    @property
    def excess(self) -> QuantityAmount:
        over = (self.delivered - self.rejected) - self.maximum
        return over if over.magnitude > 0 else QuantityAmount.zero(over.unit)

    @property
    def fulfilled(self) -> bool:
        return self.outstanding_to_minimum.is_zero()

    @property
    def overdue(self) -> bool:
        """The window has closed with less than the minimum delivered."""
        return not self.fulfilled and self.as_of >= self.deadline


def outstanding(delivery: ForwardDelivery, *, as_of: datetime) -> OutstandingCommitment:
    band = delivery.obligation.band
    return OutstandingCommitment(delivery.obligation.obligation_id, delivery.obligation.quantity, band.minimum,
                                 band.maximum, delivery.delivered, delivery.accepted, delivery.rejected,
                                 delivery.obligation.window.end, as_of)


def outstanding_total(deliveries: Iterable[ForwardDelivery], *, as_of: datetime) -> QuantityAmount:
    """Total outstanding across several deliveries in one unit."""
    total = None
    for delivery in deliveries:
        amount = outstanding(delivery, as_of=as_of).outstanding
        total = amount if total is None else total + amount
    if total is None:
        raise ValueError("No deliveries given")
    return total
