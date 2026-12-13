"""Full and partial physical delivery rejection."""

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

__all__ = ("reject_delivery",)


def reject_delivery(
    state: DeliveryObligationState,
    *,
    delivery_id: DeliveryId | str,
    reason: str,
    rejected_at: TemporalPoint | datetime,
    rejected_by: str,
    source_id: str,
    rejected_quantity: Decimal | int | None = None,
    quantity_unit: str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> DeliveryActionResult:
    """Reject a full or partial physical delivery record with a mandatory contractual reason."""
    did = DeliveryId(delivery_id)
    cleaned_reason = _text(reason, "reason")
    actor = _text(rejected_by, "rejected_by")
    src = _text(source_id, "source_id")

    new_records = []
    found = False
    rej_in_record_unit: Decimal = Decimal("0")
    for rec in state.records:
        if rec.delivery_id == did:
            found = True
            if rejected_quantity is None:
                rej = rec.quantity
                acc = Decimal("0")
            else:
                rej_raw = Decimal(rejected_quantity) if isinstance(rejected_quantity, int) else rejected_quantity
                rej = convert_delivery_quantity(rej_raw, quantity_unit or rec.quantity_unit, rec.quantity_unit)
                acc = rec.accepted_quantity if rec.accepted_quantity is not None else (rec.quantity - rej)
            if acc + rej > rec.quantity:
                raise ValueError("Accepted + rejected quantity cannot exceed delivered quantity")
            rej_in_record_unit = rej
            rec_status = (
                DeliveryLifecycleStatus.REJECTED
                if rej == rec.quantity
                else DeliveryLifecycleStatus.PARTIALLY_ACCEPTED
            )
            new_records.append(
                replace(
                    rec,
                    accepted_quantity=acc,
                    rejected_quantity=rej,
                    status=rec_status,
                    payload={**dict(rec.payload), "rejection_reason": cleaned_reason},
                )
            )
        else:
            new_records.append(rec)

    if not found:
        raise KeyError(f"Delivery record {did!r} not found")

    tentative = replace(state, records=tuple(new_records))
    progress = compute_delivery_progress(tentative)
    new_status = (
        DeliveryLifecycleStatus.REJECTED
        if progress.cumulative_accepted == 0 and progress.cumulative_rejected > 0
        else progress.derived_status
    )
    updated = replace(tentative, status=new_status)
    ev = create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.QUALITY_RECONCILIATION,
        occurred_at=rejected_at,
        source_id=src,
        status=LifecycleEventStatus.FAILED,
        published_at=published_at,
        recorded_at=recorded_at,
        confirmed_by=actor,
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "delivery_id": str(did),
            "milestone": DeliveryMilestoneType.DELIVERY_REJECTION.value,
            "rejected_quantity": rej_in_record_unit,
            "reason": cleaned_reason,
        },
    ).to_lifecycle_event()
    return DeliveryActionResult(state=updated, event=ev)
