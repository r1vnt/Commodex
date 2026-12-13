"""Scope a revision using the existing lifecycle dependency graph."""

from dataclasses import dataclass

from ..enums import LifecycleEventStatus as Status
from ..events.dependencies import DependencyGraph, get_dependants, topological_sort
from ..schedules.comparison import ScheduleComparisonResult, compare_schedules
from .types import AmendmentImpact, AmendmentKind as Kind, as_version
from .validation import _validate_terms


def preview_amendment(version, amendment) -> AmendmentImpact:
    version = as_version(version)
    _validate_terms(version, amendment)
    events = {e.event_id: e for e in version.schedule.events}
    graph = DependencyGraph.from_events(version.schedule.events)
    affected = set(amendment.event_ids)
    for root in amendment.event_ids:
        affected.update(get_dependants(graph, root, transitive=True))
    if not graph.nodes.issubset(events) or not affected.issuperset(amendment.new_dates):
        raise ValueError("Unknown or unrelated event in amendment")
    ordered = tuple(key for key in topological_sort(graph) if key in affected)
    linked = {link.obligation.obligation_id for link in version.obligations
              if affected.intersection(link.event_ids)}
    obligations = linked.copy()
    for key in ordered:
        event = events[key]
        payload = event.payload
        if payload.get("obligation_id"):
            obligations.add(str(payload["obligation_id"]))
        ids = payload.get("obligation_ids", ())
        if isinstance(ids, (str, bytes)):
            raise TypeError("obligation_ids must be a collection")
        obligations.update(str(x) for x in ids)
    for field in ("quantities", "reductions"):
        if not linked.issuperset(amendment.changes.get(field, {})):
            raise ValueError("Obligation outside amendment scope")
    if amendment.kind == Kind.NOVATION:
        old = amendment.changes["old_party_id"]
        parties = {party for link in version.obligations if link.obligation.obligation_id in linked
                   for party in (link.obligation.payer_id, link.obligation.receiver_id)}
        parties.update(events[k].payload[name] for k in ordered
                       for name in ("party_id", "counterparty_id", "payer_id", "receiver_id")
                       if name in events[k].payload)
        if old not in parties:
            raise ValueError("Party is not present in the affected contract terms")
    drivers = set(amendment.new_dates)
    if amendment.kind == Kind.HOLIDAY_AMENDMENT or "occurred_at" in amendment.changes:
        drivers.update(amendment.event_ids)
    recalculate = set()
    for key in drivers:
        recalculate.update(get_dependants(graph, key, transitive=True))
    if amendment.kind == Kind.HOLIDAY_AMENDMENT:
        recalculate.update(amendment.event_ids)
    for key in ordered:
        if key in amendment.event_ids and amendment.kind == Kind.CORRECTION:
            continue
        if events[key].occurred_at is not None or events[key].status in (
            Status.COMPLETED, Status.OCCURRED, Status.CANCELLED, Status.FAILED, Status.SUPERSEDED
        ):
            raise ValueError(f"Historical dependant {key} requires explicit correction")
    required = tuple(key for key in ordered if key in recalculate and key not in amendment.new_dates
                     and events[key].scheduled_at is not None and events[key].occurred_at is None)
    return AmendmentImpact(ordered, tuple(sorted(obligations)), required)


def get_affected_events(version, amendment):
    return preview_amendment(version, amendment).affected_event_ids


def get_affected_obligations(version, amendment):
    return preview_amendment(version, amendment).affected_obligation_ids


@dataclass(frozen=True, slots=True)
class VersionComparison:
    schedule: ScheduleComparisonResult
    changed_obligation_ids: tuple[str, ...]
    supersessions: tuple[tuple[str, str], ...]

    @property
    def is_identical(self):
        return self.schedule.is_identical and not self.changed_obligation_ids


def compare_lifecycle_versions(baseline, candidate):
    before, after = as_version(baseline), as_version(candidate)
    if (before.schedule.lifecycle_id, before.schedule.instrument_id) != (
        after.schedule.lifecycle_id, after.schedule.instrument_id
    ):
        raise ValueError("Cannot compare unrelated lifecycles")
    left = {x.obligation.obligation_id: x.obligation for x in before.obligations}
    right = {x.obligation.obligation_id: x.obligation for x in after.obligations}
    diff = compare_schedules(before.schedule, after.schedule)
    ancestry = {}
    cursor = after
    while cursor:
        ancestry.update({e.event_id: e.supersedes_event_id for e in cursor.schedule.events
                         if e.supersedes_event_id})
        cursor = cursor.previous
    baseline_ids = {e.event_id for e in before.schedule.events}
    pairs = []
    for event in diff.added:
        previous = event.supersedes_event_id
        seen = set()
        while previous and previous not in baseline_ids:
            if previous in seen:
                raise ValueError("Circular event supersession")
            seen.add(previous)
            previous = ancestry.get(previous)
        if previous:
            pairs.append((previous, event.event_id))
    return VersionComparison(
        diff, tuple(sorted(k for k in left.keys() | right.keys() if left.get(k) != right.get(k))),
        tuple(pairs),
    )
