"""Contractual title/ownership transfer (explicitly separate from risk transfer and Incoterms)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.delivery import TitleTransferTrigger
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import TemporalPoint
from .base import DeliveryActionResult
from .types import DeliveryMilestoneType, DeliveryObligationState

__all__ = ("record_title_transfer",)


def record_title_transfer(
    state: DeliveryObligationState,
    *,
    trigger: TitleTransferTrigger | str,
    transferred_at: TemporalPoint | datetime,
    from_party: str,
    to_party: str,
    source_id: str,
    document_references: tuple[str, ...] = (),
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> DeliveryActionResult:
    """Record contractual transfer of legal ownership/title."""
    trig = TitleTransferTrigger(trigger)
    updated = replace(state, title_transferred=True)
    ev = create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PHYSICAL_SETTLEMENT,
        occurred_at=transferred_at,
        source_id=_text(source_id, "source_id"),
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "milestone": DeliveryMilestoneType.TITLE_TRANSFER.value,
            "trigger": trig.value,
            "from_party": _text(from_party, "from_party"),
            "to_party": _text(to_party, "to_party"),
            "document_references": document_references,
        },
    ).to_lifecycle_event()
    return DeliveryActionResult(state=updated, event=ev)
