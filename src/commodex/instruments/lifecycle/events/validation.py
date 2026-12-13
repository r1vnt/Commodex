"""Validation for individual and collections of lifecycle events."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ..types import LifecycleEvent, LifecycleEventId
from .base import get_event_class, to_canonical_event
from .dependencies import DependencyGraph, detect_dependency_cycles
from .status import OCCURRED_STATUSES
from .types import EventClass, TypedLifecycleEvent

__all__ = (
    "EventValidationIssue",
    "EventValidationResult",
    "validate_event",
    "validate_events",
)


@dataclass(frozen=True, slots=True)
class EventValidationIssue:
    """Single validation diagnostic for a lifecycle event or event collection."""

    code: str
    message: str
    event_id: LifecycleEventId | None = None
    field: str = ""


@dataclass(frozen=True, slots=True)
class EventValidationResult:
    """Aggregate event validation outcome."""

    issues: tuple[EventValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not self.issues

    def raise_if_invalid(self) -> None:
        if self.issues:
            summary = "; ".join(f"[{i.code}] {i.message}" for i in self.issues)
            raise ValueError(f"Lifecycle event validation failed: {summary}")


def validate_event(
    event: LifecycleEvent | TypedLifecycleEvent,
) -> EventValidationResult:
    """Validate structural, temporal, and event-class invariants on one event."""
    ev = to_canonical_event(event)
    ev_class = get_event_class(ev)
    issues: list[EventValidationIssue] = []

    if ev_class is EventClass.SCHEDULED:
        if ev.scheduled_at is None:
            issues.append(
                EventValidationIssue(
                    code="LC_EVT_MISSING_SCHEDULED_AT",
                    message="Scheduled event must carry scheduled_at",
                    event_id=ev.event_id,
                    field="scheduled_at",
                )
            )
        if ev.status in OCCURRED_STATUSES:
            issues.append(
                EventValidationIssue(
                    code="LC_EVT_SCHEDULED_MARKED_OCCURRED",
                    message="Scheduled event cannot be marked occurred/completed without an observed event",
                    event_id=ev.event_id,
                    field="status",
                )
            )

    if ev_class is EventClass.OBSERVED:
        if ev.occurred_at is None:
            issues.append(
                EventValidationIssue(
                    code="LC_EVT_MISSING_OCCURRED_AT",
                    message="Observed event must carry occurred_at",
                    event_id=ev.event_id,
                    field="occurred_at",
                )
            )
        if not ev.payload.get("source_id"):
            issues.append(
                EventValidationIssue(
                    code="LC_EVT_MISSING_SOURCE",
                    message="Observed event must identify its confirming source_id",
                    event_id=ev.event_id,
                    field="payload.source_id",
                )
            )

    if ev_class is EventClass.DERIVED:
        if not ev.dependencies and not ev.payload.get("source_event_ids"):
            issues.append(
                EventValidationIssue(
                    code="LC_EVT_MISSING_DERIVATION_SOURCES",
                    message="Derived event must reference at least one originating source event",
                    event_id=ev.event_id,
                    field="dependencies",
                )
            )

    if ev.window is not None and ev.primary_time is not None:
        try:
            if not ev.window.contains(ev.primary_time):
                issues.append(
                    EventValidationIssue(
                        code="LC_EVT_OUTSIDE_WINDOW",
                        message=f"Event primary time {ev.primary_time!r} lies outside permitted window {ev.window.window_id!r}",
                        event_id=ev.event_id,
                        field="window",
                    )
                )
        except TypeError as exc:
            issues.append(
                EventValidationIssue(
                    code="LC_EVT_PRECISION_MISMATCH",
                    message=str(exc),
                    event_id=ev.event_id,
                    field="window",
                )
            )

    return EventValidationResult(issues=tuple(issues))


def validate_events(
    events: Iterable[LifecycleEvent | TypedLifecycleEvent],
    *,
    graph: DependencyGraph | None = None,
) -> EventValidationResult:
    """Validate a collection of events including uniqueness, individual invariants, and DAG acyclicity."""
    canonical = tuple(to_canonical_event(e) for e in events)
    issues: list[EventValidationIssue] = []
    seen: set[LifecycleEventId] = set()
    for ev in canonical:
        if ev.event_id in seen:
            issues.append(
                EventValidationIssue(
                    code="LC_EVT_DUPLICATE_ID",
                    message=f"Duplicate lifecycle event_id {ev.event_id!r}",
                    event_id=ev.event_id,
                    field="event_id",
                )
            )
        seen.add(ev.event_id)
        issues.extend(validate_event(ev).issues)

    dep_graph = graph if graph is not None else DependencyGraph.from_events(canonical)
    cycles = detect_dependency_cycles(dep_graph)
    for cyc in cycles:
        issues.append(
            EventValidationIssue(
                code="LC_EVT_DEPENDENCY_CYCLE",
                message=f"Circular dependency detected: {' -> '.join(str(x) for x in cyc)}",
                event_id=cyc[0],
                field="dependencies",
            )
        )
    return EventValidationResult(issues=tuple(issues))
