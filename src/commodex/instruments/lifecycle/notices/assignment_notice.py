"""Assignment notice record linking an assigned obligation back to an intention or exercise notice."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion
from ..types import LifecycleMetadata, TemporalPoint
from .types import NoticeId, NoticeRecord, NoticeStatus, NoticeType

__all__ = ("create_assignment_notice",)


def create_assignment_notice(
    *,
    notice_id: NoticeId | str,
    instrument_id: InstrumentId | str,
    clearing_house_id: str,
    assigned_party_id: str,
    notice_at: TemporalPoint | datetime,
    quantity: Decimal | int | None = None,
    quantity_unit: str | None = None,
    delivery_location: str | None = None,
    grade_id: str | None = None,
    related_notice_id: NoticeId | str | None = None,
    source_id: str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> NoticeRecord:
    """Create a supplied clearing-house or counterparty assignment notice."""
    return NoticeRecord(
        notice_id=NoticeId(notice_id),
        instrument_id=InstrumentId(instrument_id),
        notice_type=NoticeType.ASSIGNMENT_NOTICE,
        status=NoticeStatus.ASSIGNED,
        issuer_id=clearing_house_id,
        recipient_id=assigned_party_id,
        notice_at=notice_at,  # type: ignore[arg-type]
        published_at=published_at,  # type: ignore[arg-type]
        recorded_at=recorded_at,  # type: ignore[arg-type]
        quantity=quantity,  # type: ignore[arg-type]
        quantity_unit=quantity_unit,
        delivery_location=delivery_location,
        grade_id=grade_id,
        related_notice_id=NoticeId(related_notice_id) if related_notice_id else None,
        source_id=source_id,
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        metadata=metadata,
    )
