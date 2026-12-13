"""Deterministic multi-criterion ordering for lifecycle events (Section 4.4).

Orders events consistently without ever relying on Python dictionary insertion
order, accounting for:
1. Effective timestamp / primary contractual time (preserving date-only vs. timestamp precision).
2. Explicit event dependencies (via DAG topological constraints).
3. Contractual event priority (:mod:`.priorities`).
4. Exchange-defined ordering (:class:`.priorities.ExchangeOrderingProfile`).
5. Explicit event sequence number.
6. Revision and supersession relationships (superseded events precede their superseding revisions).
7. Canonical ``event_id`` as final deterministic tie-breaker.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
import heapq

from ..enums import LifecycleEventType
from ..types import LifecycleDependency, LifecycleEvent, LifecycleEventId
from .base import to_canonical_event
from .dependencies import DependencyGraph, validate_dependency_graph
from .priorities import ExchangeOrderingProfile, get_event_priority
from .types import TypedLifecycleEvent

__all__ = (
    "EventOrderingPolicy",
    "event_ordering_key",
    "order_events",
    "compare_events",
    "validate_event_ordering",
)


@dataclass(frozen=True, slots=True)
class EventOrderingPolicy:
    """Configuration governing deterministic event sequencing."""

    exchange_profile: ExchangeOrderingProfile | None = None
    priority_overrides: Mapping[LifecycleEventType, int] | None = None
    respect_dependencies: bool = True
    respect_supersession: bool = True


def _effective_sort_tuple(event: LifecycleEvent) -> tuple[int, str, int, str]:
    """Extract comparable temporal tuple without fabricating midnight on date-only events.

    Order:
    - Events with a temporal value precede undated events (flag 0 vs 1).
    - Primary calendar day ``YYYY-MM-DD`` sorts chronologically across date-only and timestamp events.
    - Within the same calendar day, date-only events keep explicit kind tag ``0`` vs timestamp ``1``
      plus full ISO instant so comparison is 100% deterministic and never fabricates ``00:00:00Z``.
    """
    pt = event.effective_at if event.effective_at is not None else event.primary_time
    if pt is None:
        return (1, "9999-12-31", 2, "")
    if type(pt) is date:
        return (0, pt.isoformat(), 0, "")
    return (0, pt.value.date().isoformat(), 1, pt.isoformat())


def _sequence_number(event: LifecycleEvent) -> int:
    raw = event.payload.get("sequence_number")
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
        return raw
    return 2**31 - 1


def _revision_depth(event: LifecycleEvent, by_id: Mapping[LifecycleEventId, LifecycleEvent]) -> int:
    depth = 0
    cursor = event.supersedes_event_id
    visited = {event.event_id}
    while cursor is not None and cursor in by_id and cursor not in visited:
        visited.add(cursor)
        depth += 1
        cursor = by_id[cursor].supersedes_event_id
    rev_num = event.payload.get("revision_number")
    if isinstance(rev_num, int) and not isinstance(rev_num, bool) and rev_num > depth:
        return rev_num
    return depth


def event_ordering_key(
    event: LifecycleEvent,
    *,
    policy: EventOrderingPolicy | None = None,
    events_by_id: Mapping[LifecycleEventId, LifecycleEvent] | None = None,
) -> tuple[object, ...]:
    """Compute the deterministic comparison key for ``event`` (independent of insertion order)."""
    pol = policy or EventOrderingPolicy()
    by_id = events_by_id or {event.event_id: event}
    return (
        _effective_sort_tuple(event),
        get_event_priority(
            event,
            exchange_profile=pol.exchange_profile,
            overrides=pol.priority_overrides,
        ),
        _sequence_number(event),
        _revision_depth(event, by_id),
        str(event.event_id),
    )


def compare_events(
    left: LifecycleEvent | TypedLifecycleEvent,
    right: LifecycleEvent | TypedLifecycleEvent,
    *,
    policy: EventOrderingPolicy | None = None,
) -> int:
    """Compare two events deterministically: returns -1, 0, or +1."""
    l_ev = to_canonical_event(left)
    r_ev = to_canonical_event(right)
    by_id = {l_ev.event_id: l_ev, r_ev.event_id: r_ev}
    lk = event_ordering_key(l_ev, policy=policy, events_by_id=by_id)
    rk = event_ordering_key(r_ev, policy=policy, events_by_id=by_id)
    return -1 if lk < rk else (1 if lk > rk else 0)


def order_events(
    events: Iterable[LifecycleEvent | TypedLifecycleEvent],
    *,
    graph: DependencyGraph | None = None,
    policy: EventOrderingPolicy | None = None,
) -> tuple[LifecycleEvent, ...]:
    """Deterministically order ``events`` honouring timestamps, dependencies, priorities, exchange order, sequence, and supersession."""
    pol = policy or EventOrderingPolicy()
    canonical = tuple(to_canonical_event(e) for e in events)
    if not canonical:
        return ()

    by_id: dict[LifecycleEventId, LifecycleEvent] = {}
    for ev in canonical:
        if ev.event_id in by_id:
            raise ValueError(f"Duplicate event_id {ev.event_id!r} in order_events")
        by_id[ev.event_id] = ev

    # Build combined precedence graph from explicit graph, event dependencies, and supersession links
    deps: list[LifecycleDependency] = []
    if pol.respect_dependencies:
        base_graph = graph if graph is not None else DependencyGraph.from_events(canonical)
        for d in base_graph.dependencies:
            if d.source_event_id in by_id and d.target_event_id in by_id:
                deps.append(d)
    if pol.respect_supersession:
        for ev in canonical:
            if ev.supersedes_event_id is not None and ev.supersedes_event_id in by_id:
                deps.append(
                    LifecycleDependency(
                        source_event_id=ev.supersedes_event_id,
                        target_event_id=ev.event_id,
                    )
                )

    combined = DependencyGraph(dependencies=tuple(deps), nodes=frozenset(by_id.keys()))
    validate_dependency_graph(combined)

    # Priority-queue Kahn's algorithm: among all currently unblocked events, always emit the lowest ordering key
    in_degree: dict[LifecycleEventId, int] = {eid: 0 for eid in by_id}
    outgoing: dict[LifecycleEventId, list[LifecycleEventId]] = {eid: [] for eid in by_id}
    for d in combined.dependencies:
        outgoing[d.source_event_id].append(d.target_event_id)
        in_degree[d.target_event_id] += 1

    keys = {eid: event_ordering_key(ev, policy=pol, events_by_id=by_id) for eid, ev in by_id.items()}
    heap: list[tuple[tuple[object, ...], str, LifecycleEventId]] = []
    for eid in sorted(by_id, key=str):
        if in_degree[eid] == 0:
            heapq.heappush(heap, (keys[eid], str(eid), eid))

    result: list[LifecycleEvent] = []
    while heap:
        _, _, eid = heapq.heappop(heap)
        result.append(by_id[eid])
        for nxt in sorted(outgoing[eid], key=str):
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(heap, (keys[nxt], str(nxt), nxt))

    return tuple(result)


def validate_event_ordering(
    events: Iterable[LifecycleEvent | TypedLifecycleEvent],
    *,
    graph: DependencyGraph | None = None,
) -> None:
    """Verify that ``events`` satisfies all explicit dependency and supersession precedence constraints."""
    canonical = tuple(to_canonical_event(e) for e in events)
    positions = {ev.event_id: idx for idx, ev in enumerate(canonical)}
    dep_graph = graph if graph is not None else DependencyGraph.from_events(canonical)
    for d in dep_graph.dependencies:
        if d.source_event_id in positions and d.target_event_id in positions:
            if positions[d.source_event_id] > positions[d.target_event_id]:
                raise ValueError(
                    f"Event ordering violation: prerequisite {d.source_event_id!r} appears after {d.target_event_id!r}"
                )
    for ev in canonical:
        if ev.supersedes_event_id is not None and ev.supersedes_event_id in positions:
            if positions[ev.supersedes_event_id] > positions[ev.event_id]:
                raise ValueError(
                    f"Event ordering violation: superseded event {ev.supersedes_event_id!r} appears after {ev.event_id!r}"
                )
