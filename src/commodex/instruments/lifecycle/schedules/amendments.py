"""Targeted regeneration of schedule events affected by an amendment without mutating unaffected events."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.business_days import BusinessDayCalendar
from ....core.calendar.types import CalendarDefinition, UTCTimestamp
from ..enums import LifecycleEventType
from ..events.corrections import EventCorrectionResult, supersede_event
from ..events.dependencies import DependencyGraph, get_dependants, topological_sort
from ..events.ordering import order_events
from ..types import LifecycleEvent, LifecycleEventId, LifecycleSchedule
from .anchors import AnchorValues, EventAnchorRule, resolve_anchor_date

__all__ = (
    "ScheduleAmendmentResult",
    "regenerate_affected_events",
)


@dataclass(frozen=True, slots=True)
class ScheduleAmendmentResult:
    """Result of amending one event and regenerating all transitively dependent scheduled events."""

    original_schedule: LifecycleSchedule
    amended_schedule: LifecycleSchedule
    corrections: tuple[EventCorrectionResult, ...]
    affected_event_ids: tuple[LifecycleEventId, ...]
    unaffected_event_ids: tuple[LifecycleEventId, ...]


def regenerate_affected_events(
    schedule: LifecycleSchedule,
    *,
    amended_event_id: LifecycleEventId | str,
    new_scheduled_at: date | datetime | UTCTimestamp,
    rules: Iterable[EventAnchorRule] = (),
    anchor_values: AnchorValues | None = None,
    calendars: Mapping[str, CalendarDefinition | BusinessDayCalendar] | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    processed_at: datetime | UTCTimestamp | None = None,
    reason: str = "Schedule amendment",
    preserve_superseded: bool = False,
) -> ScheduleAmendmentResult:
    """Amend ``amended_event_id`` and regenerate only its transitive downstream dependants."""
    target_id = LifecycleEventId(amended_event_id)
    by_id = {e.event_id: e for e in schedule.events}
    if target_id not in by_id:
        raise KeyError(f"Event {target_id!r} not found in schedule {schedule.schedule_id!r}")

    graph = DependencyGraph.from_events(schedule.events)
    dependants = set(get_dependants(graph, target_id, transitive=True))
    affected_set = {target_id} | dependants

    # Process affected events in deterministic topological order
    topo = [eid for eid in topological_sort(graph) if eid in affected_set]
    rule_by_id = {r.rule_id: r for r in rules}
    rule_by_type = {r.event_type: r for r in rules}
    cal_map = calendars or {}
    anchors = anchor_values or AnchorValues()

    updated_by_id: dict[LifecycleEventId, LifecycleEvent] = dict(by_id)
    resolved_by_type: dict[LifecycleEventType, LifecycleEvent] = {
        e.event_type: e for e in schedule.events if isinstance(e.event_type, LifecycleEventType)
    }
    corrections: list[EventCorrectionResult] = []
    superseded_originals: list[LifecycleEvent] = []
    id_remap: dict[LifecycleEventId, LifecycleEventId] = {}

    for eid in topo:
        orig = updated_by_id[eid]
        rev_num = int(orig.payload.get("revision_number", 0)) + 1
        new_eid = LifecycleEventId(f"{orig.event_id}:REV{rev_num}")

        if eid == target_id:
            next_date = new_scheduled_at
        else:
            rule = rule_by_id.get(orig.rule_id or "") or (
                rule_by_type.get(orig.event_type) if isinstance(orig.event_type, LifecycleEventType) else None
            )
            if rule is None:
                continue
            cal = cal_map.get(rule.calendar_id) if rule.calendar_id else None
            next_date, _ = resolve_anchor_date(
                rule,
                anchors,
                resolved_by_type=resolved_by_type,
                calendar=cal,
            )

        # Remap dependencies to newly superseded predecessor IDs
        remapped_deps = tuple(id_remap.get(d, d) for d in orig.dependencies)
        corr = supersede_event(
            orig,
            new_event_id=new_eid,
            reason=reason,
            scheduled_at=next_date,
            effective_at=next_date if orig.effective_at is not None else None,
            published_at=published_at,
            recorded_at=recorded_at,
            processed_at=processed_at,
        )
        # Re-bind dependencies onto the replacement event if predecessors were remapped
        if remapped_deps != corr.replacement_event.dependencies:
            from dataclasses import replace

            rep = replace(corr.replacement_event, dependencies=remapped_deps)
            corr = EventCorrectionResult(
                superseded_original=corr.superseded_original,
                replacement_event=rep,
                reason=corr.reason,
                recorded_at=corr.recorded_at,
            )

        corrections.append(corr)
        superseded_originals.append(corr.superseded_original)
        id_remap[eid] = corr.replacement_event.event_id
        del updated_by_id[eid]
        updated_by_id[corr.replacement_event.event_id] = corr.replacement_event
        if isinstance(corr.replacement_event.event_type, LifecycleEventType):
            resolved_by_type[corr.replacement_event.event_type] = corr.replacement_event

    final_events = list(updated_by_id.values())
    if preserve_superseded:
        final_events.extend(superseded_originals)

    amended = LifecycleSchedule(
        schedule_id=f"{schedule.schedule_id}:AMENDED",
        lifecycle_id=schedule.lifecycle_id,
        instrument_id=schedule.instrument_id,
        events=order_events(final_events),
        windows=schedule.windows,
        deadlines=schedule.deadlines,
        as_of=schedule.as_of,
        specification_version=schedule.specification_version,
        calendar_versions=schedule.calendar_versions,
        completeness=schedule.completeness,
        metadata=schedule.metadata,
    )
    unaffected = tuple(sorted((e.event_id for e in schedule.events if e.event_id not in affected_set), key=str))
    return ScheduleAmendmentResult(
        original_schedule=schedule,
        amended_schedule=amended,
        corrections=tuple(corrections),
        affected_event_ids=tuple(topo),
        unaffected_event_ids=unaffected,
    )
