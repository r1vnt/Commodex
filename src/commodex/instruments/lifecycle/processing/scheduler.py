"""Explicit-time queries. No timers, pollers or wall-clock reads."""

from datetime import date

from ..base import _compare_temporal_for_query
from ..events.base import get_event_class
from ..events.ordering import order_events
from ..events.triggers import evaluate_trigger
from ..events.types import EventClass
from ..types import LifecycleTrigger
from .dependency_resolution import pending_reason
from .validation import cutoff


def due(event, at):
    if at is None:
        return False
    for point in (event.occurred_at, event.effective_at, event.published_at, event.recorded_at):
        if point and ((type(at) is date and type(point) is not date)
                      or _compare_temporal_for_query(point, at) > 0):
            return False
    if get_event_class(event) != EventClass.SCHEDULED:
        return True
    timed = type(event.scheduled_at) is not date or event.payload.get("trigger_type") == "time_based"
    trigger = LifecycleTrigger(
        trigger_id=event.event_id, event_type=event.event_type,
        trigger_kind="time_based" if timed else "date_based", triggered_at=event.scheduled_at,
    )
    return evaluate_trigger(trigger, current_time=at).fired


def get_pending_events(engine):
    return order_events(engine._journal.pending.values())


def evaluate_due_events(engine, as_of):
    at = cutoff(as_of)
    return tuple(event for event in get_pending_events(engine) if due(event, at))


def get_blocked_events(engine, as_of, *, facts=None):
    at = cutoff(as_of)
    with engine._lock:
        graph = engine._graph()
        return tuple(e for e in evaluate_due_events(engine, at)
                     if pending_reason(e, graph, engine._journal, at, facts or {}))


def advance_to(engine, as_of, *, facts=None):
    at = cutoff(as_of)
    with engine._lock:
        return engine.process_events(evaluate_due_events(engine, at), as_of=at, facts=facts)
