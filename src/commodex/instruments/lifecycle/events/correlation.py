"""Correlation between scheduled, observed, and derived lifecycle events."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from ..types import LifecycleEvent, LifecycleEventId
from .base import get_event_class, to_canonical_event
from .identifiers import EventCorrelationId
from .types import EventClass, TypedLifecycleEvent

__all__ = (
    "CorrelationKind",
    "EventCorrelationLink",
    "CorrelationIndex",
    "correlate_scheduled_and_observed",
    "find_correlated_events",
    "find_unmatched_scheduled_events",
)


class CorrelationKind(StrEnum):
    """Relationship between two correlated lifecycle events."""

    SCHEDULED_TO_OBSERVED = "scheduled_to_observed"
    SOURCE_TO_DERIVED = "source_to_derived"
    PARENT_TO_CHILD = "parent_to_child"
    CROSS_LEG = "cross_leg"
    SUPERSEDES = "supersedes"


@dataclass(frozen=True, slots=True)
class EventCorrelationLink:
    """Directed correlation link between two lifecycle events."""

    correlation_id: EventCorrelationId
    left_event_id: LifecycleEventId
    right_event_id: LifecycleEventId
    kind: CorrelationKind

    def __post_init__(self) -> None:
        object.__setattr__(self, "correlation_id", EventCorrelationId(self.correlation_id))
        left = LifecycleEventId(self.left_event_id)
        right = LifecycleEventId(self.right_event_id)
        if left == right:
            raise ValueError(f"Event {left!r} cannot correlate with itself")
        object.__setattr__(self, "left_event_id", left)
        object.__setattr__(self, "right_event_id", right)
        object.__setattr__(self, "kind", CorrelationKind(self.kind))


@dataclass(frozen=True, slots=True)
class CorrelationIndex:
    """Immutable index of correlated lifecycle events."""

    links: tuple[EventCorrelationLink, ...] = ()

    def __post_init__(self) -> None:
        ordered = tuple(
            sorted(
                self.links,
                key=lambda x: (str(x.correlation_id), str(x.left_event_id), str(x.right_event_id), x.kind.value),
            )
        )
        object.__setattr__(self, "links", ordered)

    def with_link(self, link: EventCorrelationLink) -> CorrelationIndex:
        return CorrelationIndex((*self.links, link))

    def links_for(self, event_id: LifecycleEventId | str) -> tuple[EventCorrelationLink, ...]:
        target = LifecycleEventId(event_id)
        return tuple(lk for lk in self.links if lk.left_event_id == target or lk.right_event_id == target)


def correlate_scheduled_and_observed(
    events: Iterable[LifecycleEvent | TypedLifecycleEvent],
) -> CorrelationIndex:
    """Build correlation links from explicit ``scheduled_event_id``, ``source_event_ids``, and ``supersedes_event_id``."""
    canonical = tuple(to_canonical_event(e) for e in events)
    by_id = {e.event_id: e for e in canonical}
    links: list[EventCorrelationLink] = []
    for ev in canonical:
        corr_raw = ev.payload.get("correlation_id")
        corr_id = EventCorrelationId(str(corr_raw)) if corr_raw else EventCorrelationId(f"CORR:{ev.event_id}")

        sched_ref = ev.payload.get("scheduled_event_id")
        if isinstance(sched_ref, str) and LifecycleEventId(sched_ref) in by_id:
            links.append(
                EventCorrelationLink(
                    correlation_id=corr_id,
                    left_event_id=LifecycleEventId(sched_ref),
                    right_event_id=ev.event_id,
                    kind=CorrelationKind.SCHEDULED_TO_OBSERVED,
                )
            )
        src_refs = ev.payload.get("source_event_ids")
        if isinstance(src_refs, (tuple, list)):
            for src in src_refs:
                sid = LifecycleEventId(str(src))
                if sid in by_id:
                    links.append(
                        EventCorrelationLink(
                            correlation_id=corr_id,
                            left_event_id=sid,
                            right_event_id=ev.event_id,
                            kind=CorrelationKind.SOURCE_TO_DERIVED,
                        )
                    )
        if ev.supersedes_event_id is not None and ev.supersedes_event_id in by_id:
            links.append(
                EventCorrelationLink(
                    correlation_id=corr_id,
                    left_event_id=ev.supersedes_event_id,
                    right_event_id=ev.event_id,
                    kind=CorrelationKind.SUPERSEDES,
                )
            )
    return CorrelationIndex(tuple(links))


def find_correlated_events(
    index: CorrelationIndex,
    event_id: LifecycleEventId | str,
    *,
    kind: CorrelationKind | None = None,
) -> tuple[LifecycleEventId, ...]:
    """Return all event IDs correlated with ``event_id``."""
    target = LifecycleEventId(event_id)
    found: set[LifecycleEventId] = set()
    for lk in index.links_for(target):
        if kind is not None and lk.kind is not kind:
            continue
        other = lk.right_event_id if lk.left_event_id == target else lk.left_event_id
        found.add(other)
    return tuple(sorted(found, key=str))


def find_unmatched_scheduled_events(
    events: Iterable[LifecycleEvent | TypedLifecycleEvent],
    *,
    index: CorrelationIndex | None = None,
) -> tuple[LifecycleEvent, ...]:
    """Return scheduled events that have no correlated observed occurrence yet."""
    canonical = tuple(to_canonical_event(e) for e in events)
    idx = index if index is not None else correlate_scheduled_and_observed(canonical)
    matched_scheduled = {
        lk.left_event_id for lk in idx.links if lk.kind is CorrelationKind.SCHEDULED_TO_OBSERVED
    }
    return tuple(
        ev
        for ev in canonical
        if get_event_class(ev) is EventClass.SCHEDULED and ev.event_id not in matched_scheduled
    )
