"""Contractual early termination and externally reported force majeure notice records."""

from __future__ import annotations

from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion, _text
from ..types import LifecycleMetadata, TemporalPoint
from .types import NoticeId, NoticeRecord, NoticeStatus, NoticeType

__all__ = (
    "create_termination_notice",
    "create_force_majeure_notice",
)


def create_termination_notice(
    *,
    notice_id: NoticeId | str,
    instrument_id: InstrumentId | str,
    issuer_id: str,
    notice_at: TemporalPoint | datetime,
    effective_at: TemporalPoint | datetime,
    reason: str,
    recipient_id: str | None = None,
    source_id: str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> NoticeRecord:
    """Create a contractual termination notice record."""
    return NoticeRecord(
        notice_id=NoticeId(notice_id),
        instrument_id=InstrumentId(instrument_id),
        notice_type=NoticeType.TERMINATION_NOTICE,
        status=NoticeStatus.RECORDED,
        issuer_id=issuer_id,
        recipient_id=recipient_id,
        notice_at=notice_at,  # type: ignore[arg-type]
        effective_at=effective_at,  # type: ignore[arg-type]
        published_at=published_at,  # type: ignore[arg-type]
        recorded_at=recorded_at,  # type: ignore[arg-type]
        reason=_text(reason, "reason"),
        source_id=source_id,
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        metadata=metadata,
    )


def create_force_majeure_notice(
    *,
    notice_id: NoticeId | str,
    instrument_id: InstrumentId | str,
    issuer_id: str,
    notice_at: TemporalPoint | datetime,
    reason: str,
    effective_at: TemporalPoint | datetime | None = None,
    recipient_id: str | None = None,
    document_references: tuple[str, ...] = (),
    source_id: str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> NoticeRecord:
    """Record an externally reported force majeure notice without adjudicating legal validity."""
    return NoticeRecord(
        notice_id=NoticeId(notice_id),
        instrument_id=InstrumentId(instrument_id),
        notice_type=NoticeType.FORCE_MAJEURE_NOTICE,
        status=NoticeStatus.PENDING,
        issuer_id=issuer_id,
        recipient_id=recipient_id,
        notice_at=notice_at,  # type: ignore[arg-type]
        effective_at=effective_at,  # type: ignore[arg-type]
        published_at=published_at,  # type: ignore[arg-type]
        recorded_at=recorded_at,  # type: ignore[arg-type]
        document_references=document_references,
        reason=_text(reason, "reason"),
        source_id=source_id,
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        metadata=metadata,
        payload={"requires_contractual_resolution": True},
    )
