"""Series activation: making a confirmed listing active under its applicable specification."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import SpecificationVersion, _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import TemporalPoint
from .listing import ListingActionResult
from .types import ListingRecord, ListingStatus

__all__ = ("activate_series",)


def activate_series(
    record: ListingRecord,
    *,
    activated_at: TemporalPoint | datetime,
    source_id: str,
    specification_version: SpecificationVersion | str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> ListingActionResult:
    """Activate a confirmed listing so the instrument is available under its applicable rules.

    Rejects projected/unconfirmed listings — an instrument must be confirmed as
    listed before it can be activated.
    """
    if not isinstance(record, ListingRecord):
        raise TypeError("record must be a ListingRecord")
    if not record.is_confirmed or record.status is ListingStatus.PROJECTED:
        raise ValueError(
            f"Cannot activate unconfirmed/projected listing {record.listing_id!r}; confirm listing first."
        )
    if record.status in {ListingStatus.DELISTED, ListingStatus.DISCONTINUED, ListingStatus.REPLACED, ListingStatus.WITHDRAWN}:
        raise ValueError(f"Cannot activate listing in status {record.status.value!r}")

    src = _text(source_id, "source_id")
    spec_ver = SpecificationVersion(specification_version) if specification_version else record.specification_version
    updated = replace(
        record,
        status=ListingStatus.ACTIVE,
        activated_at=activated_at,  # type: ignore[arg-type]
        specification_version=spec_ver,
        source_id=src,
    )
    event = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.SERIES_ACTIVATION,
        occurred_at=activated_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=spec_ver,
        metadata=record.metadata,
        payload={"listing_id": str(record.listing_id)},
    ).to_lifecycle_event()
    return ListingActionResult(record=updated, event=event)
