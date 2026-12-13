"""Physical delivery commencement (DELIVERY_START) and completion of flow period (DELIVERY_END)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import TemporalPoint
from .base import DeliveryActionResult
from .types import DeliveryLifecycleStatus, DeliveryMilestoneType, DeliveryObligationState

__all__ = ("commence_delivery",)


def commence_delivery(
    state: DeliveryObligationState,
    *,
    started_at: TemporalPoint | datetime,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> DeliveryActionResult:
    """Confirm physical delivery commencement and transition obligation to IN_PROGRESS."""
    src = _text(source_id, "source_id")
    updated = replace(
        state,
        status=DeliveryLifecycleStatus.IN_PROGRESS if state.status is DeliveryLifecycleStatus.SCHEDULED else state.status,
        started_at=started_at,  # type: ignore[arg-type]
    )
    ev = create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.DELIVERY_START,
        occurred_at=started_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=state.specification_version,
        payload={"obligation_id": state.obligation_id, "milestone": DeliveryMilestoneType.DELIVERY_COMMENCEMENT.value},
    ).to_lifecycle_event()
    return DeliveryActionResult(state=updated, event=ev)
