"""Notice withdrawal transition respecting acceptance irrevocability and notice deadlines (Section 8.3)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import TemporalPoint
from .notice_windows import NoticeWindowSpec, is_notice_window_open
from .types import NoticeActionResult, NoticeBook, NoticeId, NoticeStatus

__all__ = ("withdraw_notice",)


def withdraw_notice(
    book: NoticeBook,
    notice_id: NoticeId | str,
    *,
    withdrawn_at: TemporalPoint | datetime,
    reason: str,
    withdrawn_by: str,
    source_id: str,
    window_spec: NoticeWindowSpec | None = None,
    allow_after_deadline: bool = False,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> NoticeActionResult:
    """Withdraw a pending notice (disallowed after acceptance or after window close unless explicitly permitted)."""
    nid = NoticeId(notice_id)
    current = book.get_latest(nid)
    if current is None:
        raise KeyError(f"Notice {nid!r} not found in NoticeBook")
    if not current.status.is_pending:
        raise ValueError(f"Cannot withdraw notice {nid!r} in status {current.status.value!r}")
    if window_spec is not None and not allow_after_deadline:
        if not is_notice_window_open(window_spec, withdrawn_at):
            raise ValueError(
                f"Cannot withdraw notice {nid!r} at {withdrawn_at!r}: notice window {window_spec.window_id!r} is closed"
            )

    cleaned_reason = _text(reason, "reason")
    actor = _text(withdrawn_by, "withdrawn_by")
    src = _text(source_id, "source_id")
    updated = replace(
        current,
        status=NoticeStatus.WITHDRAWN,
        effective_at=withdrawn_at,  # type: ignore[arg-type]
        reason=cleaned_reason,
        published_at=published_at if published_at is not None else current.published_at,
        recorded_at=recorded_at if recorded_at is not None else current.recorded_at,
        source_id=src,
        payload={**dict(current.payload), "withdrawn_by": actor},
    )
    new_book = book.append(updated)
    event = create_observed_event(
        instrument_id=current.instrument_id,
        event_type=LifecycleEventType.CANCELLATION,
        occurred_at=withdrawn_at,
        source_id=src,
        status=LifecycleEventStatus.CANCELLED,
        published_at=published_at,
        recorded_at=recorded_at,
        confirmed_by=actor,
        specification_version=current.specification_version,
        metadata=current.metadata,
        payload={"notice_id": str(nid), "action": "withdrawn", "reason": cleaned_reason},
    ).to_lifecycle_event()
    return NoticeActionResult(book=new_book, notice=updated, event=event)
