"""Deterministic structural comparison of two lifecycle schedules."""

from __future__ import annotations

from dataclasses import dataclass

from ..events.serialisation import event_fingerprint
from ..types import LifecycleEvent, LifecycleEventId, LifecycleSchedule

__all__ = (
    "ScheduleEventDiff",
    "ScheduleComparisonResult",
    "compare_schedules",
)


@dataclass(frozen=True, slots=True)
class ScheduleEventDiff:
    """Field-level difference for an event present in both schedules."""

    event_id: LifecycleEventId
    baseline: LifecycleEvent
    candidate: LifecycleEvent
    changed_fields: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ScheduleComparisonResult:
    """Structured diff between baseline and candidate schedules."""

    baseline_schedule_id: str
    candidate_schedule_id: str
    added: tuple[LifecycleEvent, ...] = ()
    removed: tuple[LifecycleEvent, ...] = ()
    modified: tuple[ScheduleEventDiff, ...] = ()
    unchanged_ids: tuple[LifecycleEventId, ...] = ()

    @property
    def is_identical(self) -> bool:
        return not self.added and not self.removed and not self.modified


def compare_schedules(
    baseline: LifecycleSchedule,
    candidate: LifecycleSchedule,
) -> ScheduleComparisonResult:
    """Compare ``baseline`` and ``candidate`` deterministically by event_id and content."""
    base_map = {e.event_id: e for e in baseline.events}
    cand_map = {e.event_id: e for e in candidate.events}

    added = tuple(cand_map[eid] for eid in sorted(cand_map.keys() - base_map.keys(), key=str))
    removed = tuple(base_map[eid] for eid in sorted(base_map.keys() - cand_map.keys(), key=str))

    modified: list[ScheduleEventDiff] = []
    unchanged: list[LifecycleEventId] = []
    for eid in sorted(base_map.keys() & cand_map.keys(), key=str):
        b_ev = base_map[eid]
        c_ev = cand_map[eid]
        if event_fingerprint(b_ev) == event_fingerprint(c_ev):
            unchanged.append(eid)
        else:
            changed: list[str] = []
            for attr in (
                "event_type",
                "status",
                "scheduled_at",
                "effective_at",
                "occurred_at",
                "published_at",
                "recorded_at",
                "processed_at",
                "dependencies",
                "supersedes_event_id",
                "payload",
            ):
                if getattr(b_ev, attr) != getattr(c_ev, attr):
                    changed.append(attr)
            modified.append(
                ScheduleEventDiff(
                    event_id=eid,
                    baseline=b_ev,
                    candidate=c_ev,
                    changed_fields=tuple(changed),
                )
            )

    return ScheduleComparisonResult(
        baseline_schedule_id=baseline.schedule_id,
        candidate_schedule_id=candidate.schedule_id,
        added=added,
        removed=removed,
        modified=tuple(modified),
        unchanged_ids=tuple(unchanged),
    )
