"""Factory constructors for Scheduled, Observed, Derived, and definition-based lifecycle events."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion
from ..enums import LifecycleEventStatus, LifecycleEventType, LifecycleTriggerType
from ..types import (
    LifecycleCondition,
    LifecycleDeadline,
    LifecycleEvent,
    LifecycleEventId,
    LifecycleMetadata,
    LifecycleWindow,
    TemporalPoint,
)
from .definitions import get_event_definition
from .identifiers import EventChainId, EventCorrelationId, make_event_id
from .types import DerivedEvent, EventClass, ObservedEvent, ScheduledEvent

__all__ = (
    "create_scheduled_event",
    "create_observed_event",
    "create_derived_event",
    "create_event_from_definition",
)


def create_scheduled_event(
    *,
    instrument_id: InstrumentId | str,
    event_type: LifecycleEventType | str,
    scheduled_at: TemporalPoint | datetime,
    event_id: LifecycleEventId | str | None = None,
    status: LifecycleEventStatus = LifecycleEventStatus.SCHEDULED,
    effective_at: TemporalPoint | datetime | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    processed_at: datetime | UTCTimestamp | None = None,
    trigger_type: LifecycleTriggerType | None = None,
    calendar_id: str | None = None,
    rule_id: str | None = None,
    specification_version: SpecificationVersion | str | None = None,
    dependencies: tuple[LifecycleEventId | str, ...] = (),
    conditions: tuple[LifecycleCondition, ...] = (),
    window: LifecycleWindow | None = None,
    deadline: LifecycleDeadline | None = None,
    correlation_id: EventCorrelationId | str | None = None,
    chain_id: EventChainId | str | None = None,
    sequence_number: int | None = None,
    metadata: LifecycleMetadata | None = None,
    payload: Mapping[str, object] | None = None,
) -> ScheduledEvent:
    """Create a validated :class:`ScheduledEvent` (never marked as occurred)."""
    ev_type = LifecycleEventType(event_type)
    defn = get_event_definition(ev_type)
    eid = (
        LifecycleEventId(event_id)
        if event_id is not None
        else make_event_id(instrument_id, ev_type, discriminator=scheduled_at.isoformat())
    )
    return ScheduledEvent(
        event_id=eid,
        instrument_id=InstrumentId(instrument_id),
        event_type=ev_type,
        scheduled_at=scheduled_at,  # type: ignore[arg-type]
        status=status,
        effective_at=effective_at,  # type: ignore[arg-type]
        published_at=published_at,  # type: ignore[arg-type]
        recorded_at=recorded_at,  # type: ignore[arg-type]
        processed_at=processed_at,  # type: ignore[arg-type]
        trigger_type=trigger_type or defn.default_trigger,
        calendar_id=calendar_id,
        rule_id=rule_id,
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        dependencies=tuple(LifecycleEventId(d) for d in dependencies),
        conditions=conditions,
        window=window,
        deadline=deadline,
        correlation_id=EventCorrelationId(correlation_id) if correlation_id else None,
        chain_id=EventChainId(chain_id) if chain_id else None,
        sequence_number=sequence_number,
        metadata=metadata,
        payload=dict(payload or {}),
    )


def create_observed_event(
    *,
    instrument_id: InstrumentId | str,
    event_type: LifecycleEventType | str,
    occurred_at: TemporalPoint | datetime,
    source_id: str,
    event_id: LifecycleEventId | str | None = None,
    status: LifecycleEventStatus = LifecycleEventStatus.OCCURRED,
    scheduled_event_id: LifecycleEventId | str | None = None,
    effective_at: TemporalPoint | datetime | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    processed_at: datetime | UTCTimestamp | None = None,
    confirmed_by: str | None = None,
    evidence_reference: str | None = None,
    specification_version: SpecificationVersion | str | None = None,
    dependencies: tuple[LifecycleEventId | str, ...] = (),
    correlation_id: EventCorrelationId | str | None = None,
    chain_id: EventChainId | str | None = None,
    sequence_number: int | None = None,
    metadata: LifecycleMetadata | None = None,
    payload: Mapping[str, object] | None = None,
) -> ObservedEvent:
    """Create a validated :class:`ObservedEvent` confirming a real-world occurrence."""
    ev_type = LifecycleEventType(event_type)
    eid = (
        LifecycleEventId(event_id)
        if event_id is not None
        else make_event_id(instrument_id, ev_type, discriminator=f"OBS:{occurred_at.isoformat()}")
    )
    return ObservedEvent(
        event_id=eid,
        instrument_id=InstrumentId(instrument_id),
        event_type=ev_type,
        occurred_at=occurred_at,  # type: ignore[arg-type]
        source_id=source_id,
        status=status,
        scheduled_event_id=LifecycleEventId(scheduled_event_id) if scheduled_event_id else None,
        effective_at=effective_at,  # type: ignore[arg-type]
        published_at=published_at,  # type: ignore[arg-type]
        recorded_at=recorded_at,  # type: ignore[arg-type]
        processed_at=processed_at,  # type: ignore[arg-type]
        confirmed_by=confirmed_by,
        evidence_reference=evidence_reference,
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        dependencies=tuple(LifecycleEventId(d) for d in dependencies),
        correlation_id=EventCorrelationId(correlation_id) if correlation_id else None,
        chain_id=EventChainId(chain_id) if chain_id else None,
        sequence_number=sequence_number,
        metadata=metadata,
        payload=dict(payload or {}),
    )


def create_derived_event(
    *,
    instrument_id: InstrumentId | str,
    event_type: LifecycleEventType | str,
    source_event_ids: tuple[LifecycleEventId | str, ...],
    derivation_rule_id: str,
    event_id: LifecycleEventId | str | None = None,
    status: LifecycleEventStatus = LifecycleEventStatus.PENDING,
    scheduled_at: TemporalPoint | datetime | None = None,
    effective_at: TemporalPoint | datetime | None = None,
    occurred_at: TemporalPoint | datetime | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    processed_at: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    correlation_id: EventCorrelationId | str | None = None,
    chain_id: EventChainId | str | None = None,
    sequence_number: int | None = None,
    metadata: LifecycleMetadata | None = None,
    payload: Mapping[str, object] | None = None,
) -> DerivedEvent:
    """Create a validated :class:`DerivedEvent` originating from prerequisite event(s)."""
    ev_type = LifecycleEventType(event_type)
    src_tuple = tuple(LifecycleEventId(s) for s in source_event_ids)
    eid = (
        LifecycleEventId(event_id)
        if event_id is not None
        else make_event_id(
            instrument_id,
            ev_type,
            discriminator=f"DER:{derivation_rule_id}:{len(src_tuple)}",
        )
    )
    return DerivedEvent(
        event_id=eid,
        instrument_id=InstrumentId(instrument_id),
        event_type=ev_type,
        source_event_ids=src_tuple,
        derivation_rule_id=derivation_rule_id,
        status=status,
        scheduled_at=scheduled_at,  # type: ignore[arg-type]
        effective_at=effective_at,  # type: ignore[arg-type]
        occurred_at=occurred_at,  # type: ignore[arg-type]
        published_at=published_at,  # type: ignore[arg-type]
        recorded_at=recorded_at,  # type: ignore[arg-type]
        processed_at=processed_at,  # type: ignore[arg-type]
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        correlation_id=EventCorrelationId(correlation_id) if correlation_id else None,
        chain_id=EventChainId(chain_id) if chain_id else None,
        sequence_number=sequence_number,
        metadata=metadata,
        payload=dict(payload or {}),
    )


def create_event_from_definition(
    event_type: LifecycleEventType | str,
    *,
    instrument_id: InstrumentId | str,
    event_class: EventClass | None = None,
    **kwargs: Any,
) -> LifecycleEvent:
    """Construct a canonical :class:`LifecycleEvent` using defaults from :func:`get_event_definition`."""
    defn = get_event_definition(event_type)
    cls = event_class or defn.default_class
    if cls is EventClass.SCHEDULED:
        return create_scheduled_event(instrument_id=instrument_id, event_type=defn.event_type, **kwargs).to_lifecycle_event()
    if cls is EventClass.OBSERVED:
        return create_observed_event(instrument_id=instrument_id, event_type=defn.event_type, **kwargs).to_lifecycle_event()
    return create_derived_event(instrument_id=instrument_id, event_type=defn.event_type, **kwargs).to_lifecycle_event()
