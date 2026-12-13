"""Notice acceptance transition and NOTICE_ACCEPTANCE lifecycle event (Section 8.3)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import TemporalPoint
from .types import NoticeActionResult, NoticeBook, NoticeId, NoticeStatus

__all__ = ("accept_notice",)


def accept_notice(
    book: NoticeBook,
    notice_id: NoticeId | str,
    *,
    accepted_at: TemporalPoint | datetime,
    accepted_by: str,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> NoticeActionResult:
    """Record acceptance of a pending notice and emit ``NOTICE_ACCEPTANCE``."""
    nid = NoticeId(notice_id)
    current = book.get_latest(nid)
    if current is None:
        raise KeyError(f"Notice {nid!r} not found in NoticeBook")
    if not current.status.is_pending:
        raise ValueError(f"Cannot accept notice {nid!r} in status {current.status.value!r}")

    actor = _text(accepted_by, "accepted_by")
    src = _text(source_id, "source_id")
    updated = replace(
        current,
        status=NoticeStatus.ACCEPTED,
        effective_at=accepted_at,  # type: ignore[arg-type]
        published_at=published_at if published_at is not None else current.published_at,
        recorded_at=recorded_at if recorded_at is not None else current.recorded_at,
        source_id=src,
        payload={**dict(current.payload), "accepted_by": actor},
    )
    new_book = book.append(updated)
    event = create_observed_event(
        instrument_id=current.instrument_id,
        event_type=LifecycleEventType.NOTICE_ACCEPTANCE,
        occurred_at=accepted_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        confirmed_by=actor,
        specification_version=current.specification_version,
        metadata=current.metadata,
        payload={"notice_id": str(nid), "notice_type": current.notice_type.value},
    ).to_lifecycle_event()
    return NoticeActionResult(book=new_book, notice=updated, event=event)
