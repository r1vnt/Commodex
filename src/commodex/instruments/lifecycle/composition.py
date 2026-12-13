"""Lifecycle composition and public LifecycleEngine facade (Sections 28 & 29)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime

from ...core.calendar.types import UTCTimestamp
from ..specifications.base import ProductSpecification
from .adapters.base import LifecycleEventProvider
from .base import BaseLifecycle, InstrumentLifecycle
from .enums import CalendarLifecycleState, LifecycleEventStatus, LifecycleEventType
from .exceptions import (
    DuplicateLifecycleEventError,
    LifecycleGenerationError,
    LifecycleProcessingError,
    UnsatisfiedEventDependencyError,
)
from .processing.engine import ProcessingEngine
from .processing.simulation import simulate_lifecycle as _simulate_core
from .processing.types import ProcessingContext as CoreProcessingContext
from .profiles.base import LifecycleProfile
from .profiles.registry import LifecycleProfileRegistry
from .queries.events import _compare_points
from .registry import LifecycleRegistry
from .resolution import resolve_lifecycle_profile
from .schedules.anchors import AnchorValues, EventAnchorRule
from .schedules.generator import generate_event_schedule
from .types import (
    LifecycleContext,
    LifecycleEvent,
    LifecycleEventId,
    LifecycleSchedule,
    LifecycleTransition,
    TemporalPoint,
    _temporal_point,
)
from .validation import validate_lifecycle

__all__ = (
    "EngineProcessResult",
    "EngineSimulationResult",
    "compose_lifecycle",
    "LifecycleEngine",
)

_COMPLETED_STATUSES = frozenset(
    {LifecycleEventStatus.OCCURRED.value, LifecycleEventStatus.COMPLETED.value}
)


@dataclass(frozen=True, slots=True)
class EngineProcessResult:
    """Result returned by :meth:`LifecycleEngine.process_event` (Section 28)."""

    lifecycle: InstrumentLifecycle
    processed_event: LifecycleEvent
    applied: bool
    duplicate_ignored: bool = False
    reason: str = ""


@dataclass(frozen=True, slots=True)
class EngineSimulationResult:
    """Result returned by :meth:`LifecycleEngine.simulate` without mutating the source lifecycle."""

    initial_lifecycle: InstrumentLifecycle
    simulated_lifecycle: InstrumentLifecycle
    applied_events: tuple[LifecycleEvent, ...]
    until: TemporalPoint | None = None


def compose_lifecycle(
    *,
    lifecycle_id: str,
    instrument_id: str,
    schedule: LifecycleSchedule | None = None,
    events: Iterable[LifecycleEvent] = (),
    external_events: Iterable[LifecycleEvent] = (),
    obligations: Iterable[object] = (),
    initial_state: CalendarLifecycleState | str = CalendarLifecycleState.NOT_YET_LISTED,
    specification_version: str | None = None,
    profile: LifecycleProfile | None = None,
    validate: bool = True,
) -> InstrumentLifecycle:
    """Compose scheduled and external observed events into a validated :class:`InstrumentLifecycle`."""
    merged: dict[str, LifecycleEvent] = {}
    order: list[str] = []

    def _add(ev: LifecycleEvent, *, allow_override: bool = False) -> None:
        eid = str(ev.event_id)
        if eid not in merged:
            merged[eid] = ev
            order.append(eid)
        elif allow_override:
            merged[eid] = ev
        else:
            raise DuplicateLifecycleEventError(
                f"Duplicate event_id {eid!r} during lifecycle composition",
                instrument_id=instrument_id,
                event_id=eid,
            )

    if schedule is not None:
        for ev in schedule.events:
            _add(ev)
    for ev in events:
        _add(ev)
    for ev in external_events:
        _add(ev, allow_override=True)

    lc = InstrumentLifecycle(
        lifecycle_id=lifecycle_id,
        instrument_id=instrument_id,
        initial_state=initial_state,
        events=tuple(merged[eid] for eid in order),
        obligations=tuple(obligations),
        specification_version=specification_version
        or (str(schedule.specification_version) if schedule and schedule.specification_version else None),
    )
    if validate:
        validate_lifecycle(lc, profile=profile, require_completed_prerequisites=False)
    return lc


def _transition_state_for_event(event: LifecycleEvent) -> CalendarLifecycleState | None:
    et = str(event.event_type)
    mapping = {
        LifecycleEventType.LISTING.value: CalendarLifecycleState.LISTED,
        LifecycleEventType.FIRST_TRADE.value: CalendarLifecycleState.TRADING,
        LifecycleEventType.LAST_TRADE.value: CalendarLifecycleState.TRADING_TERMINATED,
        LifecycleEventType.SUSPENSION.value: CalendarLifecycleState.SUSPENDED,
        LifecycleEventType.RESUMPTION.value: CalendarLifecycleState.TRADING,
        LifecycleEventType.FIRST_NOTICE.value: CalendarLifecycleState.NOTICE_ELIGIBLE,
        LifecycleEventType.LAST_NOTICE.value: CalendarLifecycleState.NOTICE_CLOSED,
        LifecycleEventType.EXERCISE_WINDOW_OPEN.value: CalendarLifecycleState.EXERCISE_ELIGIBLE,
        LifecycleEventType.EXERCISE_DEADLINE.value: CalendarLifecycleState.EXERCISE_CLOSED,
        LifecycleEventType.EXPIRY.value: CalendarLifecycleState.EXPIRED,
        LifecycleEventType.FIRST_DELIVERY.value: CalendarLifecycleState.DELIVERY_ELIGIBLE,
        LifecycleEventType.DELIVERY_START.value: CalendarLifecycleState.DELIVERY_ELIGIBLE,
        LifecycleEventType.DELIVERY_END.value: CalendarLifecycleState.DELIVERY_PERIOD_ENDED,
        LifecycleEventType.LAST_DELIVERY.value: CalendarLifecycleState.DELIVERY_PERIOD_ENDED,
        LifecycleEventType.FIRST_FIXING.value: CalendarLifecycleState.FIXING_IN_PROGRESS,
        LifecycleEventType.LAST_FIXING.value: CalendarLifecycleState.FIXING_COMPLETE,
        LifecycleEventType.FINAL_SETTLEMENT.value: CalendarLifecycleState.SETTLEMENT_PENDING,
        LifecycleEventType.PAYMENT_DUE.value: CalendarLifecycleState.PAYMENT_DUE,
    }
    return mapping.get(et)


class LifecycleEngine:
    """High-level public facade for generating, processing, querying, and simulating lifecycles (Section 28)."""

    def __init__(
        self,
        *,
        registry: LifecycleRegistry | None = None,
        profile_registry: LifecycleProfileRegistry | None = None,
        processing_engine: ProcessingEngine | None = None,
    ) -> None:
        self._registry = registry or LifecycleRegistry(profile_registry=profile_registry)
        self._processing_engine = processing_engine

    @property
    def registry(self) -> LifecycleRegistry:
        return self._registry

    def generate(
        self,
        *,
        specification: ProductSpecification | None = None,
        context: LifecycleContext,
        rules: Iterable[EventAnchorRule] = (),
        anchor_values: AnchorValues | None = None,
        calendar: object | None = None,
        event_provider: LifecycleEventProvider | None = None,
        lifecycle_id: str | None = None,
        register: bool = False,
    ) -> InstrumentLifecycle:
        """Generate a validated :class:`InstrumentLifecycle` from a specification, context, rules, and/or providers."""
        if not isinstance(context, LifecycleContext):
            raise TypeError("context must be a LifecycleContext")
        inst_id = str(context.instrument_id)
        lid = lifecycle_id or f"LC:{inst_id}"

        resolved = resolve_lifecycle_profile(
            specification=specification,
            context=context,
            profile_registry=self._registry.profiles,
        )

        rule_list = tuple(rules)
        schedule: LifecycleSchedule | None = None
        if rule_list and anchor_values is not None:
            try:
                cal_map: dict[str, object] | None = None
                effective_rules = rule_list
                if isinstance(calendar, Mapping):
                    cal_map = dict(calendar)
                elif calendar is not None:
                    default_cal_id = getattr(calendar, "calendar_id", None) or "DEFAULT"
                    cal_map = {default_cal_id: calendar}
                    bound_rules: list[EventAnchorRule] = []
                    for r in rule_list:
                        if r.calendar_id is None:
                            bound_rules.append(replace(r, calendar_id=default_cal_id))
                        else:
                            cal_map.setdefault(r.calendar_id, calendar)
                            bound_rules.append(r)
                    effective_rules = tuple(bound_rules)
                schedule = generate_event_schedule(
                    effective_rules,
                    schedule_id=f"SCHED:{inst_id}",
                    lifecycle_id=lid,
                    instrument_id=inst_id,
                    anchor_values=anchor_values,
                    calendars=cal_map,  # type: ignore[arg-type]
                    specification_version=resolved.specification_version,
                )
            except Exception as exc:
                raise LifecycleGenerationError(
                    f"Failed to generate lifecycle schedule for {inst_id!r}: {exc}",
                    instrument_id=inst_id,
                ) from exc

        external_events: list[LifecycleEvent] = []
        if event_provider is not None:
            external_events.extend(event_provider.get_events(inst_id, as_of=context.as_of))
        elif self._registry.providers.list_providers():
            comp = self._registry.providers.build_composite()
            external_events.extend(comp.get_events(inst_id, as_of=context.as_of))

        lc = compose_lifecycle(
            lifecycle_id=lid,
            instrument_id=inst_id,
            schedule=schedule,
            external_events=external_events,
            specification_version=resolved.specification_version,
            profile=resolved.composed_profile if (schedule or external_events) else None,
            validate=True,
        )
        if register:
            self._registry.register_lifecycle(lc, replace=True)
        return lc

    def process_event(
        self,
        *,
        lifecycle: InstrumentLifecycle,
        event: LifecycleEvent,
        context: LifecycleContext | CoreProcessingContext | None = None,
        new_obligations: Iterable[object] = (),
        enforce_dependencies: bool = True,
    ) -> EngineProcessResult:
        """Process an externally supplied event idempotently without mutating the original lifecycle."""
        if not isinstance(lifecycle, InstrumentLifecycle):
            raise TypeError("lifecycle must be an InstrumentLifecycle")
        if not isinstance(event, LifecycleEvent):
            raise TypeError("event must be a LifecycleEvent")
        if event.instrument_id != lifecycle.instrument_id:
            raise LifecycleProcessingError(
                f"Event {event.event_id!r} targets {event.instrument_id!r}, expected {lifecycle.instrument_id!r}",
                instrument_id=str(lifecycle.instrument_id),
                event_id=str(event.event_id),
            )

        by_id = {str(e.event_id): e for e in lifecycle.events}
        eid = str(event.event_id)

        # Idempotent duplicate check: identical event does not duplicate processing or obligations
        existing = by_id.get(eid)
        if existing is not None:
            if existing == event:
                return EngineProcessResult(
                    lifecycle=lifecycle,
                    processed_event=event,
                    applied=False,
                    duplicate_ignored=True,
                    reason="Identical event already recorded; ignored idempotently",
                )
            if str(existing.status) in _COMPLETED_STATUSES and str(event.status) in _COMPLETED_STATUSES:
                raise DuplicateLifecycleEventError(
                    f"Conflicting duplicate completed event for event_id {eid!r}",
                    instrument_id=str(lifecycle.instrument_id),
                    event_id=eid,
                )

        # Enforce mandatory dependencies when completing/confirming an event
        if enforce_dependencies and str(event.status) in _COMPLETED_STATUSES:
            for prereq in event.dependencies:
                pid = str(prereq)
                prereq_ev = by_id.get(pid)
                if prereq_ev is None or str(prereq_ev.status) not in _COMPLETED_STATUSES:
                    raise UnsatisfiedEventDependencyError(
                        f"Cannot complete event {eid!r}: mandatory prerequisite {pid!r} is not satisfied",
                        instrument_id=str(lifecycle.instrument_id),
                        event_id=eid,
                    )

        # Merge event immutably
        if existing is not None:
            new_events = tuple(event if str(e.event_id) == eid else e for e in lifecycle.events)
        else:
            new_events = (*lifecycle.events, event)

        # Derive state transition if applicable
        new_transitions = lifecycle.transitions
        next_state = _transition_state_for_event(event)
        if next_state is not None and str(event.status) in _COMPLETED_STATUSES:
            cur_state = lifecycle.get_state().state
            if str(cur_state) != next_state.value:
                tr = LifecycleTransition(
                    transition_id=f"TR:{eid}",
                    lifecycle_id=lifecycle.lifecycle_id,
                    instrument_id=lifecycle.instrument_id,
                    from_state=cur_state,
                    to_state=next_state,
                    trigger_event_id=event.event_id,
                    effective_at=event.effective_at or event.occurred_at or event.scheduled_at,
                    occurred_at=event.occurred_at,
                    recorded_at=event.recorded_at,
                    reason=f"Triggered by {event.event_type}",
                )
                new_transitions = (*new_transitions, tr)

        updated = replace(
            lifecycle,
            events=new_events,
            transitions=new_transitions,
            obligations=(*lifecycle.obligations, *tuple(new_obligations)),
        )
        validate_lifecycle(updated, require_completed_prerequisites=enforce_dependencies)
        return EngineProcessResult(
            lifecycle=updated,
            processed_event=event,
            applied=True,
        )

    def simulate(
        self,
        *,
        lifecycle: InstrumentLifecycle,
        events: Iterable[LifecycleEvent] = (),
        until: date | datetime | UTCTimestamp | None = None,
        context: LifecycleContext | CoreProcessingContext | None = None,
    ) -> EngineSimulationResult:
        """Simulate hypothetical lifecycle progression without mutating the source lifecycle."""
        if not isinstance(lifecycle, InstrumentLifecycle):
            raise TypeError("lifecycle must be an InstrumentLifecycle")
        cutoff = _temporal_point(until, "until") if until is not None else None
        working = lifecycle
        applied: list[LifecycleEvent] = []
        for ev in events:
            pt = ev.occurred_at or ev.effective_at or ev.scheduled_at
            if cutoff is not None and pt is not None and _compare_points(pt, cutoff) > 0:
                continue
            res = self.process_event(lifecycle=working, event=ev, context=context)
            working = res.lifecycle
            if res.applied:
                applied.append(ev)
        return EngineSimulationResult(
            initial_lifecycle=lifecycle,
            simulated_lifecycle=working,
            applied_events=tuple(applied),
            until=cutoff,
        )
