"""Create a new active schedule and retain predecessor records through supersession."""

from dataclasses import replace
from datetime import date

from ..events.corrections import supersede_event
from ..enums import LifecycleEventStatus
from ..events.ordering import order_events
from ..events.dependencies import DependencyGraph, get_prerequisites
from ..schedules.anchors import AnchorValues, resolve_anchor_date
from ..schedules.deadlines import build_schedule_deadlines
from ..schedules.generator import _calendar_versions
from ..schedules.validation import validate_schedule
from ..schedules.windows import build_schedule_windows
from ..types import LifecycleEventId, LifecycleRevision, _compare_same_precision
from .contract_amendment import amend_obligations, replace_party
from .impact_analysis import preview_amendment
from .types import Amendment, AmendmentKind as Kind, AmendmentResult, LifecycleVersion, as_version


def holiday_amendment(version, calendar_id, calendar_version, **details):
    """Select future schedule events that explicitly use the amended calendar."""
    events = as_version(version).schedule.events
    ids = tuple(e.event_id for e in events if e.calendar_id == calendar_id
                and e.occurred_at is None and not getattr(e.status, "is_terminal", False))
    return Amendment(kind=Kind.HOLIDAY_AMENDMENT, event_ids=ids,
                     changes={"calendar_id": calendar_id, "calendar_version": calendar_version},
                     **details)


def _reschedule(event, graph, current, rules, anchors, calendars):
    matches = [r for r in rules if r.rule_id == event.rule_id] if event.rule_id else [
        r for r in rules if r.event_type == event.event_type
    ]
    if len(matches) != 1 or matches[0].event_type != event.event_type:
        raise ValueError(f"Supply an unambiguous rule or explicit date for {event.event_id}")
    rule = matches[0]
    previous = {}
    for key in get_prerequisites(graph, event.event_id):
        parent = current[key]
        if parent.event_type in previous:
            raise ValueError(f"Ambiguous anchor for {event.event_id}. Supply an explicit date")
        previous[parent.event_type] = parent
    calendar = calendars.get(rule.calendar_id)
    if rule.calendar_id and calendar is None:
        raise ValueError(f"Missing calendar {rule.calendar_id}")
    return resolve_anchor_date(rule, anchors, resolved_by_type=previous, calendar=calendar)[0]


def _changes(event, amendment):
    changes = amendment.changes
    payload = {"amendment_id": amendment.amendment_id, "amendment_kind": amendment.kind.value}
    if amendment.kind == Kind.CORRECTION and event.event_id in amendment.event_ids:
        payload.update(changes.get("payload", {}))
    elif amendment.kind == Kind.NOVATION:
        for name in ("payer_id", "receiver_id", "party_id", "counterparty_id"):
            if name in event.payload:
                payload[name] = replace_party(event.payload[name], changes)
    elif amendment.kind == Kind.PRODUCT_REPLACEMENT:
        payload.update(changes)
    elif amendment.kind == Kind.BENCHMARK_CHANGE and (
        event.event_id in amendment.event_ids or "benchmark_id" in event.payload
        or event.event_type in ("first_fixing", "last_fixing", "fixing", "price_determination",
                                "final_settlement", "daily_settlement", "cash_settlement")
    ):
        if "previous_benchmark_id" not in changes or event.payload.get(
            "benchmark_id", changes["previous_benchmark_id"]
        ) == changes["previous_benchmark_id"]:
            payload["benchmark_id"] = changes["benchmark_id"]
    elif amendment.kind in (Kind.QUANTITY_CHANGE, Kind.PARTIAL_TERMINATION):
        oid = event.payload.get("obligation_id")
        if oid in changes.get("quantities", {}):
            payload["quantity"] = changes["quantities"][oid]
        if oid in changes.get("reductions", {}):
            field = "quantity" if "quantity" in event.payload else "amount"
            if field in event.payload:
                payload[field] = event.payload[field] - changes["reductions"][oid]
                if payload[field] <= 0:
                    raise ValueError("Partial termination would exhaust the event amount")
    if "disruption_evidence" in changes:
        payload["disruption_evidence"] = changes["disruption_evidence"]
    return payload


def regenerate_dependencies(version, amendment, *, rules=(), anchor_values=None,
                            calendars=None, window_rules=(), deadline_rules=()):
    """Return an immutable candidate version. No registry mutation or publication."""
    version = as_version(version)
    impact = preview_amendment(version, amendment)
    schedule = version.schedule
    rules = tuple(rules)
    calendars = calendars or {}
    anchors = anchor_values or AnchorValues()
    current = {e.event_id: e for e in schedule.events}
    graph = DependencyGraph.from_events(schedule.events)
    remap = {k: LifecycleEventId(f"{k}@{amendment.amendment_id}") for k in impact.affected_event_ids}
    cursor = version
    while cursor:
        if set(remap.values()).intersection(e.event_id for e in cursor.schedule.events):
            raise ValueError("Replacement event ID collision")
        cursor = cursor.previous
    changes = amendment.changes
    spec_version = schedule.specification_version
    calendar_versions = dict(schedule.calendar_versions)
    if amendment.kind == Kind.PRODUCT_REPLACEMENT:
        spec_version = changes["specification_version"]
    if amendment.kind == Kind.HOLIDAY_AMENDMENT:
        cid = changes["calendar_id"]
        if cid in calendars and _calendar_versions(calendars).get(cid) != changes["calendar_version"]:
            raise ValueError("Calendar version differs from holiday amendment")
        calendar_versions[cid] = changes["calendar_version"]

    corrections = []
    replacements = {}
    for key in impact.affected_event_ids:
        event = current[key]
        when = amendment.new_dates.get(key, event.scheduled_at)
        if key in impact.requires_dates:
            when = _reschedule(event, graph, current, rules, anchors, calendars)
        if event.scheduled_at is not None and when is not None:
            _compare_same_precision(when, event.scheduled_at, label="replacement")
        if event.occurred_at is not None and when != event.scheduled_at and amendment.kind != Kind.CORRECTION:
            raise ValueError("Cannot reschedule historical occurrences")
        effective = when if event.effective_at is not None and event.effective_at == event.scheduled_at else event.effective_at
        occurred = event.occurred_at
        if amendment.kind == Kind.CORRECTION and key in amendment.event_ids:
            occurred = changes.get("occurred_at", occurred)
        updates = _changes(event, amendment)
        if "source_event_ids" in event.payload:
            updates["source_event_ids"] = tuple(
                str(remap.get(k, k)) for k in event.payload["source_event_ids"]
            )
        correction = supersede_event(
            # A deferral has no authorised replacement date yet.
            event, new_event_id=remap[key], reason=amendment.reason, scheduled_at=when,
            status=(LifecycleEventStatus.DEFERRED if amendment.kind == Kind.DISRUPTION
                    and key in amendment.event_ids and key not in amendment.new_dates else None),
            effective_at=effective, occurred_at=occurred, payload_updates=updates,
            published_at=amendment.published_at, recorded_at=amendment.recorded_at,
        )
        links = tuple(replace(
            link, source_event_id=remap.get(link.source_event_id, link.source_event_id),
            target_event_id=remap.get(link.target_event_id, link.target_event_id),
        ) for link in event.dependency_links)
        replacement = replace(
            correction.replacement_event, dependencies=tuple(remap.get(k, k) for k in event.dependencies),
            dependency_links=links, specification_version=(
                spec_version if amendment.kind == Kind.PRODUCT_REPLACEMENT else event.specification_version
            ),
        )
        current[key] = replacements[key] = replacement
        corrections.append(replace(correction, replacement_event=replacement))

    date_change = bool(amendment.new_dates or impact.requires_dates or "occurred_at" in changes)
    ordered = order_events(current.values())
    windows = schedule.windows
    if date_change and windows:
        rebuilt = build_schedule_windows(ordered, window_rules)
        if {w.window_id for w in rebuilt} != {w.window_id for w in windows}:
            raise ValueError("Supply rules for the schedule windows")
        windows = rebuilt
    deadlines = schedule.deadlines
    if date_change and deadlines and any(d.event_id in remap for d in deadlines):
        rebuilt = build_schedule_deadlines(ordered, deadline_rules, calendars=calendars)
        if {d.deadline_id for d in rebuilt} != {d.deadline_id for d in deadlines}:
            raise ValueError("Supply rules for the schedule deadlines")
        deadlines = rebuilt
    else:
        deadlines = tuple(replace(d, event_id=remap[d.event_id]) if d.event_id in remap else d
                          for d in deadlines)
    by_window = {w.window_id: w for w in windows}
    by_deadline = {d.deadline_id: d for d in deadlines}
    for i, key in enumerate(impact.affected_event_ids):
        event = replacements[key]
        if event.window is None and event.deadline is None:
            continue
        window, deadline = event.window, event.deadline
        if window and date_change:
            if window.window_id not in by_window:
                raise ValueError("Cannot regenerate an unbound event window")
            window = by_window[window.window_id]
        if deadline:
            if deadline.deadline_id in by_deadline:
                deadline = by_deadline[deadline.deadline_id]
            elif date_change:
                raise ValueError("Cannot regenerate an unbound event deadline")
            elif deadline.event_id in remap:
                deadline = replace(deadline, event_id=remap[deadline.event_id])
        rebound = replace(event, window=window, deadline=deadline)
        current[key] = replacements[key] = rebound
        corrections[i] = replace(corrections[i], replacement_event=rebound)
    amended = replace(
        schedule, schedule_id=f"{schedule.schedule_id}@{amendment.amendment_id}",
        events=tuple(current.values()), windows=windows, deadlines=deadlines,
        specification_version=spec_version, calendar_versions=calendar_versions,
        as_of=max((t for t in (schedule.as_of, amendment.recorded_at, amendment.published_at)
                   if t is not None), default=None),
    )
    validate_schedule(amended).raise_if_invalid()
    obligations = amend_obligations(version, amendment, impact, replacements)
    revision = LifecycleRevision(
        revision_id=amendment.amendment_id, lifecycle_id=schedule.lifecycle_id,
        instrument_id=schedule.instrument_id, version=amendment.amendment_id,
        supersedes_revision_id=version.version, affected_event_ids=impact.affected_event_ids,
        changes={"kind": amendment.kind.value, "terms": changes,
                 "targets": tuple(map(str, amendment.event_ids)),
                 "obligations": impact.affected_obligation_ids,
                 "replacement_ids": {str(k): str(v) for k, v in remap.items()}},
        effective_at=amendment.effective_at, published_at=amendment.published_at,
        recorded_at=amendment.recorded_at, reason=amendment.reason,
    )
    candidate = LifecycleVersion(amended, obligations, revision, version)
    return AmendmentResult(version, candidate, impact, tuple(corrections))


def apply_amendment(version, amendment, **regeneration):
    """Apply atomically to an immutable baseline, returning the revision and both versions."""
    return regenerate_dependencies(version, amendment, **regeneration)
