"""Acceptance and rejection of forward deliveries.

When the obligation requires inspection, acceptance needs a passed
inspection first. Rejection always needs a contractual reason. Both go
through the shared lifecycle acceptance and rejection functions.
"""

from __future__ import annotations

from datetime import datetime

from ...lifecycle.delivery import accept_delivery, reject_delivery
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .physical import ForwardDelivery

__all__ = ["accept", "reject"]


def _quantity(delivery: ForwardDelivery, quantity: QuantityAmount | None):
    if quantity is None:
        return None, None
    quantity = quantity.to(delivery.obligation.quantity.unit)
    return quantity.magnitude, quantity.unit


def accept(delivery: ForwardDelivery, *, delivery_id: str, accepted_at: datetime, accepted_by: str, source_id: str,
           quantity: QuantityAmount | None = None) -> ForwardDelivery:
    if delivery.obligation.inspection_required and not delivery.inspection_passed:
        raise ForwardValidationError("Acceptance requires a passed inspection")
    amount, unit = _quantity(delivery, quantity)
    return delivery.applied(accept_delivery(delivery.state, delivery_id=delivery_id, accepted_at=accepted_at,
                                            accepted_by=accepted_by, source_id=source_id, accepted_quantity=amount,
                                            quantity_unit=unit))


def reject(delivery: ForwardDelivery, *, delivery_id: str, reason: str, rejected_at: datetime, rejected_by: str,
           source_id: str, quantity: QuantityAmount | None = None) -> ForwardDelivery:
    amount, unit = _quantity(delivery, quantity)
    return delivery.applied(reject_delivery(delivery.state, delivery_id=delivery_id, reason=reason,
                                            rejected_at=rejected_at, rejected_by=rejected_by, source_id=source_id,
                                            rejected_quantity=amount, quantity_unit=unit))
