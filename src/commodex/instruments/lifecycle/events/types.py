"""Typed event classes distinguishing Scheduled, Observed, and Derived lifecycle events (Section 4.2).

A scheduled event represents an expected contractual milestone and is never proof
that the real-world event occurred. Real-world occurrences require an explicit
:class:`ObservedEvent`, and downstream consequences (obligations, positions,
true-ups) are modelled as :class:`DerivedEvent`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion, _text
from ..enums import LifecycleEventStatus, LifecycleEventType, LifecycleTriggerType
from ..types import (
    LifecycleCondition,
    LifecycleDeadline,
    LifecycleDependency,
    LifecycleEvent,
    LifecycleEventId,
    LifecycleMetadata,
    LifecycleWindow,
    TemporalPoint,
    _freeze_mapping,
    _opt_text,
    _temporal_point,
    _utc_instant,
)
from .identifiers import EventChainId, EventCorrelationId, EventSequenceNumber
from .status import OCCURRED_STATUSES

__all__ = (
    "EventClass",
    "ScheduledEvent",
    "ObservedEvent",
    "DerivedEvent",
    "TypedLifecycleEvent",
)


class EventClass(StrEnum):
    """Three fundamental classes of instrument lifecycle event (Section 4.2)."""

    SCHEDULED = "scheduled"
    OBSERVED = "observed"
    DERIVED = "derived"


def _common_payload(
    *,
    event_class: EventClass,
    correlation_id: EventCorrelationId | None,
    chain_id: EventChainId | None,
    sequence_number: int | None,
    extra: Mapping[str, object],
    user_payload: Mapping[str, object],
) -> dict[str, object]:
    merged: dict[str, object] = dict(user_payload)
    merged["event_class"] = event_class.value
    if correlation_id is not None:
        merged["correlation_id"] = str(correlation_id)
    if chain_id is not None:
        merged["chain_id"] = str(chain_id)
    if sequence_number is not None:
        merged["sequence_number"] = sequence_number
    merged.update(extra)
    return merged


@dataclass(frozen=True, slots=True, kw_only=True)
class ScheduledEvent:
    """Expected contractual or market lifecycle milestone (NOT proof of real-world occurrence)."""

    event_id: LifecycleEventId
    instrument_id: InstrumentId
    event_type: LifecycleEventType
    scheduled_at: TemporalPoint
    status: LifecycleEventStatus = LifecycleEventStatus.SCHEDULED
    effective_at: TemporalPoint | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    processed_at: UTCTimestamp | None = None
    trigger_type: LifecycleTriggerType = LifecycleTriggerType.DATE_BASED
    calendar_id: str | None = None
    rule_id: str | None = None
    specification_version: SpecificationVersion | None = None
    dependencies: tuple[LifecycleEventId, ...] = ()
    conditions: tuple[LifecycleCondition, ...] = ()
    window: LifecycleWindow | None = None
    deadline: LifecycleDeadline | None = None
    correlation_id: EventCorrelationId | None = None
    chain_id: EventChainId | None = None
    sequence_number: int | None = None
    supersedes_event_id: LifecycleEventId | None = None
    metadata: LifecycleMetadata | None = None
    payload: Mapping[str, object] = field(default_factory=dict)

    @property
    def event_class(self) -> EventClass:
        return EventClass.SCHEDULED

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_id", LifecycleEventId(self.event_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "event_type", LifecycleEventType(self.event_type))
        st = LifecycleEventStatus(self.status)
        if st in OCCURRED_STATUSES:
            raise ValueError(
                f"ScheduledEvent cannot have confirmed occurrence status {st.value!r}; "
                "record an ObservedEvent instead."
            )
        object.__setattr__(self, "status", st)
        sched = _temporal_point(self.scheduled_at, "scheduled_at")
        if sched is None:
            raise ValueError("ScheduledEvent requires scheduled_at")
        object.__setattr__(self, "scheduled_at", sched)
        object.__setattr__(self, "effective_at", _temporal_point(self.effective_at, "effective_at"))
        object.__setattr__(self, "published_at", _utc_instant(self.published_at, "published_at"))
        object.__setattr__(self, "recorded_at", _utc_instant(self.recorded_at, "recorded_at"))
        object.__setattr__(self, "processed_at", _utc_instant(self.processed_at, "processed_at"))
        object.__setattr__(self, "trigger_type", LifecycleTriggerType(self.trigger_type))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "rule_id", _opt_text(self.rule_id, "rule_id"))
        if self.specification_version is not None:
            object.__setattr__(self, "specification_version", SpecificationVersion(self.specification_version))
        object.__setattr__(self, "dependencies", tuple(LifecycleEventId(d) for d in self.dependencies))
        object.__setattr__(self, "conditions", tuple(self.conditions))
        if self.correlation_id is not None:
            object.__setattr__(self, "correlation_id", EventCorrelationId(self.correlation_id))
        if self.chain_id is not None:
            object.__setattr__(self, "chain_id", EventChainId(self.chain_id))
        if self.sequence_number is not None:
            object.__setattr__(self, "sequence_number", EventSequenceNumber(self.sequence_number))
        if self.supersedes_event_id is not None:
            object.__setattr__(self, "supersedes_event_id", LifecycleEventId(self.supersedes_event_id))
        object.__setattr__(self, "payload", _freeze_mapping(self.payload, "payload"))

    def to_lifecycle_event(self) -> LifecycleEvent:
        """Project into the canonical :class:`LifecycleEvent` record."""
        return LifecycleEvent(
            event_id=self.event_id,
            instrument_id=self.instrument_id,
            event_type=self.event_type,
            status=self.status,
            scheduled_at=self.scheduled_at,
            effective_at=self.effective_at,
            published_at=self.published_at,
            recorded_at=self.recorded_at,
            processed_at=self.processed_at,
            calendar_id=self.calendar_id,
            rule_id=self.rule_id,
            specification_version=self.specification_version,
            dependencies=self.dependencies,
            conditions=self.conditions,
            window=self.window,
            deadline=self.deadline,
            supersedes_event_id=self.supersedes_event_id,
            metadata=self.metadata,
            payload=_common_payload(
                event_class=EventClass.SCHEDULED,
                correlation_id=self.correlation_id,
                chain_id=self.chain_id,
                sequence_number=self.sequence_number,
                extra={"trigger_type": self.trigger_type.value},
                user_payload=self.payload,
            ),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservedEvent:
    """Explicit confirmation that a real-world contractual or market event occurred."""

    event_id: LifecycleEventId
    instrument_id: InstrumentId
    event_type: LifecycleEventType
    occurred_at: TemporalPoint
    source_id: str
    status: LifecycleEventStatus = LifecycleEventStatus.OCCURRED
    scheduled_event_id: LifecycleEventId | None = None
    effective_at: TemporalPoint | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    processed_at: UTCTimestamp | None = None
    confirmed_by: str | None = None
    evidence_reference: str | None = None
    specification_version: SpecificationVersion | None = None
    dependencies: tuple[LifecycleEventId, ...] = ()
    correlation_id: EventCorrelationId | None = None
    chain_id: EventChainId | None = None
    sequence_number: int | None = None
    supersedes_event_id: LifecycleEventId | None = None
    metadata: LifecycleMetadata | None = None
    payload: Mapping[str, object] = field(default_factory=dict)

    @property
    def event_class(self) -> EventClass:
        return EventClass.OBSERVED

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_id", LifecycleEventId(self.event_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "event_type", LifecycleEventType(self.event_type))
        occ = _temporal_point(self.occurred_at, "occurred_at")
        if occ is None:
            raise ValueError("ObservedEvent requires occurred_at")
        object.__setattr__(self, "occurred_at", occ)
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        st = LifecycleEventStatus(self.status)
        if st in {LifecycleEventStatus.PROJECTED, LifecycleEventStatus.SCHEDULED}:
            raise ValueError(f"ObservedEvent cannot have unconfirmed status {st.value!r}")
        object.__setattr__(self, "status", st)
        if self.scheduled_event_id is not None:
            object.__setattr__(self, "scheduled_event_id", LifecycleEventId(self.scheduled_event_id))
        object.__setattr__(self, "effective_at", _temporal_point(self.effective_at, "effective_at"))
        object.__setattr__(self, "published_at", _utc_instant(self.published_at, "published_at"))
        object.__setattr__(self, "recorded_at", _utc_instant(self.recorded_at, "recorded_at"))
        object.__setattr__(self, "processed_at", _utc_instant(self.processed_at, "processed_at"))
        object.__setattr__(self, "confirmed_by", _opt_text(self.confirmed_by, "confirmed_by"))
        object.__setattr__(self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference"))
        if self.specification_version is not None:
            object.__setattr__(self, "specification_version", SpecificationVersion(self.specification_version))
        object.__setattr__(self, "dependencies", tuple(LifecycleEventId(d) for d in self.dependencies))
        if self.correlation_id is not None:
            object.__setattr__(self, "correlation_id", EventCorrelationId(self.correlation_id))
        if self.chain_id is not None:
            object.__setattr__(self, "chain_id", EventChainId(self.chain_id))
        if self.sequence_number is not None:
            object.__setattr__(self, "sequence_number", EventSequenceNumber(self.sequence_number))
        if self.supersedes_event_id is not None:
            object.__setattr__(self, "supersedes_event_id", LifecycleEventId(self.supersedes_event_id))
        object.__setattr__(self, "payload", _freeze_mapping(self.payload, "payload"))

    def to_lifecycle_event(self) -> LifecycleEvent:
        """Project into the canonical :class:`LifecycleEvent` record."""
        extra: dict[str, object] = {"source_id": self.source_id}
        if self.scheduled_event_id is not None:
            extra["scheduled_event_id"] = str(self.scheduled_event_id)
        if self.confirmed_by is not None:
            extra["confirmed_by"] = self.confirmed_by
        if self.evidence_reference is not None:
            extra["evidence_reference"] = self.evidence_reference
        return LifecycleEvent(
            event_id=self.event_id,
            instrument_id=self.instrument_id,
            event_type=self.event_type,
            status=self.status,
            effective_at=self.effective_at,
            occurred_at=self.occurred_at,
            published_at=self.published_at,
            recorded_at=self.recorded_at,
            processed_at=self.processed_at,
            specification_version=self.specification_version,
            dependencies=self.dependencies,
            supersedes_event_id=self.supersedes_event_id,
            metadata=self.metadata,
            payload=_common_payload(
                event_class=EventClass.OBSERVED,
                correlation_id=self.correlation_id,
                chain_id=self.chain_id,
                sequence_number=self.sequence_number,
                extra=extra,
                user_payload=self.payload,
            ),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class DerivedEvent:
    """Downstream lifecycle event generated from one or more prerequisite events (e.g., exercise -> obligation)."""

    event_id: LifecycleEventId
    instrument_id: InstrumentId
    event_type: LifecycleEventType
    source_event_ids: tuple[LifecycleEventId, ...]
    derivation_rule_id: str
    status: LifecycleEventStatus = LifecycleEventStatus.PENDING
    scheduled_at: TemporalPoint | None = None
    effective_at: TemporalPoint | None = None
    occurred_at: TemporalPoint | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    processed_at: UTCTimestamp | None = None
    specification_version: SpecificationVersion | None = None
    correlation_id: EventCorrelationId | None = None
    chain_id: EventChainId | None = None
    sequence_number: int | None = None
    supersedes_event_id: LifecycleEventId | None = None
    metadata: LifecycleMetadata | None = None
    payload: Mapping[str, object] = field(default_factory=dict)

    @property
    def event_class(self) -> EventClass:
        return EventClass.DERIVED

    def __post_init__(self) -> None:
        eid = LifecycleEventId(self.event_id)
        object.__setattr__(self, "event_id", eid)
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "event_type", LifecycleEventType(self.event_type))
        if isinstance(self.source_event_ids, (str, bytes)):
            raise TypeError("source_event_ids must be a collection of LifecycleEventId values")
        src_ids = tuple(LifecycleEventId(s) for s in self.source_event_ids)
        if not src_ids:
            raise ValueError("DerivedEvent requires at least one source_event_id")
        if eid in src_ids:
            raise ValueError(f"DerivedEvent {eid!r} cannot derive from itself")
        object.__setattr__(self, "source_event_ids", src_ids)
        object.__setattr__(self, "derivation_rule_id", _text(self.derivation_rule_id, "derivation_rule_id"))
        object.__setattr__(self, "status", LifecycleEventStatus(self.status))
        object.__setattr__(self, "scheduled_at", _temporal_point(self.scheduled_at, "scheduled_at"))
        object.__setattr__(self, "effective_at", _temporal_point(self.effective_at, "effective_at"))
        object.__setattr__(self, "occurred_at", _temporal_point(self.occurred_at, "occurred_at"))
        object.__setattr__(self, "published_at", _utc_instant(self.published_at, "published_at"))
        object.__setattr__(self, "recorded_at", _utc_instant(self.recorded_at, "recorded_at"))
        object.__setattr__(self, "processed_at", _utc_instant(self.processed_at, "processed_at"))
        if self.specification_version is not None:
            object.__setattr__(self, "specification_version", SpecificationVersion(self.specification_version))
        if self.correlation_id is not None:
            object.__setattr__(self, "correlation_id", EventCorrelationId(self.correlation_id))
        if self.chain_id is not None:
            object.__setattr__(self, "chain_id", EventChainId(self.chain_id))
        if self.sequence_number is not None:
            object.__setattr__(self, "sequence_number", EventSequenceNumber(self.sequence_number))
        if self.supersedes_event_id is not None:
            object.__setattr__(self, "supersedes_event_id", LifecycleEventId(self.supersedes_event_id))
        object.__setattr__(self, "payload", _freeze_mapping(self.payload, "payload"))

    def to_lifecycle_event(self) -> LifecycleEvent:
        """Project into the canonical :class:`LifecycleEvent` record with source dependencies preserved."""
        return LifecycleEvent(
            event_id=self.event_id,
            instrument_id=self.instrument_id,
            event_type=self.event_type,
            status=self.status,
            scheduled_at=self.scheduled_at,
            effective_at=self.effective_at,
            occurred_at=self.occurred_at,
            published_at=self.published_at,
            recorded_at=self.recorded_at,
            processed_at=self.processed_at,
            rule_id=self.derivation_rule_id,
            specification_version=self.specification_version,
            dependencies=self.source_event_ids,
            supersedes_event_id=self.supersedes_event_id,
            metadata=self.metadata,
            payload=_common_payload(
                event_class=EventClass.DERIVED,
                correlation_id=self.correlation_id,
                chain_id=self.chain_id,
                sequence_number=self.sequence_number,
                extra={
                    "derivation_rule_id": self.derivation_rule_id,
                    "source_event_ids": tuple(str(s) for s in self.source_event_ids),
                },
                user_payload=self.payload,
            ),
        )


TypedLifecycleEvent = ScheduledEvent | ObservedEvent | DerivedEvent
