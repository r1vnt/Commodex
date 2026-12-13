"""Product replacement and specification migration for listed series."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import (
    InstrumentId,
    ProductId,
    SpecificationVersion,
    _text,
)
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, LifecycleMetadata, _utc_instant
from .types import ListingRecord, ListingStatus

__all__ = (
    "ProductReplacementRecord",
    "replace_product",
    "migrate_listing_to_replacement",
)


@dataclass(frozen=True, slots=True)
class ProductReplacementRecord:
    """Immutable migration notice replacing an old product with a successor product/specification."""

    old_product_id: ProductId
    new_product_id: ProductId
    migration_date: date
    reason: str
    source_id: str
    new_specification_version: SpecificationVersion | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    metadata: LifecycleMetadata | None = None
    event: LifecycleEvent | None = None


def replace_product(
    *,
    old_product_id: ProductId | str,
    new_product_id: ProductId | str,
    migration_date: date,
    reason: str,
    source_id: str,
    new_specification_version: SpecificationVersion | str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    metadata: LifecycleMetadata | None = None,
) -> ProductReplacementRecord:
    """Record migration from ``old_product_id`` to ``new_product_id``."""
    if type(migration_date) is not date:
        raise TypeError("migration_date must be an exact civil date")
    old_pid = ProductId(old_product_id)
    new_pid = ProductId(new_product_id)
    if old_pid == new_pid:
        raise ValueError("new_product_id must differ from old_product_id")
    cleaned_reason = _text(reason, "reason")
    src = _text(source_id, "source_id")
    sver = SpecificationVersion(new_specification_version) if new_specification_version else None
    ev = create_observed_event(
        instrument_id=InstrumentId(f"COMMODEX:{old_pid}:PRODUCT"),
        event_type=LifecycleEventType.AMENDMENT,
        occurred_at=migration_date,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=sver,
        metadata=metadata,
        payload={
            "old_product_id": str(old_pid),
            "new_product_id": str(new_pid),
            "action": "product_replacement",
            "reason": cleaned_reason,
        },
    ).to_lifecycle_event()
    return ProductReplacementRecord(
        old_product_id=old_pid,
        new_product_id=new_pid,
        migration_date=migration_date,
        reason=cleaned_reason,
        source_id=src,
        new_specification_version=sver,
        published_at=_utc_instant(published_at, "published_at"),
        recorded_at=_utc_instant(recorded_at, "recorded_at"),
        metadata=metadata,
        event=ev,
    )


def migrate_listing_to_replacement(
    record: ListingRecord,
    replacement: ProductReplacementRecord,
) -> ListingRecord:
    """Mark an existing :class:`ListingRecord` as ``REPLACED`` pointing to the successor product."""
    if record.product_id != replacement.old_product_id:
        raise ValueError(
            f"Listing product {record.product_id!r} does not match replacement old_product_id {replacement.old_product_id!r}"
        )
    return replace(
        record,
        status=ListingStatus.REPLACED,
        replacement_product_id=replacement.new_product_id,
        specification_version=replacement.new_specification_version or record.specification_version,
        source_id=replacement.source_id,
    )
