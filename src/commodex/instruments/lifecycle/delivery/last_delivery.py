"""Last delivery date (LAST_DELIVERY) scheduling and confirmation."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event, create_scheduled_event
from .base import DeliveryActionResult
from .types import DeliveryMilestoneType, DeliveryObligationState

__all__ = ("schedule_last_delivery", "confirm_last_delivery")


def schedule_last_delivery(
    state: DeliveryObligationState,
    *,
    last_delivery_date: date,
    calendar_id: str | None = None,
) -> DeliveryActionResult:
    if type(last_delivery_date) is not date:
        raise TypeError("last_delivery_date must be an exact civil date")
    if state.first_delivery_date is not None and last_delivery_date < state.first_delivery_date:
        raise ValueError("last_delivery_date cannot precede first_delivery_date")
    updated = replace(state, last_delivery_date=last_delivery_date)
    ev = create_scheduled_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.LAST_DELIVERY,
        scheduled_at=last_delivery_date,
        status=LifecycleEventStatus.SCHEDULED,
        calendar_id=calendar_id,
        specification_version=state.specification_version,
        payload={"obligation_id": state.obligation_id, "milestone": DeliveryMilestoneType.LAST_DELIVERY_DATE.value},
    ).to_lifecycle_event()
    return DeliveryActionResult(state=updated, event=ev)


def confirm_last_delivery(
    state: DeliveryObligationState,
    *,
    occurred_date: date,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> DeliveryActionResult:
    if type(occurred_date) is not date:
        raise TypeError("occurred_date must be an exact civil date")
    updated = replace(state, last_delivery_date=occurred_date)
    ev = create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.LAST_DELIVERY,
        occurred_at=occurred_date,
        source_id=source_id,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=state.specification_version,
        payload={"obligation_id": state.obligation_id, "milestone": DeliveryMilestoneType.LAST_DELIVERY_DATE.value},
    ).to_lifecycle_event()
    return DeliveryActionResult(state=updated, event=ev)
