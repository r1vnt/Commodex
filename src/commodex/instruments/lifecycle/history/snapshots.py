"""Immutable multidimensional snapshots with historical definition references."""

from dataclasses import dataclass

from ..events.base import get_event_class
from ..events.types import EventClass
from ..obligations.types import LinkedObligation
from ..state import InstrumentState
from ..types import LifecycleEvent, LifecycleId, LifecycleRevision, LifecycleSchedule
from .audit_trail import lifecycle_fingerprint
from .point_in_time import HistoricalReferences, PointInTime, resolve_references
from .reconciliation import obligation_balances, reconcile_state
from .replay import active_events, project_state
from .revisions import schedule_versions


@dataclass(frozen=True, slots=True)
class HistoricalSnapshot:
    lifecycle_id: LifecycleId
    point: PointInTime
    state: InstrumentState
    schedule: LifecycleSchedule | None
    revisions: tuple[LifecycleRevision, ...]
    events: tuple[LifecycleEvent, ...]
    balances: tuple[LinkedObligation, ...]
    references: HistoricalReferences

    @property
    def scheduled_events(self):
        return tuple(e for e in self.events if get_event_class(e) == EventClass.SCHEDULED)

    @property
    def observed_events(self):
        return tuple(e for e in self.events if get_event_class(e) == EventClass.OBSERVED)

    @property
    def fingerprint(self):
        return lifecycle_fingerprint(self)


def create_snapshot(history, effective_at, *, known_at=None, **sources):
    point = PointInTime(effective_at, known_at)
    versions = schedule_versions(history, point)
    schedule = versions[-1].schedule if versions else None
    events = active_events(history, point, schedule)
    balances = obligation_balances(history, effective_at, known_at=known_at)
    state = reconcile_state(project_state(history, events), balances)
    return HistoricalSnapshot(
        history.lifecycle_id, point, state, schedule,
        tuple(v.revision for v in versions if v.revision), events, balances,
        resolve_references(point, schedule, **sources),
    )


@dataclass(frozen=True, slots=True)
class SnapshotComparison:
    added_event_ids: tuple[str, ...]
    removed_event_ids: tuple[str, ...]
    changed_event_ids: tuple[str, ...]
    changed_obligation_ids: tuple[str, ...]
    state_changed: bool
    schedule_changed: bool
    references_changed: bool
    identical: bool


def compare_snapshots(before: HistoricalSnapshot, after: HistoricalSnapshot):
    if (before.lifecycle_id, before.state.instrument_id) != (after.lifecycle_id, after.state.instrument_id):
        raise ValueError("Cannot compare different instrument lifecycles")
    old = {e.event_id: e for e in before.events}
    new = {e.event_id: e for e in after.events}
    def balances(view):
        return {b.obligation_id: (b.obligation, b.status, b.residual) for b in view.balances}
    left, right = balances(before), balances(after)
    return SnapshotComparison(
        tuple(sorted(new.keys() - old.keys())), tuple(sorted(old.keys() - new.keys())),
        tuple(sorted(k for k in old.keys() & new.keys() if old[k] != new[k])),
        tuple(sorted(k for k in left.keys() | right.keys() if left.get(k) != right.get(k))),
        before.state != after.state, before.schedule != after.schedule,
        before.references != after.references, before.fingerprint == after.fingerprint,
    )
