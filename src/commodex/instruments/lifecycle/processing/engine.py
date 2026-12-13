"""Deterministic in-memory lifecycle processing for one instrument."""

from datetime import date
from threading import RLock

from ..base import _compare_temporal_for_query
from ..events.base import get_event_class, to_canonical_event
from ..events.dependencies import DependencyGraph, validate_dependency_graph
from ..events.types import EventClass
from ..state import InstrumentState, derive_state
from ..types import LifecycleSchedule, _freeze_mapping, _temporal_point
from .batch import process_events
from .dependency_resolution import bind_confirmations, pending_reason
from .dispatcher import dispatch, register_handler, unregister_handler
from .idempotency import check_duplicate
from .replay import rebuild_state, replay_events
from .scheduler import advance_to, due, evaluate_due_events, get_blocked_events, get_pending_events
from .simulation import simulate_event, simulate_lifecycle
from .transaction import Journal
from .types import ProcessingContext, ProcessingResult, ProcessingStatus as Status
from .validation import validate_input, validate_output


def process_event(engine, event, *, as_of=None, facts=None):
    """Observed facts default to their own latest timestamp. Schedules need an explicit cutoff."""
    event = to_canonical_event(event)
    at = _temporal_point(as_of, "as_of")
    with engine._lock:
        return engine._process(event, at, facts, engine._graph((event,)))


def _known_at(event):
    if get_event_class(event) == EventClass.SCHEDULED:
        return None
    latest = None
    for point in (event.occurred_at, event.effective_at, event.published_at, event.recorded_at):
        if point is None:
            continue
        comparison = 1 if latest is None else _compare_temporal_for_query(point, latest)
        if comparison > 0 or (comparison == 0 and type(latest) is date):
            latest = point
    return latest


class ProcessingEngine:
    """Keep an immutable journal, swapping it only after successful validation and replay.

    Supply scheduled events or a LifecycleSchedule at construction. Handlers are
    local to this instance and must be pure, including during simulation.
    """

    def __init__(self, initial: InstrumentState, events=()):
        if not isinstance(initial, InstrumentState):
            raise TypeError("Expected an InstrumentState baseline")
        if isinstance(events, LifecycleSchedule):
            if events.instrument_id != initial.instrument_id:
                raise ValueError("Schedule belongs to another instrument")
            events = events.events
        self._initial = initial
        self._journal = Journal.start(initial, map(to_canonical_event, events))
        self._handlers = {}
        self._lock = RLock()
        self._simulated = False
        self._processing = False
        validate_dependency_graph(self._graph())

    @property
    def initial(self):
        return self._initial

    @property
    def state(self):
        return self._journal.state

    @property
    def history(self) -> tuple[ProcessingResult, ...]:
        return tuple(self._journal.committed.values())

    def _fork(self):
        with self._lock:
            branch = ProcessingEngine(self.initial)
            branch._journal = self._journal
            branch._handlers = self._handlers.copy()
            branch._simulated = True
            return branch

    def _graph(self, extra=()):
        return DependencyGraph.from_events((
            *self._journal.pending.values(), *(r.event for r in self.history), *extra,
        ))

    def _process(self, event, at, facts, graph):
        if self._processing:
            raise RuntimeError("Handlers cannot recursively commit events")
        before = self.state
        at = at or _known_at(event)

        def result(status, reason="", applied=None, after=before):
            receipt = ProcessingResult(event, status, before, after, reason, applied, at, self._simulated)
            self._journal = self._journal.publish(receipt)
            return receipt

        self._processing = True
        try:
            validate_input(event, before.instrument_id)
            prior = check_duplicate(self._journal, event)
            if prior:
                return result(*prior)
            pending = self._journal.pending.get(event.event_id)
            if pending and pending != event:
                if (pending.event_type != event.event_type or get_event_class(pending) != EventClass.SCHEDULED
                        or get_event_class(event) == EventClass.SCHEDULED
                        or pending.conditions != event.conditions or pending.dependencies != event.dependencies
                        or pending.dependency_links != event.dependency_links):
                    raise ValueError("Conflicting pending event ID")
            validate_dependency_graph(graph)
            if not due(event, at):
                return result(Status.DEFERRED, "Time or information cutoff not reached")
            inputs = _freeze_mapping(facts)
            reason = pending_reason(event, graph, self._journal, at, inputs)
            if reason:
                return result(Status.BLOCKED, reason)
            context = ProcessingContext(event, self.rebuild_state(as_of=at), at, inputs)
            applied = dispatch(self, context)
            if applied is None:
                return result(Status.DEFERRED, "Awaiting confirmation or handler input")
            validate_output(applied, before.instrument_id)
            if not due(applied, at):
                return result(Status.DEFERRED, "Handler result is not yet observable")
            if applied != event:
                output_graph = self._graph((event, applied))
                validate_dependency_graph(output_graph)
                reason = pending_reason(applied, output_graph, self._journal, at, inputs)
                if reason:
                    return result(Status.BLOCKED, reason)
            applied = bind_confirmations(applied, graph, self._journal.committed, at)
            after = derive_state(self.initial, (*self.replay_events(), applied))
            return result(Status.PROCESSED, applied=applied, after=after)
        except Exception as exc:
            # External handlers may raise domain-specific exceptions. No candidate was published.
            return result(Status.REJECTED, f"{type(exc).__name__}: {exc}")
        finally:
            self._processing = False

    process_event = process_event
    process_events = process_events
    advance_to = advance_to
    evaluate_due_events = evaluate_due_events
    get_pending_events = get_pending_events
    get_blocked_events = get_blocked_events
    simulate_event = simulate_event
    simulate_lifecycle = simulate_lifecycle
    replay_events = replay_events
    rebuild_state = rebuild_state
    register_handler = register_handler
    unregister_handler = unregister_handler
