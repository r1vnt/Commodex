"""Option exercise instruction notice builder."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion
from ..types import LifecycleMetadata, TemporalPoint
from .types import NoticeId, NoticeRecord, NoticeStatus, NoticeType

__all__ = ("create_exercise_notice",)


def create_exercise_notice(
    *,
    notice_id: NoticeId | str,
    instrument_id: InstrumentId | str,
    holder_id: str,
    notice_at: TemporalPoint | datetime,
    quantity: Decimal | int,
    quantity_unit: str = "contracts",
    exercise_mode: str = "manual",
    recipient_id: str | None = None,
    source_id: str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> NoticeRecord:
    """Create a supplied option exercise instruction notice record."""
    return NoticeRecord(
        notice_id=NoticeId(notice_id),
        instrument_id=InstrumentId(instrument_id),
        notice_type=NoticeType.EXERCISE_NOTICE,
        status=NoticeStatus.RECORDED,
        issuer_id=holder_id,
        recipient_id=recipient_id,
        notice_at=notice_at,  # type: ignore[arg-type]
        published_at=published_at,  # type: ignore[arg-type]
        recorded_at=recorded_at,  # type: ignore[arg-type]
        quantity=quantity,  # type: ignore[arg-type]
        quantity_unit=quantity_unit,
        source_id=source_id,
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        metadata=metadata,
        payload={"exercise_mode": exercise_mode},
    )
