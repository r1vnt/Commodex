"""Directed acyclic dependency graph management for lifecycle events (Section 4.3).

Supports prerequisite chains such as:
- ``Final fixing -> Final price determination -> Final settlement obligation -> Payment -> Discharge``
- ``Delivery notice -> Assignment -> Physical delivery -> Quantity/quality confirmation -> Final invoice``

Critically checks confirmed real-world occurrence (not mere schedule arrival)
when evaluating whether a prerequisite dependency is satisfied, and separates
explicitly modelled recurring links from DAG cycle validation.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
import heapq

from ..types import LifecycleDependency, LifecycleEvent, LifecycleEventId
from .base import has_event_occurred, to_canonical_event
from .types import TypedLifecycleEvent

__all__ = (
    "DependencyGraph",
    "add_dependency",
    "remove_dependency",
    "get_prerequisites",
    "get_dependants",
    "resolve_dependencies",
    "validate_dependency_graph",
    "topological_sort",
    "detect_dependency_cycles",
    "is_dependency_satisfied",
    "get_blocking_dependencies",
)

_RECURRING_RELATIONSHIP_NAMES: frozenset[str] = frozenset({"recurring", "subsequent_contract"})


def _is_recurring_dependency(dep: LifecycleDependency) -> bool:
    rel = dep.relationship.value if hasattr(dep.relationship, "value") else str(dep.relationship)
    return str(rel).lower() in _RECURRING_RELATIONSHIP_NAMES


@dataclass(frozen=True, slots=True)
class DependencyGraph:
    """Immutable directed graph of :class:`LifecycleDependency` edges."""

    dependencies: tuple[LifecycleDependency, ...] = ()
    nodes: frozenset[LifecycleEventId] = frozenset()

    def __post_init__(self) -> None:
        deps = tuple(self.dependencies)
        if any(not isinstance(d, LifecycleDependency) for d in deps):
            raise TypeError("dependencies must contain LifecycleDependency instances")
        # Deterministically deduplicate and sort edges (never rely on insertion order)
        unique_map: dict[tuple[LifecycleEventId, LifecycleEventId, str], LifecycleDependency] = {}
        node_set: set[LifecycleEventId] = {LifecycleEventId(n) for n in self.nodes}
        for d in deps:
            rel = d.relationship.value if hasattr(d.relationship, "value") else str(d.relationship)
            key = (d.source_event_id, d.target_event_id, str(rel))
            unique_map[key] = d
            node_set.add(d.source_event_id)
            node_set.add(d.target_event_id)
        ordered_deps = tuple(unique_map[k] for k in sorted(unique_map, key=lambda x: (str(x[0]), str(x[1]), x[2])))
        object.__setattr__(self, "dependencies", ordered_deps)
        object.__setattr__(self, "nodes", frozenset(node_set))

    @classmethod
    def from_events(cls, events: Iterable[LifecycleEvent | TypedLifecycleEvent]) -> DependencyGraph:
        """Construct a :class:`DependencyGraph` from a collection of lifecycle events."""
        canonical = tuple(to_canonical_event(e) for e in events)
        nodes = frozenset(e.event_id for e in canonical)
        deps: list[LifecycleDependency] = []
        for ev in canonical:
            deps.extend(ev.dependency_links)
            for prereq_id in ev.dependencies:
                deps.append(
                    LifecycleDependency(
                        source_event_id=prereq_id,
                        target_event_id=ev.event_id,
                    )
                )
        return cls(dependencies=tuple(deps), nodes=nodes)


def add_dependency(
    graph: DependencyGraph,
    dependency: LifecycleDependency,
) -> DependencyGraph:
    """Return a new :class:`DependencyGraph` with ``dependency`` added (immutable)."""
    if not isinstance(graph, DependencyGraph):
        raise TypeError("graph must be a DependencyGraph")
    if not isinstance(dependency, LifecycleDependency):
        raise TypeError("dependency must be a LifecycleDependency")
    return DependencyGraph(
        dependencies=(*graph.dependencies, dependency),
        nodes=graph.nodes | {dependency.source_event_id, dependency.target_event_id},
    )


def remove_dependency(
    graph: DependencyGraph,
    source_event_id: LifecycleEventId | str,
    target_event_id: LifecycleEventId | str,
) -> DependencyGraph:
    """Return a new :class:`DependencyGraph` excluding edges ``source -> target``."""
    if not isinstance(graph, DependencyGraph):
        raise TypeError("graph must be a DependencyGraph")
    src = LifecycleEventId(source_event_id)
    tgt = LifecycleEventId(target_event_id)
    remaining = tuple(
        d for d in graph.dependencies if not (d.source_event_id == src and d.target_event_id == tgt)
    )
    return DependencyGraph(dependencies=remaining, nodes=graph.nodes)


def get_prerequisites(
    graph: DependencyGraph,
    event_id: LifecycleEventId | str,
    *,
    transitive: bool = False,
    include_recurring: bool = False,
) -> tuple[LifecycleEventId, ...]:
    """Return prerequisite event IDs that must precede ``event_id``."""
    target = LifecycleEventId(event_id)
    direct = [
        d.source_event_id
        for d in graph.dependencies
        if d.target_event_id == target and (include_recurring or not _is_recurring_dependency(d))
    ]
    if not transitive:
        return tuple(sorted(set(direct), key=str))
    visited: set[LifecycleEventId] = set()
    stack = list(direct)
    while stack:
        cur = stack.pop()
        if cur in visited:
            continue
        visited.add(cur)
        for d in graph.dependencies:
            if d.target_event_id == cur and (include_recurring or not _is_recurring_dependency(d)):
                if d.source_event_id not in visited:
                    stack.append(d.source_event_id)
    return tuple(sorted(visited, key=str))


def get_dependants(
    graph: DependencyGraph,
    event_id: LifecycleEventId | str,
    *,
    transitive: bool = False,
    include_recurring: bool = False,
) -> tuple[LifecycleEventId, ...]:
    """Return downstream event IDs that depend on ``event_id``."""
    source = LifecycleEventId(event_id)
    direct = [
        d.target_event_id
        for d in graph.dependencies
        if d.source_event_id == source and (include_recurring or not _is_recurring_dependency(d))
    ]
    if not transitive:
        return tuple(sorted(set(direct), key=str))
    visited: set[LifecycleEventId] = set()
    stack = list(direct)
    while stack:
        cur = stack.pop()
        if cur in visited:
            continue
        visited.add(cur)
        for d in graph.dependencies:
            if d.source_event_id == cur and (include_recurring or not _is_recurring_dependency(d)):
                if d.target_event_id not in visited:
                    stack.append(d.target_event_id)
    return tuple(sorted(visited, key=str))


def detect_dependency_cycles(
    graph: DependencyGraph,
    *,
    ignore_recurring: bool = True,
) -> tuple[tuple[LifecycleEventId, ...], ...]:
    """Detect all directed cycles in ``graph`` deterministically."""
    adj: dict[LifecycleEventId, list[LifecycleEventId]] = {n: [] for n in graph.nodes}
    for d in graph.dependencies:
        if ignore_recurring and _is_recurring_dependency(d):
            continue
        adj.setdefault(d.source_event_id, []).append(d.target_event_id)
    for n in adj:
        adj[n] = sorted(set(adj[n]), key=str)

    state: dict[LifecycleEventId, int] = {}  # 0=unvisited, 1=visiting, 2=done
    path: list[LifecycleEventId] = []
    cycles: list[tuple[LifecycleEventId, ...]] = []
    seen_canonical: set[tuple[str, ...]] = set()

    def _dfs(node: LifecycleEventId) -> None:
        state[node] = 1
        path.append(node)
        for nxt in adj.get(node, ()):
            st = state.get(nxt, 0)
            if st == 1:
                idx = path.index(nxt)
                cyc = tuple(path[idx:]) + (nxt,)
                canon = tuple(str(x) for x in cyc)
                if canon not in seen_canonical:
                    seen_canonical.add(canon)
                    cycles.append(cyc)
            elif st == 0:
                _dfs(nxt)
        path.pop()
        state[node] = 2

    for node in sorted(adj, key=str):
        if state.get(node, 0) == 0:
            _dfs(node)
    return tuple(cycles)


def validate_dependency_graph(
    graph: DependencyGraph,
    *,
    known_event_ids: Iterable[LifecycleEventId | str] | None = None,
    ignore_recurring: bool = True,
) -> None:
    """Validate that ``graph`` is acyclic and references only known events (if provided)."""
    if not isinstance(graph, DependencyGraph):
        raise TypeError("graph must be a DependencyGraph")
    cycles = detect_dependency_cycles(graph, ignore_recurring=ignore_recurring)
    if cycles:
        formatted = " -> ".join(str(x) for x in cycles[0])
        raise ValueError(f"Circular lifecycle dependency detected: {formatted}")
    if known_event_ids is not None:
        known = {LifecycleEventId(k) for k in known_event_ids}
        unknown = sorted({n for n in graph.nodes if n not in known}, key=str)
        if unknown:
            raise ValueError(f"Dependency graph references unknown event IDs: {', '.join(str(u) for u in unknown)}")


def topological_sort(
    graph: DependencyGraph,
    *,
    tie_breaker: Mapping[LifecycleEventId, tuple[object, ...]] | None = None,
    ignore_recurring: bool = True,
) -> tuple[LifecycleEventId, ...]:
    """Deterministic Kahn topological sort using a min-heap (never relies on dict insertion order)."""
    validate_dependency_graph(graph, ignore_recurring=ignore_recurring)
    in_degree: dict[LifecycleEventId, int] = {n: 0 for n in graph.nodes}
    outgoing: dict[LifecycleEventId, list[LifecycleEventId]] = {n: [] for n in graph.nodes}
    for d in graph.dependencies:
        if ignore_recurring and _is_recurring_dependency(d):
            continue
        outgoing[d.source_event_id].append(d.target_event_id)
        in_degree[d.target_event_id] += 1

    def _key(node: LifecycleEventId) -> tuple[object, ...]:
        if tie_breaker is not None and node in tie_breaker:
            return (*tie_breaker[node], str(node))
        return (str(node),)

    heap: list[tuple[tuple[object, ...], str, LifecycleEventId]] = []
    for node in sorted(in_degree, key=str):
        if in_degree[node] == 0:
            heapq.heappush(heap, (_key(node), str(node), node))

    ordered: list[LifecycleEventId] = []
    while heap:
        _, _, node = heapq.heappop(heap)
        ordered.append(node)
        for nxt in sorted(outgoing[node], key=str):
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(heap, (_key(nxt), str(nxt), nxt))

    if len(ordered) != len(graph.nodes):
        raise ValueError("Dependency graph contains a cycle and cannot be topologically sorted")
    return tuple(ordered)


def resolve_dependencies(
    graph: DependencyGraph,
    event_id: LifecycleEventId | str,
    *,
    ignore_recurring: bool = True,
) -> tuple[LifecycleEventId, ...]:
    """Return the topologically ordered prerequisite chain culminating at ``event_id``."""
    target = LifecycleEventId(event_id)
    prereqs = set(get_prerequisites(graph, target, transitive=True, include_recurring=not ignore_recurring))
    subgraph_nodes = prereqs | {target}
    sub_deps = tuple(
        d
        for d in graph.dependencies
        if d.source_event_id in subgraph_nodes
        and d.target_event_id in subgraph_nodes
        and (not ignore_recurring or not _is_recurring_dependency(d))
    )
    sub_graph = DependencyGraph(dependencies=sub_deps, nodes=frozenset(subgraph_nodes))
    return topological_sort(sub_graph, ignore_recurring=ignore_recurring)


def is_dependency_satisfied(
    dependency: LifecycleDependency,
    events_by_id: Mapping[LifecycleEventId | str, LifecycleEvent | TypedLifecycleEvent],
) -> bool:
    """Return True ONLY if the prerequisite event has genuinely occurred (or dependency is optional)."""
    if not dependency.required:
        return True
    lookup: dict[LifecycleEventId, LifecycleEvent] = {
        LifecycleEventId(k): to_canonical_event(v) for k, v in events_by_id.items()
    }
    prereq = lookup.get(dependency.source_event_id)
    if prereq is None:
        return False
    return has_event_occurred(prereq)


def get_blocking_dependencies(
    graph: DependencyGraph,
    event_id: LifecycleEventId | str,
    events_by_id: Mapping[LifecycleEventId | str, LifecycleEvent | TypedLifecycleEvent],
    *,
    ignore_recurring: bool = True,
) -> tuple[LifecycleDependency, ...]:
    """Return all required prerequisite dependencies for ``event_id`` that are not yet satisfied."""
    target = LifecycleEventId(event_id)
    blocking: list[LifecycleDependency] = []
    for dep in graph.dependencies:
        if dep.target_event_id != target:
            continue
        if ignore_recurring and _is_recurring_dependency(dep):
            continue
        if not is_dependency_satisfied(dep, events_by_id):
            blocking.append(dep)
    return tuple(blocking)
