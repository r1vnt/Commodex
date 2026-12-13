"""Full and partial physical delivery acceptance."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import TemporalPoint
from .base import DeliveryActionResult, compute_delivery_progress
from .types import (
    DeliveryId,
    DeliveryLifecycleStatus,
    DeliveryMilestoneType,
    DeliveryObligationState,
    convert_delivery_quantity,
)

__all__ = ("accept_delivery",)


def accept_delivery(
    state: DeliveryObligationState,
    *,
    delivery_id: DeliveryId | str,
    accepted_at: TemporalPoint | datetime,
    accepted_by: str,
    source_id: str,
    accepted_quantity: Decimal | int | None = None,
    quantity_unit: str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> DeliveryActionResult:
    """Accept a full or partial physical delivery record and recalculate obligation progress."""
    did = DeliveryId(delivery_id)
    actor = _text(accepted_by, "accepted_by")
    src = _text(source_id, "source_id")

    new_records = []
    found = False
    accepted_in_record_unit: Decimal = Decimal("0")
    for rec in state.records:
        if rec.delivery_id == did:
            found = True
            if accepted_quantity is None:
                acc = rec.quantity - rec.rejected_quantity
            else:
                acc_raw = Decimal(accepted_quantity) if isinstance(accepted_quantity, int) else accepted_quantity
                acc = convert_delivery_quantity(acc_raw, quantity_unit or rec.quantity_unit, rec.quantity_unit)
            if acc + rec.rejected_quantity > rec.quantity:
                raise ValueError("Accepted + rejected quantity cannot exceed delivered quantity")
            accepted_in_record_unit = acc
            rec_status = (
                DeliveryLifecycleStatus.ACCEPTED
                if acc == rec.quantity
                else DeliveryLifecycleStatus.PARTIALLY_ACCEPTED
            )
            new_records.append(replace(rec, accepted_quantity=acc, status=rec_status))
        else:
            new_records.append(rec)

    if not found:
        raise KeyError(f"Delivery record {did!r} not found")

    tentative = replace(state, records=tuple(new_records))
    progress = compute_delivery_progress(tentative)
    updated = replace(tentative, status=progress.derived_status)
    ev = create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.DELIVERY_END,
        occurred_at=accepted_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        confirmed_by=actor,
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "delivery_id": str(did),
            "milestone": DeliveryMilestoneType.DELIVERY_ACCEPTANCE.value,
            "accepted_quantity": accepted_in_record_unit,
            "outstanding_quantity": progress.outstanding_quantity,
            "delivered_percent": progress.delivered_percent,
        },
    ).to_lifecycle_event()
    return DeliveryActionResult(state=updated, event=ev)
