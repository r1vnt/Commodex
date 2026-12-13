"""Core immutable types, enums, and audit log for lifecycle notices (Section 8)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion, _Identifier, _text
from ..types import (
    LifecycleEvent,
    LifecycleMetadata,
    TemporalPoint,
    _freeze_mapping,
    _opt_text,
    _temporal_point,
    _utc_instant,
)

__all__ = (
    "NoticeId",
    "NoticeType",
    "NoticeStatus",
    "NoticeRecord",
    "NoticeActionResult",
    "NoticeBook",
)


class NoticeId(_Identifier):
    """Unique identifier for a supplied contractual or exchange notice."""

    __slots__ = ()


class NoticeType(StrEnum):
    """All supported commodity instrument notice categories (Section 8.2)."""

    FIRST_NOTICE = "first_notice"
    LAST_NOTICE = "last_notice"
    DELIVERY_NOTICE = "delivery_notice"
    INTENTION_TO_DELIVER = "intention_to_deliver"
    ASSIGNMENT_NOTICE = "assignment_notice"
    NOMINATION_NOTICE = "nomination_notice"
    SHIPMENT_NOTICE = "shipment_notice"
    LOADING_NOTICE = "loading_notice"
    EXERCISE_NOTICE = "exercise_notice"
    CASH_SETTLEMENT_ELECTION = "cash_settlement_election"
    QUALITY_NOTICE = "quality_notice"
    TERMINATION_NOTICE = "termination_notice"
    FORCE_MAJEURE_NOTICE = "force_majeure_notice"
    DOCUMENTARY_NOTICE = "documentary_notice"


class NoticeStatus(StrEnum):
    """Lifecycle status of an individual notice record."""

    DRAFT = "draft"
    RECORDED = "recorded"
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"
    ASSIGNED = "assigned"
    EXPIRED = "expired"
    SUPERSEDED = "superseded"

    @property
    def is_pending(self) -> bool:
        return self in {NoticeStatus.RECORDED, NoticeStatus.PENDING}

    @property
    def is_final(self) -> bool:
        return self in {
            NoticeStatus.ACCEPTED,
            NoticeStatus.REJECTED,
            NoticeStatus.WITHDRAWN,
            NoticeStatus.ASSIGNED,
            NoticeStatus.EXPIRED,
            NoticeStatus.SUPERSEDED,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class NoticeRecord:
    """Immutable representation of an externally supplied notice (Commodex never submits live exchange notices)."""

    notice_id: NoticeId
    instrument_id: InstrumentId
    notice_type: NoticeType
    status: NoticeStatus = NoticeStatus.RECORDED
    issuer_id: str
    recipient_id: str | None = None
    notice_at: TemporalPoint
    effective_at: TemporalPoint | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    quantity: Decimal | None = None
    quantity_unit: str | None = None
    delivery_location: str | None = None
    grade_id: str | None = None
    settlement_method: str | None = None
    document_references: tuple[str, ...] = ()
    related_notice_id: NoticeId | None = None
    supersedes_notice_id: NoticeId | None = None
    reason: str = ""
    source_id: str | None = None
    specification_version: SpecificationVersion | None = None
    metadata: LifecycleMetadata | None = None
    payload: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        nid = NoticeId(self.notice_id)
        object.__setattr__(self, "notice_id", nid)
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "notice_type", NoticeType(self.notice_type))
        object.__setattr__(self, "status", NoticeStatus(self.status))
        object.__setattr__(self, "issuer_id", _text(self.issuer_id, "issuer_id"))
        object.__setattr__(self, "recipient_id", _opt_text(self.recipient_id, "recipient_id"))
        nt = _temporal_point(self.notice_at, "notice_at")
        if nt is None:
            raise ValueError("notice_at is required")
        object.__setattr__(self, "notice_at", nt)
        object.__setattr__(self, "effective_at", _temporal_point(self.effective_at, "effective_at"))
        object.__setattr__(self, "published_at", _utc_instant(self.published_at, "published_at"))
        object.__setattr__(self, "recorded_at", _utc_instant(self.recorded_at, "recorded_at"))
        if self.quantity is not None:
            if isinstance(self.quantity, bool) or not isinstance(self.quantity, (Decimal, int)):
                raise TypeError("quantity must be a Decimal or int")
            dec = Decimal(self.quantity) if isinstance(self.quantity, int) else self.quantity
            if not dec.is_finite() or dec <= 0:
                raise ValueError("quantity must be a finite positive Decimal")
            object.__setattr__(self, "quantity", dec)
        object.__setattr__(self, "quantity_unit", _opt_text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "delivery_location", _opt_text(self.delivery_location, "delivery_location"))
        object.__setattr__(self, "grade_id", _opt_text(self.grade_id, "grade_id"))
        object.__setattr__(self, "settlement_method", _opt_text(self.settlement_method, "settlement_method"))
        if isinstance(self.document_references, (str, bytes)):
            raise TypeError("document_references must be a collection of strings")
        object.__setattr__(
            self,
            "document_references",
            tuple(_text(doc, "document_reference") for doc in self.document_references),
        )
        if self.related_notice_id is not None:
            object.__setattr__(self, "related_notice_id", NoticeId(self.related_notice_id))
        if self.supersedes_notice_id is not None:
            sup = NoticeId(self.supersedes_notice_id)
            if sup == nid:
                raise ValueError("Notice cannot supersede itself")
            object.__setattr__(self, "supersedes_notice_id", sup)
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")
        object.__setattr__(self, "source_id", _opt_text(self.source_id, "source_id"))
        if self.specification_version is not None:
            object.__setattr__(self, "specification_version", SpecificationVersion(self.specification_version))
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")
        object.__setattr__(self, "payload", _freeze_mapping(self.payload, "payload"))


@dataclass(frozen=True, slots=True)
class NoticeActionResult:
    """Updated immutable :class:`NoticeBook`, resulting :class:`NoticeRecord`, and :class:`LifecycleEvent`."""

    book: NoticeBook
    notice: NoticeRecord
    event: LifecycleEvent


@dataclass(frozen=True, slots=True)
class NoticeBook:
    """Immutable append-only audit log of recorded notices and their state transitions."""

    instrument_id: InstrumentId
    history: tuple[NoticeRecord, ...] = ()

    def __post_init__(self) -> None:
        inst = InstrumentId(self.instrument_id)
        object.__setattr__(self, "instrument_id", inst)
        items = tuple(self.history)
        for item in items:
            if not isinstance(item, NoticeRecord):
                raise TypeError("history must contain NoticeRecord instances")
            if item.instrument_id != inst:
                raise ValueError(f"Notice {item.notice_id!r} targets {item.instrument_id!r}, expected {inst!r}")
        object.__setattr__(self, "history", items)

    def append(self, notice: NoticeRecord) -> NoticeBook:
        return NoticeBook(instrument_id=self.instrument_id, history=(*self.history, notice))

    def latest_by_id(self) -> dict[NoticeId, NoticeRecord]:
        latest: dict[NoticeId, NoticeRecord] = {}
        for item in self.history:
            latest[item.notice_id] = item
        return latest

    def get_latest(self, notice_id: NoticeId | str) -> NoticeRecord | None:
        return self.latest_by_id().get(NoticeId(notice_id))
