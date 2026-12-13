"""Immutable event corrections, retrospective amendments, and supersession chains.

Never mutates or overwrites original lifecycle events; corrections emit a new
event linked via ``supersedes_event_id`` while preserving full audit provenance
and distinct publication/recording/processing timestamps.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus
from ..types import LifecycleEvent, LifecycleEventId, _utc_instant

__all__ = (
    "EventCorrectionResult",
    "supersede_event",
    "get_correction_chain",
    "resolve_latest_event",
)


@dataclass(frozen=True, slots=True)
class EventCorrectionResult:
    """Immutable pair of superseded original event and its replacement event."""

    superseded_original: LifecycleEvent
    replacement_event: LifecycleEvent
    reason: str
    recorded_at: UTCTimestamp | None = None


def supersede_event(
    original: LifecycleEvent,
    *,
    new_event_id: LifecycleEventId | str,
    reason: str,
    scheduled_at: Any = ...,
    effective_at: Any = ...,
    occurred_at: Any = ...,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    processed_at: datetime | UTCTimestamp | None = None,
    status: LifecycleEventStatus | None = None,
    payload_updates: Mapping[str, object] | None = None,
) -> EventCorrectionResult:
    """Create a replacement event superseding ``original`` without mutating ``original``."""
    if not isinstance(original, LifecycleEvent):
        raise TypeError("original must be a LifecycleEvent")
    new_id = LifecycleEventId(new_event_id)
    if new_id == original.event_id:
        raise ValueError("Replacement event must have a distinct event_id")
    cleaned_reason = _text(reason, "reason")

    merged_payload = dict(original.payload)
    if payload_updates:
        merged_payload.update(payload_updates)
    merged_payload["correction_reason"] = cleaned_reason
    merged_payload["revision_number"] = int(merged_payload.get("revision_number", 0)) + 1

    replacement = replace(
        original,
        event_id=new_id,
        status=status if status is not None else original.status,
        scheduled_at=original.scheduled_at if scheduled_at is ... else scheduled_at,
        effective_at=original.effective_at if effective_at is ... else effective_at,
        occurred_at=original.occurred_at if occurred_at is ... else occurred_at,
        published_at=published_at if published_at is not None else original.published_at,
        recorded_at=recorded_at if recorded_at is not None else original.recorded_at,
        processed_at=processed_at if processed_at is not None else original.processed_at,
        supersedes_event_id=original.event_id,
        payload=merged_payload,
    )
    superseded_copy = replace(original, status=LifecycleEventStatus.SUPERSEDED)
    return EventCorrectionResult(
        superseded_original=superseded_copy,
        replacement_event=replacement,
        reason=cleaned_reason,
        recorded_at=_utc_instant(recorded_at, "recorded_at"),
    )


def get_correction_chain(
    events: Iterable[LifecycleEvent],
    event_id: LifecycleEventId | str,
) -> tuple[LifecycleEvent, ...]:
    """Return the full ordered supersession chain from oldest original to latest replacement."""
    by_id = {e.event_id: e for e in events}
    target = LifecycleEventId(event_id)
    if target not in by_id:
        raise KeyError(f"Event {target!r} not found")

    # Walk backwards to root
    root = by_id[target]
    visited = {root.event_id}
    while root.supersedes_event_id is not None and root.supersedes_event_id in by_id:
        prev_id = root.supersedes_event_id
        if prev_id in visited:
            raise ValueError(f"Circular supersession chain detected involving {prev_id!r}")
        visited.add(prev_id)
        root = by_id[prev_id]

    # Walk forward from root
    replaced_by: dict[LifecycleEventId, list[LifecycleEvent]] = {}
    for ev in by_id.values():
        if ev.supersedes_event_id is not None:
            replaced_by.setdefault(ev.supersedes_event_id, []).append(ev)

    chain: list[LifecycleEvent] = [root]
    seen_forward = {root.event_id}
    cursor = root.event_id
    while cursor in replaced_by:
        next_candidates = sorted(replaced_by[cursor], key=lambda e: str(e.event_id))
        nxt = next_candidates[-1]
        if nxt.event_id in seen_forward:
            raise ValueError(f"Circular supersession chain detected involving {nxt.event_id!r}")
        seen_forward.add(nxt.event_id)
        chain.append(nxt)
        cursor = nxt.event_id
    return tuple(chain)


def resolve_latest_event(
    events: Iterable[LifecycleEvent],
    event_id: LifecycleEventId | str,
) -> LifecycleEvent:
    """Return the latest active replacement in the supersession chain of ``event_id``."""
    return get_correction_chain(events, event_id)[-1]
