"""Documentary, nomination, shipment, loading, and quality notice record builders."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion
from ..types import LifecycleMetadata, TemporalPoint
from .types import NoticeId, NoticeRecord, NoticeStatus, NoticeType

__all__ = (
    "create_documentary_notice",
    "create_nomination_notice",
    "create_shipment_notice",
    "create_loading_notice",
    "create_quality_notice",
)


def create_documentary_notice(
    *,
    notice_id: NoticeId | str,
    instrument_id: InstrumentId | str,
    issuer_id: str,
    notice_at: TemporalPoint | datetime,
    document_references: tuple[str, ...],
    recipient_id: str | None = None,
    source_id: str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> NoticeRecord:
    """Create a notice attesting required physical contractual documents (B/L, warrant, assay)."""
    if not document_references:
        raise ValueError("Documentary notice requires at least one document reference")
    return NoticeRecord(
        notice_id=NoticeId(notice_id),
        instrument_id=InstrumentId(instrument_id),
        notice_type=NoticeType.DOCUMENTARY_NOTICE,
        status=NoticeStatus.RECORDED,
        issuer_id=issuer_id,
        recipient_id=recipient_id,
        notice_at=notice_at,  # type: ignore[arg-type]
        published_at=published_at,  # type: ignore[arg-type]
        recorded_at=recorded_at,  # type: ignore[arg-type]
        document_references=document_references,
        source_id=source_id,
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        metadata=metadata,
    )


def create_nomination_notice(
    *,
    notice_id: NoticeId | str,
    instrument_id: InstrumentId | str,
    issuer_id: str,
    notice_at: TemporalPoint | datetime,
    quantity: Decimal | int,
    quantity_unit: str,
    delivery_location: str,
    recipient_id: str | None = None,
    source_id: str | None = None,
) -> NoticeRecord:
    """Create an energy/physical delivery scheduling nomination notice."""
    return NoticeRecord(
        notice_id=NoticeId(notice_id),
        instrument_id=InstrumentId(instrument_id),
        notice_type=NoticeType.NOMINATION_NOTICE,
        status=NoticeStatus.RECORDED,
        issuer_id=issuer_id,
        recipient_id=recipient_id,
        notice_at=notice_at,  # type: ignore[arg-type]
        quantity=quantity,  # type: ignore[arg-type]
        quantity_unit=quantity_unit,
        delivery_location=delivery_location,
        source_id=source_id,
    )


def create_shipment_notice(
    *,
    notice_id: NoticeId | str,
    instrument_id: InstrumentId | str,
    issuer_id: str,
    notice_at: TemporalPoint | datetime,
    delivery_location: str,
    vessel_or_carrier: str | None = None,
    document_references: tuple[str, ...] = (),
    source_id: str | None = None,
) -> NoticeRecord:
    """Create a physical cargo shipment arrangement notice."""
    return NoticeRecord(
        notice_id=NoticeId(notice_id),
        instrument_id=InstrumentId(instrument_id),
        notice_type=NoticeType.SHIPMENT_NOTICE,
        status=NoticeStatus.RECORDED,
        issuer_id=issuer_id,
        notice_at=notice_at,  # type: ignore[arg-type]
        delivery_location=delivery_location,
        document_references=document_references,
        source_id=source_id,
        payload={"vessel_or_carrier": vessel_or_carrier} if vessel_or_carrier else {},
    )


def create_loading_notice(
    *,
    notice_id: NoticeId | str,
    instrument_id: InstrumentId | str,
    issuer_id: str,
    notice_at: TemporalPoint | datetime,
    delivery_location: str,
    quantity: Decimal | int | None = None,
    quantity_unit: str | None = None,
    document_references: tuple[str, ...] = (),
    source_id: str | None = None,
) -> NoticeRecord:
    """Create a terminal or vessel loading notice (e.g., Notice of Readiness)."""
    return NoticeRecord(
        notice_id=NoticeId(notice_id),
        instrument_id=InstrumentId(instrument_id),
        notice_type=NoticeType.LOADING_NOTICE,
        status=NoticeStatus.RECORDED,
        issuer_id=issuer_id,
        notice_at=notice_at,  # type: ignore[arg-type]
        quantity=quantity,  # type: ignore[arg-type]
        quantity_unit=quantity_unit,
        delivery_location=delivery_location,
        document_references=document_references,
        source_id=source_id,
    )


def create_quality_notice(
    *,
    notice_id: NoticeId | str,
    instrument_id: InstrumentId | str,
    issuer_id: str,
    notice_at: TemporalPoint | datetime,
    grade_id: str,
    compliant: bool,
    reason: str = "",
    document_references: tuple[str, ...] = (),
    source_id: str | None = None,
) -> NoticeRecord:
    """Create a physical commodity quality conformity or rejection notice."""
    return NoticeRecord(
        notice_id=NoticeId(notice_id),
        instrument_id=InstrumentId(instrument_id),
        notice_type=NoticeType.QUALITY_NOTICE,
        status=NoticeStatus.RECORDED,
        issuer_id=issuer_id,
        notice_at=notice_at,  # type: ignore[arg-type]
        grade_id=grade_id,
        reason=reason,
        document_references=document_references,
        source_id=source_id,
        payload={"compliant": bool(compliant)},
    )
