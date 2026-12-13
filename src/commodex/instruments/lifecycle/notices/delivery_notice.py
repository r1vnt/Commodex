"""Physical delivery notice record builder."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion
from ..types import LifecycleMetadata, TemporalPoint
from .types import NoticeId, NoticeRecord, NoticeStatus, NoticeType

__all__ = ("create_delivery_notice",)


def create_delivery_notice(
    *,
    notice_id: NoticeId | str,
    instrument_id: InstrumentId | str,
    issuer_id: str,
    notice_at: TemporalPoint | datetime,
    quantity: Decimal | int,
    quantity_unit: str,
    delivery_location: str,
    recipient_id: str | None = None,
    grade_id: str | None = None,
    document_references: tuple[str, ...] = (),
    source_id: str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> NoticeRecord:
    """Create a supplied physical delivery :class:`NoticeRecord`."""
    return NoticeRecord(
        notice_id=NoticeId(notice_id),
        instrument_id=InstrumentId(instrument_id),
        notice_type=NoticeType.DELIVERY_NOTICE,
        status=NoticeStatus.RECORDED,
        issuer_id=issuer_id,
        recipient_id=recipient_id,
        notice_at=notice_at,  # type: ignore[arg-type]
        published_at=published_at,  # type: ignore[arg-type]
        recorded_at=recorded_at,  # type: ignore[arg-type]
        quantity=quantity,  # type: ignore[arg-type]
        quantity_unit=quantity_unit,
        delivery_location=delivery_location,
        grade_id=grade_id,
        document_references=document_references,
        source_id=source_id,
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        metadata=metadata,
    )
