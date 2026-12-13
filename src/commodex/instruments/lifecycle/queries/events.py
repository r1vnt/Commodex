"""Event retrieval and range queries over instrument lifecycles and schedules (Section 23)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from typing import TypeAlias

from ....core.calendar.types import UTCTimestamp
from ..base import BaseLifecycle
from ..enums import LifecycleEventCategory, LifecycleEventStatus, LifecycleEventType
from ..types import (
    LifecycleEvent,
    LifecycleEventId,
    LifecycleSchedule,
    TemporalPoint,
    _temporal_point,
)

__all__ = (
    "LifecycleEventSource",
    "extract_events",
    "event_reference_point",
    "get_all_events",
    "get_event_by_id",
    "get_events_by_type",
    "get_events_by_category",
    "get_events_by_status",
    "get_events_in_range",
    "get_earliest_event",
    "get_latest_event",
)

LifecycleEventSource: TypeAlias = BaseLifecycle | LifecycleSchedule | Iterable[LifecycleEvent]


def extract_events(source: LifecycleEventSource) -> tuple[LifecycleEvent, ...]:
    """Normalise a :class:`BaseLifecycle`, :class:`LifecycleSchedule`, or event iterable into a tuple."""
    if isinstance(source, BaseLifecycle):
        return source.get_events()
    if isinstance(source, LifecycleSchedule):
        return source.events
    events = tuple(source)
    for ev in events:
        if not isinstance(ev, LifecycleEvent):
            raise TypeError(f"Expected LifecycleEvent instances, got {type(ev).__name__}")
    return events


def event_reference_point(
    event: LifecycleEvent,
    *,
    prefer_occurred: bool = True,
) -> TemporalPoint | None:
    """Return the primary temporal point of ``event`` preserving date-only vs. timestamp precision."""
    if prefer_occurred:
        return event.occurred_at or event.effective_at or event.scheduled_at
    return event.scheduled_at or event.effective_at or event.occurred_at


def _to_comparable_day(pt: TemporalPoint) -> date:
    return pt if type(pt) is date else pt.value.date()


def _compare_points(a: TemporalPoint, b: TemporalPoint) -> int:
    if type(a) is type(b):
        return -1 if a < b else (1 if a > b else 0)
    da, db = _to_comparable_day(a), _to_comparable_day(b)
    return -1 if da < db else (1 if da > db else 0)


def get_all_events(source: LifecycleEventSource) -> tuple[LifecycleEvent, ...]:
    """Return all lifecycle events from ``source``."""
    return extract_events(source)


def get_event_by_id(
    source: LifecycleEventSource,
    event_id: LifecycleEventId | str,
) -> LifecycleEvent | None:
    """Look up a single lifecycle event by its identifier."""
    target = LifecycleEventId(event_id)
    for ev in extract_events(source):
        if ev.event_id == target:
            return ev
    return None


def get_events_by_type(
    source: LifecycleEventSource,
    event_type: LifecycleEventType | str,
) -> tuple[LifecycleEvent, ...]:
    """Return all events matching ``event_type``."""
    target = LifecycleEventType(event_type)
    return tuple(
        ev
        for ev in extract_events(source)
        if ev.event_type == target or str(ev.event_type) == target.value
    )


def get_events_by_category(
    source: LifecycleEventSource,
    category: LifecycleEventCategory | str,
) -> tuple[LifecycleEvent, ...]:
    """Return all events belonging to ``category``."""
    target = LifecycleEventCategory(category)
    out: list[LifecycleEvent] = []
    for ev in extract_events(source):
        try:
            et = LifecycleEventType(ev.event_type)
        except ValueError:
            continue
        if et.category is target:
            out.append(ev)
    return tuple(out)


def get_events_by_status(
    source: LifecycleEventSource,
    status: LifecycleEventStatus | str,
) -> tuple[LifecycleEvent, ...]:
    """Return all events currently in ``status``."""
    target = LifecycleEventStatus(status)
    return tuple(
        ev
        for ev in extract_events(source)
        if ev.status == target or str(ev.status) == target.value
    )


def get_events_in_range(
    source: LifecycleEventSource,
    start: date | datetime | UTCTimestamp,
    end: date | datetime | UTCTimestamp,
    *,
    include_boundaries: bool = True,
    prefer_occurred: bool = True,
) -> tuple[LifecycleEvent, ...]:
    """Return events whose reference timestamp/date falls within ``[start, end]`` (or ``(start, end)``)."""
    st = _temporal_point(start, "start")
    en = _temporal_point(end, "end")
    assert st is not None and en is not None
    if _compare_points(st, en) > 0:
        raise ValueError("start cannot follow end")

    out: list[LifecycleEvent] = []
    for ev in extract_events(source):
        pt = event_reference_point(ev, prefer_occurred=prefer_occurred)
        if pt is None:
            continue
        c_start = _compare_points(pt, st)
        c_end = _compare_points(pt, en)
        if include_boundaries:
            if c_start >= 0 and c_end <= 0:
                out.append(ev)
        else:
            if c_start > 0 and c_end < 0:
                out.append(ev)
    return tuple(out)


def get_earliest_event(
    source: LifecycleEventSource,
    *,
    event_type: LifecycleEventType | str | None = None,
    prefer_occurred: bool = True,
) -> LifecycleEvent | None:
    """Return the chronologically earliest event (optionally filtered by ``event_type``)."""
    events = (
        get_events_by_type(source, event_type)
        if event_type is not None
        else extract_events(source)
    )
    dated = [
        (pt, ev)
        for ev in events
        if (pt := event_reference_point(ev, prefer_occurred=prefer_occurred)) is not None
    ]
    if not dated:
        return events[0] if events else None
    best_pt, best_ev = dated[0]
    for pt, ev in dated[1:]:
        if _compare_points(pt, best_pt) < 0:
            best_pt, best_ev = pt, ev
    return best_ev


def get_latest_event(
    source: LifecycleEventSource,
    *,
    event_type: LifecycleEventType | str | None = None,
    prefer_occurred: bool = True,
) -> LifecycleEvent | None:
    """Return the chronologically latest event (optionally filtered by ``event_type``)."""
    events = (
        get_events_by_type(source, event_type)
        if event_type is not None
        else extract_events(source)
    )
    dated = [
        (pt, ev)
        for ev in events
        if (pt := event_reference_point(ev, prefer_occurred=prefer_occurred)) is not None
    ]
    if not dated:
        return events[-1] if events else None
    best_pt, best_ev = dated[0]
    for pt, ev in dated[1:]:
        if _compare_points(pt, best_pt) > 0:
            best_pt, best_ev = pt, ev
    return best_ev
