"""Evaluate required conditions and actual prerequisite occurrences at an explicit cutoff."""

from dataclasses import replace
from datetime import date, timedelta

from ..base import _compare_temporal_for_query
from ..events.conditions import evaluate_conditions
from ..events.base import get_event_class, has_event_occurred
from ..events.dependencies import DependencyGraph, get_blocking_dependencies
from ..events.types import EventClass
from ..types import LifecycleDependency, _compare_same_precision


def ordering_graph(graph, events):
    """Order schedule, observation and consumers without making a plan proof of performance."""
    edges = list(graph.dependencies)
    for event in events:
        reference = event.payload.get("scheduled_event_id")
        if not reference or not has_event_occurred(event):
            continue
        if reference != event.event_id:
            edges.append(LifecycleDependency(source_event_id=reference,
                                             target_event_id=event.event_id, required=False))
        for link in graph.dependencies:
            if link.source_event_id == reference and link.target_event_id != event.event_id:
                edges.append(LifecycleDependency(source_event_id=event.event_id,
                                                 target_event_id=link.target_event_id, required=False))
    return DependencyGraph(dependencies=tuple(edges), nodes=graph.nodes)


def bind_confirmations(event, graph, committed, at):
    """Keep occurrence IDs in replay even when the referenced schedule was never committed."""
    required = {link.source_event_id for link in graph.dependencies
                if link.required and link.target_event_id == event.event_id}
    if not required:
        return event
    visible = _visible_events(committed, at)
    ids = {visible[key].event_id for key in required if key in visible}
    additional = ids.difference(event.dependencies)
    if not additional:
        return event
    return replace(event, dependencies=(*event.dependencies, *sorted(additional)))


def pending_reason(event, graph, journal, at, facts):
    """An observation inherits the contractual requirements of its scheduled milestone."""
    reference = event.payload.get("scheduled_event_id")
    if reference:
        schedule = journal.pending.get(reference)
        if schedule is None and reference in journal.committed:
            schedule = journal.committed[reference].event
        if schedule:
            if (get_event_class(schedule) != EventClass.SCHEDULED
                    or schedule.event_type != event.event_type):
                raise ValueError("Observation does not match scheduled event")
            if schedule.window and not schedule.window.contains(event.occurred_at):
                raise ValueError("Observation is outside the contractual window")
            reason = blocking_reason(schedule, graph, journal.committed, at, facts)
            if reason:
                return reason
    return blocking_reason(event, graph, journal.committed, at, facts)


def _visible_events(committed, at):
    visible = {key: result.applied_event for key, result in committed.items()
               if _compare_temporal_for_query(result.as_of, at) <= 0}
    for prior in tuple(visible.values()):
        visible.pop(prior.supersedes_event_id, None)
    for prior in tuple(visible.values()):
        reference = prior.payload.get("scheduled_event_id")
        if reference and has_event_occurred(prior):
            visible[reference] = prior
    return visible


def blocking_reason(event, graph: DependencyGraph, committed, at, facts):
    conditions = evaluate_conditions(event.conditions, facts=facts)
    if not conditions.all_required_satisfied:
        return "Unmet conditions: " + ", ".join(conditions.blocking_condition_ids)
    for condition in event.conditions:
        if (condition.required and condition.condition_id not in facts and condition.evaluated_at
                and _compare_temporal_for_query(condition.evaluated_at, at) > 0):
            return f"Condition not known: {condition.condition_id}"
    visible = _visible_events(committed, at)
    missing = get_blocking_dependencies(graph, event.event_id, visible)
    if missing:
        return "Missing prerequisites: " + ", ".join(str(d.source_event_id) for d in missing)
    for link in graph.dependencies:
        if not link.required or link.target_event_id != event.event_id:
            continue
        source = visible.get(link.source_event_id)
        if source is None or source.occurred_at is None:
            continue
        start = source.occurred_at
        end = event.occurred_at or event.effective_at or event.scheduled_at
        if _compare_temporal_for_query(end, start) < 0:
            return f"Prerequisite {link.source_event_id} occurs later"
        if link.min_lag is None and link.max_lag is None:
            continue
        _compare_same_precision(start, end, label="dependency lag")
        if type(start) is date:
            if any(lag and lag % timedelta(days=1) for lag in (link.min_lag, link.max_lag)):
                raise ValueError("Intraday dependency lag requires timestamps")
            elapsed = end - start
        else:
            elapsed = end.value - start.value
        if ((link.min_lag is not None and elapsed < link.min_lag)
                or (link.max_lag is not None and elapsed > link.max_lag)):
            return f"Outside dependency lag for {link.source_event_id}"
    return ""
