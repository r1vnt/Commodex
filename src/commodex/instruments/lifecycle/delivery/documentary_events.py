"""Physical delivery documentary events (B/L, warehouse warrant/receipt, NOR, certificates)."""

from __future__ import annotations

from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.delivery import DocumentCategory
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, TemporalPoint
from .types import DeliveryObligationState

__all__ = ("record_documentary_event",)


def record_documentary_event(
    state: DeliveryObligationState,
    *,
    document_category: DocumentCategory | str,
    document_id: str,
    occurred_at: TemporalPoint | datetime,
    issuer_id: str,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> LifecycleEvent:
    """Record issuance or presentation of a contractual physical delivery document."""
    cat = DocumentCategory(document_category)
    return create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.DELIVERY_NOTICE,
        occurred_at=occurred_at,
        source_id=_text(source_id, "source_id"),
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        confirmed_by=_text(issuer_id, "issuer_id"),
        evidence_reference=_text(document_id, "document_id"),
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "document_category": cat.value,
            "document_id": document_id,
        },
    ).to_lifecycle_event()
