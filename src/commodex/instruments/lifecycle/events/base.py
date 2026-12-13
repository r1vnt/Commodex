"""Common event classification predicates and occurrence guards."""

from __future__ import annotations

from ..enums import LifecycleEventStatus
from ..types import LifecycleEvent
from .status import is_occurrence_confirmed
from .types import DerivedEvent, EventClass, ObservedEvent, ScheduledEvent, TypedLifecycleEvent

__all__ = (
    "get_event_class",
    "is_scheduled_event",
    "is_observed_event",
    "is_derived_event",
    "has_event_occurred",
    "assert_event_occurred",
    "to_canonical_event",
)


def get_event_class(event: LifecycleEvent | TypedLifecycleEvent) -> EventClass:
    """Determine whether ``event`` is a Scheduled, Observed, or Derived event."""
    if isinstance(event, ScheduledEvent):
        return EventClass.SCHEDULED
    if isinstance(event, ObservedEvent):
        return EventClass.OBSERVED
    if isinstance(event, DerivedEvent):
        return EventClass.DERIVED
    if not isinstance(event, LifecycleEvent):
        raise TypeError(f"Expected LifecycleEvent or typed event, got {type(event).__name__}")
    raw = event.payload.get("event_class")
    if isinstance(raw, str):
        try:
            return EventClass(raw)
        except ValueError:
            pass
    if event.occurred_at is not None and is_occurrence_confirmed(event.status):
        return EventClass.OBSERVED
    if event.payload.get("derivation_rule_id") is not None:
        return EventClass.DERIVED
    return EventClass.SCHEDULED


def is_scheduled_event(event: LifecycleEvent | TypedLifecycleEvent) -> bool:
    return get_event_class(event) is EventClass.SCHEDULED


def is_observed_event(event: LifecycleEvent | TypedLifecycleEvent) -> bool:
    return get_event_class(event) is EventClass.OBSERVED


def is_derived_event(event: LifecycleEvent | TypedLifecycleEvent) -> bool:
    return get_event_class(event) is EventClass.DERIVED


def has_event_occurred(event: LifecycleEvent | TypedLifecycleEvent) -> bool:
    """Return True ONLY when real-world occurrence is confirmed (never for a bare scheduled milestone)."""
    if isinstance(event, ScheduledEvent):
        return False
    canonical = to_canonical_event(event)
    if canonical.occurred_at is None:
        return False
    return is_occurrence_confirmed(canonical.status)


def assert_event_occurred(event: LifecycleEvent | TypedLifecycleEvent) -> None:
    """Raise ValueError if ``event`` has not been confirmed as occurred."""
    if not has_event_occurred(event):
        ev = to_canonical_event(event)
        raise ValueError(
            f"Event {ev.event_id!r} ({ev.event_type}) has status {ev.status!r} and is NOT confirmed as occurred; "
            "reaching a scheduled date does not constitute real-world occurrence."
        )


def to_canonical_event(event: LifecycleEvent | TypedLifecycleEvent) -> LifecycleEvent:
    """Convert a typed Scheduled/Observed/Derived event into a canonical :class:`LifecycleEvent`."""
    if isinstance(event, LifecycleEvent):
        return event
    if isinstance(event, (ScheduledEvent, ObservedEvent, DerivedEvent)):
        return event.to_lifecycle_event()
    raise TypeError(f"Expected LifecycleEvent or typed event, got {type(event).__name__}")
