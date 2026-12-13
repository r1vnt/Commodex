"""Product launch lifecycle records for introducing new commodity products."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import (
    InstrumentId,
    ProductId,
    SpecificationVersion,
    VenueId,
    _text,
)
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, LifecycleMetadata, _utc_instant

__all__ = (
    "ProductLaunchRecord",
    "launch_product",
)


@dataclass(frozen=True, slots=True)
class ProductLaunchRecord:
    """Immutable record capturing the launch of a new commodity product on a venue."""

    product_id: ProductId
    launch_date: date
    source_id: str
    venue_id: VenueId | None = None
    specification_version: SpecificationVersion | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    description: str = ""
    metadata: LifecycleMetadata | None = None
    event: LifecycleEvent | None = None


def launch_product(
    *,
    product_id: ProductId | str,
    launch_date: date,
    source_id: str,
    venue_id: VenueId | str | None = None,
    specification_version: SpecificationVersion | str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    description: str = "",
    metadata: LifecycleMetadata | None = None,
) -> ProductLaunchRecord:
    """Record the introduction of a new product and emit its CREATION lifecycle event."""
    if type(launch_date) is not date:
        raise TypeError("launch_date must be an exact civil date")
    pid = ProductId(product_id)
    src = _text(source_id, "source_id")
    vid = VenueId(venue_id) if venue_id is not None else None
    sver = SpecificationVersion(specification_version) if specification_version else None
    ev = create_observed_event(
        instrument_id=InstrumentId(f"COMMODEX:{pid}:PRODUCT"),
        event_type=LifecycleEventType.CREATION,
        occurred_at=launch_date,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=sver,
        metadata=metadata,
        payload={"product_id": str(pid), "venue_id": str(vid) if vid else None, "action": "product_launch"},
    ).to_lifecycle_event()
    return ProductLaunchRecord(
        product_id=pid,
        launch_date=launch_date,
        source_id=src,
        venue_id=vid,
        specification_version=sver,
        published_at=_utc_instant(published_at, "published_at"),
        recorded_at=_utc_instant(recorded_at, "recorded_at"),
        description=description,
        metadata=metadata,
        event=ev,
    )
