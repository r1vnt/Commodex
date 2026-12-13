"""Process independent items even when a handler rejects another item."""

from collections import defaultdict
from dataclasses import replace

from ..events.base import to_canonical_event
from ..events.dependencies import DependencyGraph, detect_dependency_cycles
from ..events.ordering import order_events
from ..types import LifecycleDependency, _temporal_point
from .dependency_resolution import ordering_graph
from .types import ProcessingResult, ProcessingStatus as Status


def process_events(engine, events, *, as_of=None, facts=None):
    """Commit per event, returning one receipt per input in deterministic processing order."""
    at = _temporal_point(as_of, "as_of")
    groups = defaultdict(list)
    for item in events:
        event = to_canonical_event(item)
        groups[event.event_id].append(event)
    with engine._lock:
        invalid = {key for key, group in groups.items() if any(e != group[0] for e in group)}
        candidates = [group[0] for key, group in groups.items() if key not in invalid]
        graph = engine._graph(candidates)
        # Include revision edges in cycle detection, without requiring an
        # occurrence for a superseded schedule.
        revisions = tuple(LifecycleDependency(source_event_id=e.supersedes_event_id,
                                             target_event_id=e.event_id, required=False)
                          for e in candidates if e.supersedes_event_id)
        ordering = ordering_graph(DependencyGraph(dependencies=(*graph.dependencies, *revisions)), candidates)
        cyclic = {key for cycle in detect_dependency_cycles(ordering) for key in cycle}
        invalid.update(cyclic.intersection(groups))
        results = []
        for key in sorted(invalid):
            reason = "Cyclic dependency" if key in cyclic else "Conflicting event ID in batch"
            results.extend(ProcessingResult(e, Status.REJECTED, engine.state, engine.state, reason,
                                            as_of=at, simulated=engine._simulated) for e in groups[key])
        accepted = [e for e in candidates if e.event_id not in invalid]
        graph = engine._graph(accepted)
        ordered = order_events(accepted, graph=ordering_graph(graph, accepted))
        for event in ordered:
            if event.payload.get("scheduled_event_id") in invalid:
                results.extend(ProcessingResult(e, Status.REJECTED, engine.state, engine.state,
                                                "Invalid linked schedule", as_of=at,
                                                simulated=engine._simulated)
                               for e in groups[event.event_id])
                continue
            result = engine._process(event, at, facts, graph)
            if result.status == Status.REJECTED:
                invalid.add(event.event_id)
            results.append(result)
            for duplicate in groups[event.event_id][1:]:
                if result.status == Status.PROCESSED:
                    results.append(replace(result, status=Status.PREVIOUSLY_PROCESSED,
                                           before=result.after, reason="Already committed"))
                else:
                    results.append(result)
        return tuple(results)
