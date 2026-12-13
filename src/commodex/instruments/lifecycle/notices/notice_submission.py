"""Recording externally supplied notices into an immutable NoticeBook (Section 8.3).

Commodex records, validates, and audits supplied notice records; it never
submits live delivery or exercise notices to exchanges or clearing houses.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from .notice_windows import NoticeWindowSpec
from .types import NoticeActionResult, NoticeBook, NoticeId, NoticeRecord, NoticeStatus, NoticeType
from .validation import validate_notice

__all__ = (
    "record_notice",
    "get_pending_notices",
    "get_notice_history",
)

_NOTICE_TO_LIFECYCLE_EVENT: dict[NoticeType, LifecycleEventType] = {
    NoticeType.FIRST_NOTICE: LifecycleEventType.FIRST_NOTICE,
    NoticeType.LAST_NOTICE: LifecycleEventType.LAST_NOTICE,
    NoticeType.DELIVERY_NOTICE: LifecycleEventType.DELIVERY_NOTICE,
    NoticeType.INTENTION_TO_DELIVER: LifecycleEventType.DELIVERY_NOTICE,
    NoticeType.ASSIGNMENT_NOTICE: LifecycleEventType.ASSIGNMENT,
    NoticeType.NOMINATION_NOTICE: LifecycleEventType.NOMINATION,
    NoticeType.SHIPMENT_NOTICE: LifecycleEventType.DELIVERY_START,
    NoticeType.LOADING_NOTICE: LifecycleEventType.DELIVERY_START,
    NoticeType.EXERCISE_NOTICE: LifecycleEventType.EXERCISE,
    NoticeType.CASH_SETTLEMENT_ELECTION: LifecycleEventType.AMENDMENT,
    NoticeType.QUALITY_NOTICE: LifecycleEventType.QUALITY_RECONCILIATION,
    NoticeType.TERMINATION_NOTICE: LifecycleEventType.EARLY_TERMINATION,
    NoticeType.FORCE_MAJEURE_NOTICE: LifecycleEventType.SUSPENSION,
    NoticeType.DOCUMENTARY_NOTICE: LifecycleEventType.DELIVERY_NOTICE,
}


def record_notice(
    book: NoticeBook,
    notice: NoticeRecord,
    *,
    window_spec: NoticeWindowSpec | None = None,
    required_documents: Iterable[str] = (),
    permitted_settlement_methods: Iterable[str] = (),
    validate: bool = True,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> NoticeActionResult:
    """Validate and record a supplied ``notice`` in ``book`` without submitting to any external venue."""
    if not isinstance(book, NoticeBook):
        raise TypeError("book must be a NoticeBook")
    if not isinstance(notice, NoticeRecord):
        raise TypeError("notice must be a NoticeRecord")
    if book.get_latest(notice.notice_id) is not None:
        raise ValueError(f"Notice {notice.notice_id!r} is already recorded in NoticeBook")

    stored = replace(
        notice,
        status=NoticeStatus.PENDING if notice.status in {NoticeStatus.DRAFT, NoticeStatus.RECORDED} else notice.status,
        recorded_at=recorded_at if recorded_at is not None else notice.recorded_at,
    )
    if validate:
        validate_notice(
            stored,
            window_spec=window_spec,
            required_documents=required_documents,
            permitted_settlement_methods=permitted_settlement_methods,
        ).raise_if_invalid()

    updated_book = book.append(stored)
    ev_type = _NOTICE_TO_LIFECYCLE_EVENT.get(stored.notice_type, LifecycleEventType.DELIVERY_NOTICE)
    ev = create_observed_event(
        instrument_id=stored.instrument_id,
        event_type=ev_type,
        occurred_at=stored.notice_at,
        source_id=stored.source_id or stored.issuer_id,
        status=LifecycleEventStatus.OCCURRED,
        published_at=stored.published_at,
        recorded_at=stored.recorded_at,
        specification_version=stored.specification_version,
        metadata=stored.metadata,
        payload={
            "notice_id": str(stored.notice_id),
            "notice_type": stored.notice_type.value,
            "notice_status": stored.status.value,
            "issuer_id": stored.issuer_id,
        },
    ).to_lifecycle_event()
    return NoticeActionResult(book=updated_book, notice=stored, event=ev)


def get_pending_notices(
    book: NoticeBook,
    *,
    notice_type: NoticeType | str | None = None,
) -> tuple[NoticeRecord, ...]:
    """Return all notices in ``book`` whose latest status is pending/recorded."""
    target = NoticeType(notice_type) if notice_type is not None else None
    latest = book.latest_by_id()
    pending = [
        rec
        for rec in latest.values()
        if rec.status.is_pending and (target is None or rec.notice_type is target)
    ]
    return tuple(sorted(pending, key=lambda r: str(r.notice_id)))


def get_notice_history(
    book: NoticeBook,
    notice_id: NoticeId | str | None = None,
) -> tuple[NoticeRecord, ...]:
    """Return the full immutable audit trail for ``notice_id`` (or the entire book if omitted)."""
    if notice_id is None:
        return book.history
    target = NoticeId(notice_id)
    return tuple(rec for rec in book.history if rec.notice_id == target)
