"""Physical futures notice of intention to deliver."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion
from ..types import LifecycleMetadata, TemporalPoint
from .types import NoticeId, NoticeRecord, NoticeStatus, NoticeType

__all__ = ("create_intention_to_deliver",)


def create_intention_to_deliver(
    *,
    notice_id: NoticeId | str,
    instrument_id: InstrumentId | str,
    seller_id: str,
    notice_at: TemporalPoint | datetime,
    quantity: Decimal | int,
    quantity_unit: str,
    delivery_location: str,
    clearing_house_id: str | None = None,
    grade_id: str | None = None,
    warrant_or_receipt_ids: tuple[str, ...] = (),
    source_id: str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> NoticeRecord:
    """Create a physical futures intention-to-deliver notice record."""
    return NoticeRecord(
        notice_id=NoticeId(notice_id),
        instrument_id=InstrumentId(instrument_id),
        notice_type=NoticeType.INTENTION_TO_DELIVER,
        status=NoticeStatus.RECORDED,
        issuer_id=seller_id,
        recipient_id=clearing_house_id,
        notice_at=notice_at,  # type: ignore[arg-type]
        published_at=published_at,  # type: ignore[arg-type]
        recorded_at=recorded_at,  # type: ignore[arg-type]
        quantity=quantity,  # type: ignore[arg-type]
        quantity_unit=quantity_unit,
        delivery_location=delivery_location,
        grade_id=grade_id,
        document_references=warrant_or_receipt_ids,
        source_id=source_id,
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        metadata=metadata,
    )
