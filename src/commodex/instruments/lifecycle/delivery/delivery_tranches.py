"""Delivery tranche event creation and tranche execution recording."""

from __future__ import annotations

from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_scheduled_event
from ..types import LifecycleEvent
from .base import DeliveryActionResult
from .delivery_schedule import ScheduledTranche
from .partial_delivery import record_partial_delivery
from .types import DeliveryMilestoneType, DeliveryObligationState, DeliveryRecord

__all__ = (
    "create_tranche_event",
    "record_tranche_delivery",
)


def create_tranche_event(
    state: DeliveryObligationState,
    tranche: ScheduledTranche,
) -> LifecycleEvent:
    """Create a scheduled DELIVERY_TRANCHE lifecycle event for ``tranche``."""
    return create_scheduled_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PARTIAL_DELIVERY,
        scheduled_at=tranche.scheduled_at,
        status=LifecycleEventStatus.SCHEDULED,
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "milestone": DeliveryMilestoneType.DELIVERY_TRANCHE.value,
            "tranche_id": str(tranche.tranche_id),
            "quantity": tranche.quantity,
            "quantity_unit": tranche.quantity_unit,
            "delivery_location": tranche.delivery_location,
        },
    ).to_lifecycle_event()


def record_tranche_delivery(
    state: DeliveryObligationState,
    record: DeliveryRecord,
) -> DeliveryActionResult:
    """Record execution of one scheduled tranche onto ``state``."""
    if record.tranche_id is None:
        raise ValueError("record_tranche_delivery requires DeliveryRecord.tranche_id")
    return record_partial_delivery(state, record, allow_partial=True)
