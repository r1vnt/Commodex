"""Validate append-only identities, schedule lineage and obligation evidence."""

from dataclasses import replace

from ..amendments.types import LifecycleVersion
from ..obligations.types import ObligationState
from ..state import InstrumentState
from ..types import LifecycleEvent
from .event_log import HistoryEntry
from .point_in_time import reached


def validate_history(history):
    if not isinstance(history.initial, InstrumentState):
        raise TypeError("Expected InstrumentState")
    events, superseded, versions = {}, set(), set()
    previous = None
    obligations = {}
    last_balance_time = None
    for entry in history.entries:
        if not isinstance(entry, HistoryEntry):
            raise TypeError("Expected immutable history entries")
        item = entry.value
        if not isinstance(item, (LifecycleEvent, LifecycleVersion, ObligationState)):
            raise TypeError("Unsupported lifecycle history record")
        subject = item.schedule if isinstance(item, LifecycleVersion) else item
        if subject.instrument_id != history.initial.instrument_id:
            raise ValueError("History contains another instrument")
        if isinstance(item, LifecycleEvent):
            if item.event_id in events:
                raise ValueError("Duplicate event ID. Use a distinct correction ID")
            prior = item.supersedes_event_id
            if prior:
                if prior not in events or prior in superseded:
                    raise ValueError("Correction must reference the latest existing event")
                if not reached(events[prior], entry.known_at):
                    raise ValueError("Correction predates its predecessor")
                superseded.add(prior)
            events[item.event_id] = entry.known_at
        elif isinstance(item, LifecycleVersion):
            if subject.lifecycle_id != history.lifecycle_id:
                raise ValueError("Schedule belongs to another lifecycle")
            if item.version in versions or item.previous != previous:
                raise ValueError("Expected the next schedule version in the original chain")
            if previous is None and item.revision is not None:
                raise ValueError("Append the original schedule first")
            versions.add(item.version)
            previous = item
        else:
            if not reached(last_balance_time, entry.known_at):
                raise ValueError("Obligation records must be appended in knowledge order")
            current = {link.obligation_id: link for link in item}
            for key, old in obligations.items():
                new = current.get(key)
                if new is None or replace(new, actions=new.actions[:len(old.actions)]) != old:
                    raise ValueError("Existing obligation evidence cannot be removed or overwritten")
            obligations = current
            last_balance_time = entry.known_at
