"""Validation of complete and partial lifecycle schedules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..events.dependencies import DependencyGraph, detect_dependency_cycles
from ..events.ordering import validate_event_ordering
from ..events.validation import validate_events
from ..types import LifecycleEventId, LifecycleSchedule

__all__ = (
    "ScheduleValidationIssue",
    "ScheduleValidationResult",
    "validate_schedule",
)


@dataclass(frozen=True, slots=True)
class ScheduleValidationIssue:
    """Single validation diagnostic for a :class:`LifecycleSchedule`."""

    code: str
    message: str
    event_id: LifecycleEventId | None = None


@dataclass(frozen=True, slots=True)
class ScheduleValidationResult:
    """Structured schedule validation report."""

    schedule_id: str
    issues: tuple[ScheduleValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not self.issues

    def raise_if_invalid(self) -> None:
        if self.issues:
            summary = "; ".join(f"[{i.code}] {i.message}" for i in self.issues)
            raise ValueError(f"LifecycleSchedule {self.schedule_id!r} validation failed: {summary}")


def validate_schedule(
    schedule: LifecycleSchedule,
    *,
    require_non_empty: bool = False,
    check_dependency_chronology: bool = True,
) -> ScheduleValidationResult:
    """Validate event integrity, DAG acyclicity, dependency ordering, and window/deadline bounds."""
    if not isinstance(schedule, LifecycleSchedule):
        raise TypeError("schedule must be a LifecycleSchedule")

    issues: list[ScheduleValidationIssue] = []
    if require_non_empty and not schedule.events:
        issues.append(
            ScheduleValidationIssue(
                code="LC_SCHED_EMPTY",
                message="Lifecycle schedule contains no events",
            )
        )

    ev_val = validate_events(schedule.events)
    for item in ev_val.issues:
        issues.append(ScheduleValidationIssue(code=item.code, message=item.message, event_id=item.event_id))

    graph = DependencyGraph.from_events(schedule.events)
    for cyc in detect_dependency_cycles(graph):
        issues.append(
            ScheduleValidationIssue(
                code="LC_SCHED_DEP_CYCLE",
                message=f"Dependency cycle: {' -> '.join(str(x) for x in cyc)}",
                event_id=cyc[0],
            )
        )

    try:
        validate_event_ordering(schedule.events, graph=graph)
    except ValueError as exc:
        issues.append(ScheduleValidationIssue(code="LC_SCHED_ORDERING", message=str(exc)))

    if check_dependency_chronology:
        by_id = {e.event_id: e for e in schedule.events}
        for dep in graph.dependencies:
            src = by_id.get(dep.source_event_id)
            tgt = by_id.get(dep.target_event_id)
            if src is None or tgt is None or src.primary_time is None or tgt.primary_time is None:
                continue
            src_day = src.primary_time if type(src.primary_time) is date else src.primary_time.value.date()
            tgt_day = tgt.primary_time if type(tgt.primary_time) is date else tgt.primary_time.value.date()
            if src_day > tgt_day:
                issues.append(
                    ScheduleValidationIssue(
                        code="LC_SCHED_CHRONOLOGY",
                        message=(
                            f"Prerequisite event {src.event_id!r} ({src_day}) occurs after "
                            f"dependent event {tgt.event_id!r} ({tgt_day})"
                        ),
                        event_id=tgt.event_id,
                    )
                )

    event_ids = {e.event_id for e in schedule.events}
    for dl in schedule.deadlines:
        if dl.event_id is not None and dl.event_id not in event_ids:
            issues.append(
                ScheduleValidationIssue(
                    code="LC_SCHED_UNKNOWN_DEADLINE_EVENT",
                    message=f"Deadline {dl.deadline_id!r} references unknown event {dl.event_id!r}",
                    event_id=dl.event_id,
                )
            )

    return ScheduleValidationResult(schedule_id=schedule.schedule_id, issues=tuple(issues))
