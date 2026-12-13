"""Physical delivery period end (DELIVERY_END) — distinct from acceptance and final completion."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import TemporalPoint
from .base import DeliveryActionResult
from .types import DeliveryObligationState

__all__ = ("end_delivery",)


def end_delivery(
    state: DeliveryObligationState,
    *,
    ended_at: TemporalPoint | datetime,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> DeliveryActionResult:
    """Record physical delivery window end without prematurely marking delivery accepted or completed."""
    src = _text(source_id, "source_id")
    updated = replace(state, ended_at=ended_at)  # type: ignore[arg-type]
    ev = create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.DELIVERY_END,
        occurred_at=ended_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=state.specification_version,
        payload={"obligation_id": state.obligation_id},
    ).to_lifecycle_event()
    return DeliveryActionResult(state=updated, event=ev)
