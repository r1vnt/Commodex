"""Composable event filtering and grouping queries (Section 23)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ..enums import LifecycleEventCategory, LifecycleEventStatus, LifecycleEventType
from ..types import LifecycleEvent, TemporalPoint, _temporal_point
from .events import (
    LifecycleEventSource,
    _compare_points,
    event_reference_point,
    extract_events,
)

__all__ = (
    "EventFilterCriteria",
    "filter_events",
    "group_events_by_type",
    "group_events_by_category",
    "group_events_by_status",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EventFilterCriteria:
    """Declarative filter criteria over lifecycle event collections."""

    event_types: tuple[LifecycleEventType, ...] = ()
    categories: tuple[LifecycleEventCategory, ...] = ()
    statuses: tuple[LifecycleEventStatus, ...] = ()
    start_at: TemporalPoint | None = None
    end_at: TemporalPoint | None = None
    calendar_ids: tuple[str, ...] = ()
    instrument_ids: tuple[str, ...] = ()
    only_active: bool = False
    only_with_deadlines: bool = False
    predicate: Callable[[LifecycleEvent], bool] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "event_types", tuple(LifecycleEventType(t) for t in self.event_types)
        )
        object.__setattr__(
            self, "categories", tuple(LifecycleEventCategory(c) for c in self.categories)
        )
        object.__setattr__(
            self, "statuses", tuple(LifecycleEventStatus(s) for s in self.statuses)
        )
        object.__setattr__(self, "start_at", _temporal_point(self.start_at, "start_at"))
        object.__setattr__(self, "end_at", _temporal_point(self.end_at, "end_at"))
        object.__setattr__(self, "calendar_ids", tuple(self.calendar_ids))
        object.__setattr__(self, "instrument_ids", tuple(str(i) for i in self.instrument_ids))


def filter_events(
    source: LifecycleEventSource,
    criteria: EventFilterCriteria | None = None,
    *,
    event_types: Iterable[LifecycleEventType | str] = (),
    categories: Iterable[LifecycleEventCategory | str] = (),
    statuses: Iterable[LifecycleEventStatus | str] = (),
    start_at: date | datetime | UTCTimestamp | None = None,
    end_at: date | datetime | UTCTimestamp | None = None,
    only_active: bool = False,
    only_with_deadlines: bool = False,
    predicate: Callable[[LifecycleEvent], bool] | None = None,
) -> tuple[LifecycleEvent, ...]:
    """Filter lifecycle events by structured :class:`EventFilterCriteria` or keyword filters."""
    crit = criteria or EventFilterCriteria(
        event_types=tuple(LifecycleEventType(t) for t in event_types),
        categories=tuple(LifecycleEventCategory(c) for c in categories),
        statuses=tuple(LifecycleEventStatus(s) for s in statuses),
        start_at=start_at,  # type: ignore[arg-type]
        end_at=end_at,  # type: ignore[arg-type]
        only_active=only_active,
        only_with_deadlines=only_with_deadlines,
        predicate=predicate,
    )
    allowed_types = {t.value for t in crit.event_types}
    allowed_cats = set(crit.categories)
    allowed_statuses = {s.value for s in crit.statuses}
    allowed_cals = set(crit.calendar_ids)
    allowed_insts = set(crit.instrument_ids)

    out: list[LifecycleEvent] = []
    for ev in extract_events(source):
        if allowed_types and str(ev.event_type) not in allowed_types:
            continue
        if allowed_cats:
            try:
                if LifecycleEventType(ev.event_type).category not in allowed_cats:
                    continue
            except ValueError:
                continue
        if allowed_statuses and str(ev.status) not in allowed_statuses:
            continue
        if crit.only_active:
            try:
                if not LifecycleEventStatus(ev.status).is_active:
                    continue
            except ValueError:
                pass
        if crit.only_with_deadlines and ev.deadline is None:
            continue
        if allowed_cals and ev.calendar_id not in allowed_cals:
            continue
        if allowed_insts and str(ev.instrument_id) not in allowed_insts:
            continue
        if crit.start_at is not None or crit.end_at is not None:
            pt = event_reference_point(ev, prefer_occurred=True)
            if pt is None:
                continue
            if crit.start_at is not None and _compare_points(pt, crit.start_at) < 0:
                continue
            if crit.end_at is not None and _compare_points(pt, crit.end_at) > 0:
                continue
        if crit.predicate is not None and not crit.predicate(ev):
            continue
        out.append(ev)
    return tuple(out)


def group_events_by_type(
    source: LifecycleEventSource,
) -> dict[LifecycleEventType, tuple[LifecycleEvent, ...]]:
    """Group lifecycle events by :class:`LifecycleEventType`."""
    buckets: dict[LifecycleEventType, list[LifecycleEvent]] = {}
    for ev in extract_events(source):
        try:
            et = LifecycleEventType(ev.event_type)
        except ValueError:
            continue
        buckets.setdefault(et, []).append(ev)
    return {k: tuple(v) for k, v in buckets.items()}


def group_events_by_category(
    source: LifecycleEventSource,
) -> dict[LifecycleEventCategory, tuple[LifecycleEvent, ...]]:
    """Group lifecycle events by :class:`LifecycleEventCategory`."""
    buckets: dict[LifecycleEventCategory, list[LifecycleEvent]] = {}
    for ev in extract_events(source):
        try:
            cat = LifecycleEventType(ev.event_type).category
        except ValueError:
            continue
        buckets.setdefault(cat, []).append(ev)
    return {k: tuple(v) for k, v in buckets.items()}


def group_events_by_status(
    source: LifecycleEventSource,
) -> dict[LifecycleEventStatus, tuple[LifecycleEvent, ...]]:
    """Group lifecycle events by :class:`LifecycleEventStatus`."""
    buckets: dict[LifecycleEventStatus, list[LifecycleEvent]] = {}
    for ev in extract_events(source):
        try:
            st = LifecycleEventStatus(ev.status)
        except ValueError:
            continue
        buckets.setdefault(st, []).append(ev)
    return {k: tuple(v) for k, v in buckets.items()}
