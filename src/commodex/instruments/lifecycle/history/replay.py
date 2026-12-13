"""Replay only applicable events visible at the requested knowledge time."""

from dataclasses import replace

from ..events.base import get_event_class
from ..events.types import EventClass
from ..state import derive_state
from .audit_trail import event_trail
from .point_in_time import PointInTime, reached
from .revisions import schedule_versions


def active_events(history, point, schedule):
    events = {}
    if schedule:
        events.update((e.event_id, e) for e in schedule.events)
    for event in event_trail(history, point):
        if event.event_id in events and events[event.event_id] != event:
            if get_event_class(events[event.event_id]) != EventClass.SCHEDULED:
                raise ValueError("Conflicting schedule and event evidence")
        events[event.event_id] = event
    active = {}
    roots = {}
    for event in events.values():
        root = roots.get(event.supersedes_event_id, event.event_id)
        roots[event.event_id] = root
        if not reached(event.effective_at, point.effective_at):
            continue
        if get_event_class(event) != EventClass.SCHEDULED and not point.visible(event):
            continue
        active[root] = event
    return tuple(active.values())


def replay_events(history, effective_at, *, known_at=None):
    point = PointInTime(effective_at, known_at)
    versions = schedule_versions(history, point)
    return active_events(history, point, versions[-1].schedule if versions else None)


def project_state(history, events):
    # The visible replacement occupies its predecessor's position. Removing the
    # already resolved link only in this projection keeps the audit trail intact.
    projected = (replace(e, supersedes_event_id=None) if e.supersedes_event_id else e
                 for e in events if e.occurred_at is not None or e.effective_at is not None)
    return derive_state(history.initial, projected)


def get_state_as_of(history, effective_at, *, known_at=None):
    return history.snapshot(effective_at, known_at=known_at).state
