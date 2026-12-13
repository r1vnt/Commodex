"""Deterministic content hashes over lifecycle records and immutable audit evidence."""

from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import timedelta
from enum import Enum

from ....core.conventions.serialisation import fingerprint
from ..amendments.types import LifecycleVersion
from ..types import LifecycleEvent
from .point_in_time import PointInTime, reached


def _canonical(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, timedelta):
        return {"duration": (value.days, value.seconds, value.microseconds)}
    if is_dataclass(value):
        # Every previous version is already a separate log entry.
        return {"model": type(value).__qualname__,
                "fields": {f.name: _canonical(getattr(value, f.name)) for f in fields(value)
                           if not (isinstance(value, LifecycleVersion) and f.name == "previous")}}
    if isinstance(value, Mapping):
        return {str(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return tuple(_canonical(item) for item in value)
    if isinstance(value, frozenset):
        return tuple(sorted((_canonical(item) for item in value), key=fingerprint))
    return value


def lifecycle_fingerprint(value) -> str:
    """Core's canonical SHA-256 digest, with no host clock or object identity."""
    return fingerprint(_canonical(value))


def event_trail(history, point: PointInTime):
    """Return original and superseding event evidence in append order."""
    visible = {}
    for entry in history.entries:
        event = entry.value
        if not isinstance(event, LifecycleEvent) or not reached(entry.known_at, point.known_at):
            continue
        if not event.is_known_at(point.known_at) or not reached(event.occurred_at, point.known_at):
            continue
        if event.supersedes_event_id and event.supersedes_event_id not in visible:
            continue
        visible[event.event_id] = event
    return tuple(visible.values())
