"""Product discontinuation: ceasing generation of new contract series."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, ProductId, _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, LifecycleMetadata, _utc_instant

__all__ = (
    "ProductDiscontinuationRecord",
    "discontinue_product",
)


@dataclass(frozen=True, slots=True)
class ProductDiscontinuationRecord:
    """Immutable declaration that a product will no longer list new contract series."""

    product_id: ProductId
    effective_date: date
    reason: str
    source_id: str
    allow_existing_series_runoff: bool = True
    last_new_series_date: date | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    metadata: LifecycleMetadata | None = None
    event: LifecycleEvent | None = None

    def allows_new_series_on(self, candidate_date: date) -> bool:
        if type(candidate_date) is not date:
            raise TypeError("candidate_date must be an exact civil date")
        cutoff = self.last_new_series_date or self.effective_date
        return candidate_date < cutoff


def discontinue_product(
    *,
    product_id: ProductId | str,
    effective_date: date,
    reason: str,
    source_id: str,
    allow_existing_series_runoff: bool = True,
    last_new_series_date: date | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    metadata: LifecycleMetadata | None = None,
) -> ProductDiscontinuationRecord:
    """Discontinue generation of new series for ``product_id`` effective ``effective_date``."""
    if type(effective_date) is not date:
        raise TypeError("effective_date must be an exact civil date")
    if last_new_series_date is not None and type(last_new_series_date) is not date:
        raise TypeError("last_new_series_date must be an exact civil date")
    pid = ProductId(product_id)
    cleaned_reason = _text(reason, "reason")
    src = _text(source_id, "source_id")
    ev = create_observed_event(
        instrument_id=InstrumentId(f"COMMODEX:{pid}:PRODUCT"),
        event_type=LifecycleEventType.EARLY_TERMINATION,
        occurred_at=effective_date,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        metadata=metadata,
        payload={
            "product_id": str(pid),
            "action": "product_discontinuation",
            "allow_existing_series_runoff": allow_existing_series_runoff,
            "reason": cleaned_reason,
        },
    ).to_lifecycle_event()
    return ProductDiscontinuationRecord(
        product_id=pid,
        effective_date=effective_date,
        reason=cleaned_reason,
        source_id=src,
        allow_existing_series_runoff=allow_existing_series_runoff,
        last_new_series_date=last_new_series_date,
        published_at=_utc_instant(published_at, "published_at"),
        recorded_at=_utc_instant(recorded_at, "recorded_at"),
        metadata=metadata,
        event=ev,
    )
