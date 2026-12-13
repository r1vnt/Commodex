"""First delivery date (FIRST_DELIVERY) scheduling and confirmation."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event, create_scheduled_event
from .base import DeliveryActionResult
from .types import DeliveryMilestoneType, DeliveryObligationState

__all__ = ("schedule_first_delivery", "confirm_first_delivery")


def schedule_first_delivery(
    state: DeliveryObligationState,
    *,
    first_delivery_date: date,
    calendar_id: str | None = None,
) -> DeliveryActionResult:
    if type(first_delivery_date) is not date:
        raise TypeError("first_delivery_date must be an exact civil date")
    updated = replace(state, first_delivery_date=first_delivery_date)
    ev = create_scheduled_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.FIRST_DELIVERY,
        scheduled_at=first_delivery_date,
        status=LifecycleEventStatus.SCHEDULED,
        calendar_id=calendar_id,
        specification_version=state.specification_version,
        payload={"obligation_id": state.obligation_id, "milestone": DeliveryMilestoneType.FIRST_DELIVERY_DATE.value},
    ).to_lifecycle_event()
    return DeliveryActionResult(state=updated, event=ev)


def confirm_first_delivery(
    state: DeliveryObligationState,
    *,
    occurred_date: date,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> DeliveryActionResult:
    if type(occurred_date) is not date:
        raise TypeError("occurred_date must be an exact civil date")
    updated = replace(state, first_delivery_date=occurred_date)
    ev = create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.FIRST_DELIVERY,
        occurred_at=occurred_date,
        source_id=source_id,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=state.specification_version,
        payload={"obligation_id": state.obligation_id, "milestone": DeliveryMilestoneType.FIRST_DELIVERY_DATE.value},
    ).to_lifecycle_event()
    return DeliveryActionResult(state=updated, event=ev)
