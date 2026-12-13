"""Cash or alternative settlement election notice builder."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion, _text
from ..types import LifecycleMetadata, TemporalPoint
from .types import NoticeId, NoticeRecord, NoticeStatus, NoticeType

__all__ = ("create_settlement_election_notice",)


def create_settlement_election_notice(
    *,
    notice_id: NoticeId | str,
    instrument_id: InstrumentId | str,
    electing_party_id: str,
    elected_method: str,
    notice_at: TemporalPoint | datetime,
    permitted_methods: Iterable[str] = (),
    recipient_id: str | None = None,
    source_id: str | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    metadata: LifecycleMetadata | None = None,
) -> NoticeRecord:
    """Create a contractual settlement election notice (validating against permitted methods if provided)."""
    method = _text(elected_method, "elected_method").lower()
    allowed = {m.strip().lower() for m in permitted_methods}
    if allowed and method not in allowed:
        raise ValueError(f"Settlement method {method!r} is not among permitted methods {sorted(allowed)}")
    return NoticeRecord(
        notice_id=NoticeId(notice_id),
        instrument_id=InstrumentId(instrument_id),
        notice_type=NoticeType.CASH_SETTLEMENT_ELECTION,
        status=NoticeStatus.RECORDED,
        issuer_id=electing_party_id,
        recipient_id=recipient_id,
        notice_at=notice_at,  # type: ignore[arg-type]
        published_at=published_at,  # type: ignore[arg-type]
        recorded_at=recorded_at,  # type: ignore[arg-type]
        settlement_method=method,
        source_id=source_id,
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        metadata=metadata,
    )
