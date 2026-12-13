"""Common abstract interfaces and behavioural guarantees for instrument lifecycles.

Reuses the immutable record types from :mod:`commodex.instruments.lifecycle.types`
and defines:
- :class:`BaseLifecycle`: abstract immutable base providing validation, event
  querying, dependency inspection, point-in-time state reconstruction,
  next/previous event lookup, lifecycle status predicates, outstanding
  obligations, and deterministic SHA-256 fingerprinting.
- :class:`InstrumentLifecycle`: concrete immutable implementation of
  :class:`BaseLifecycle`.
- :class:`LifecycleProcessor`: event-type-scoped abstract processor interface
  that avoids forcing heterogeneous events (e.g., scheduled fixing vs. option
  exercise vs. physical delivery) into identical processing inputs.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any

from ...core.calendar.lifecycle.types import content_hash as _lifecycle_hash
from ...core.calendar.types import UTCTimestamp
from ..specifications.identifiers import InstrumentId, SpecificationVersion, _text
from ..specifications.types import SpecificationReference
from .enums import (
    CalendarLifecycleState,
    ContractEventType,
    EventRelationship,
    EventResolutionStatus,
    LifecycleCompleteness,
    LifecycleEventStatus,
    LifecycleEventType,
)
from .types import (
    LifecycleContext,
    LifecycleDependency,
    LifecycleEvent,
    LifecycleEventId,
    LifecycleId,
    LifecycleMetadata,
    LifecycleResult,
    LifecycleRevision,
    LifecycleRule,
    LifecycleSchedule,
    LifecycleSnapshot,
    LifecycleState,
    LifecycleTransition,
    TemporalPoint,
    _coerce_enum_or_str,
    _coerce_event_status,
    _coerce_event_type,
    _event_sort_key,
    _temporal_point,
    _utc_instant,
)

__all__ = (
    # Re-exported shared lifecycle types
    "LifecycleEvent",
    "LifecycleSchedule",
    "LifecycleRule",
    "LifecycleTransition",
    "LifecycleResult",
    "LifecycleSnapshot",
    # Base lifecycle & processor interfaces
    "BaseLifecycle",
    "InstrumentLifecycle",
    "LifecycleProcessor",
)

_COMPLETED_EVENT_STATUSES: frozenset[str] = frozenset(
    {
        LifecycleEventStatus.OCCURRED.value,
        LifecycleEventStatus.COMPLETED.value,
    }
)
_INACTIVE_EVENT_STATUSES: frozenset[str] = frozenset(
    {
        LifecycleEventStatus.COMPLETED.value,
        LifecycleEventStatus.FAILED.value,
        LifecycleEventStatus.CANCELLED.value,
        LifecycleEventStatus.SUPERSEDED.value,
        LifecycleEventStatus.NOT_APPLICABLE.value,
        EventResolutionStatus.CANCELLED.value,
        EventResolutionStatus.WITHDRAWN.value,
    }
)
_COMPLETION_EVENT_TYPES: frozenset[str] = frozenset(
    {
        LifecycleEventType.DISCHARGE.value,
        LifecycleEventType.COMPLETION.value,
        LifecycleEventType.ARCHIVAL.value,
    }
)
_TERMINATION_EVENT_TYPES: frozenset[str] = frozenset(
    {
        LifecycleEventType.EARLY_TERMINATION.value,
        LifecycleEventType.CANCELLATION.value,
        LifecycleEventType.DEFAULT.value,
        LifecycleEventType.NATURAL_TERMINATION.value,
    }
)
_COMPLETED_STATES: frozenset[str] = frozenset({"completed", "discharged", "archived"})
_TERMINATED_STATES: frozenset[str] = frozenset(
    {
        "terminated",
        "cancelled",
        "defaulted",
        CalendarLifecycleState.EXPIRED.value,
        CalendarLifecycleState.DELISTED.value,
    }
)
_SETTLED_OBLIGATION_STATUSES: frozenset[str] = frozenset(
    {"settled", "discharged", "completed", "cancelled", "waived", "void", "superseded"}
)


def _str_value(val: Any) -> str:
    return str(val.value if isinstance(val, Enum) else val).lower()


def _compare_temporal_for_query(
    event_time: TemporalPoint,
    reference_time: TemporalPoint,
) -> int:
    """Compare event time against a query reference without inventing midnight on date-only events."""
    ev_is_date = type(event_time) is date
    ref_is_date = type(reference_time) is date
    if ev_is_date and ref_is_date:
        return -1 if event_time < reference_time else (1 if event_time > reference_time else 0)
    if not ev_is_date and not ref_is_date:
        return -1 if event_time < reference_time else (1 if event_time > reference_time else 0)
    # Cross-precision comparison uses civil date only (preserving date-only granularity)
    ev_day = event_time if ev_is_date else event_time.value.date()
    ref_day = reference_time if ref_is_date else reference_time.value.date()
    return -1 if ev_day < ref_day else (1 if ev_day > ref_day else 0)


def _transition_visible_at(
    transition: LifecycleTransition,
    cutoff: TemporalPoint,
) -> bool:
    for ts in (transition.recorded_at, transition.occurred_at, transition.effective_at):
        if ts is None:
            continue
        if _compare_temporal_for_query(ts, cutoff) > 0:
            return False
    return True


def _is_obligation_outstanding(obligation: object) -> bool:
    if getattr(obligation, "is_discharged", False) is True:
        return False
    status = getattr(obligation, "status", None)
    if status is not None and _str_value(status) in _SETTLED_OBLIGATION_STATUSES:
        return False
    return True


@dataclass(frozen=True, kw_only=True)
class BaseLifecycle(ABC):
    """Common abstract interface and behavioural guarantees for instrument lifecycles.

    Subclasses may add instrument-specific validation rules in :meth:`_validate_subclass`
    without reimplementing core event ordering, dependency cycle checks, point-in-time
    state reconstruction, or deterministic fingerprinting.
    """

    lifecycle_id: LifecycleId
    instrument_id: InstrumentId
    version: str = "1.0.0"
    specification_reference: SpecificationReference | None = None
    specification_version: SpecificationVersion | None = None
    initial_state: CalendarLifecycleState | str = CalendarLifecycleState.ANNOUNCED
    events: tuple[LifecycleEvent, ...] = ()
    transitions: tuple[LifecycleTransition, ...] = ()
    revisions: tuple[LifecycleRevision, ...] = ()
    obligations: tuple[object, ...] = ()
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "lifecycle_id", LifecycleId(self.lifecycle_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "version", _text(self.version, "version"))
        if self.specification_reference is not None and not isinstance(
            self.specification_reference, SpecificationReference
        ):
            raise TypeError("specification_reference must be a SpecificationReference or None")
        if self.specification_version is not None:
            object.__setattr__(
                self,
                "specification_version",
                SpecificationVersion(self.specification_version),
            )
        object.__setattr__(
            self,
            "initial_state",
            _coerce_enum_or_str(self.initial_state, CalendarLifecycleState, "initial_state"),
        )

        ev_tuple = tuple(self.events)
        if any(not isinstance(e, LifecycleEvent) for e in ev_tuple):
            raise TypeError("events must contain LifecycleEvent instances")
        object.__setattr__(self, "events", tuple(sorted(ev_tuple, key=_event_sort_key)))

        tr_tuple = tuple(self.transitions)
        if any(not isinstance(t, LifecycleTransition) for t in tr_tuple):
            raise TypeError("transitions must contain LifecycleTransition instances")
        object.__setattr__(self, "transitions", tr_tuple)

        rev_tuple = tuple(self.revisions)
        if any(not isinstance(r, LifecycleRevision) for r in rev_tuple):
            raise TypeError("revisions must contain LifecycleRevision instances")
        object.__setattr__(self, "revisions", rev_tuple)

        from .obligations.types import LinkedObligation, ObligationState

        if isinstance(self.obligations, ObligationState) and self.obligations.instrument_id != self.instrument_id:
            raise ValueError("Obligation state belongs to another instrument")
        obligations = tuple(self.obligations)
        linked = tuple(o for o in obligations if isinstance(o, LinkedObligation))
        if linked:
            ObligationState(self.instrument_id, linked)
        object.__setattr__(self, "obligations", obligations)
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    @abstractmethod
    def _validate_subclass(self, context: LifecycleContext | None = None) -> None:
        """Subclass-specific structural or contractual validation hook."""

    def validate(self, context: LifecycleContext | None = None) -> None:
        """Validate event identity uniqueness, dependency/supersession acyclicity, and transitions."""
        if context is not None and not isinstance(context, LifecycleContext):
            raise TypeError("context must be a LifecycleContext or None")

        seen: dict[LifecycleEventId, LifecycleEvent] = {}
        for ev in self.events:
            if ev.event_id in seen:
                raise ValueError(f"Duplicate lifecycle event_id {ev.event_id!r}")
            if ev.instrument_id != self.instrument_id:
                raise ValueError(
                    f"Event {ev.event_id!r} targets instrument {ev.instrument_id!r}, "
                    f"expected {self.instrument_id!r}"
                )
            seen[ev.event_id] = ev

        # Build dependency adjacency map and verify no dependency cycles exist
        adjacency: dict[LifecycleEventId, set[LifecycleEventId]] = {eid: set() for eid in seen}
        for dep in self.get_dependencies():
            if dep.target_event_id in adjacency and dep.source_event_id in seen:
                adjacency[dep.target_event_id].add(dep.source_event_id)

        visiting: set[LifecycleEventId] = set()
        visited: set[LifecycleEventId] = set()

        def _dfs(node: LifecycleEventId) -> None:
            if node in visiting:
                raise ValueError(f"Circular lifecycle event dependency detected involving {node!r}")
            if node in visited:
                return
            visiting.add(node)
            for prereq in sorted(adjacency.get(node, ()), key=str):
                _dfs(prereq)
            visiting.remove(node)
            visited.add(node)

        for eid in sorted(seen, key=str):
            _dfs(eid)

        # Verify supersession chain has no cycles
        for ev in self.events:
            cursor = ev.supersedes_event_id
            chain: set[LifecycleEventId] = {ev.event_id}
            while cursor is not None:
                if cursor in chain:
                    raise ValueError(f"Circular event supersession chain involving {cursor!r}")
                chain.add(cursor)
                parent = seen.get(cursor)
                cursor = parent.supersedes_event_id if parent is not None else None

        # Verify transitions target this lifecycle/instrument and known trigger events
        for tr in self.transitions:
            if tr.lifecycle_id != self.lifecycle_id:
                raise ValueError(
                    f"Transition {tr.transition_id!r} belongs to lifecycle {tr.lifecycle_id!r}, "
                    f"expected {self.lifecycle_id!r}"
                )
            if tr.instrument_id != self.instrument_id:
                raise ValueError(
                    f"Transition {tr.transition_id!r} belongs to instrument {tr.instrument_id!r}, "
                    f"expected {self.instrument_id!r}"
                )
            if tr.trigger_event_id is not None and tr.trigger_event_id not in seen:
                raise ValueError(
                    f"Transition {tr.transition_id!r} references unknown trigger_event_id {tr.trigger_event_id!r}"
                )

        self._validate_subclass(context)

    # ------------------------------------------------------------------
    # Event & dependency queries
    # ------------------------------------------------------------------

    def get_events(
        self,
        *,
        event_type: LifecycleEventType | ContractEventType | str | None = None,
        status: LifecycleEventStatus | EventResolutionStatus | str | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        """Return deterministically ordered events filtered optionally by type, status, and point-in-time."""
        target_type = _coerce_event_type(event_type) if event_type is not None else None
        target_status = _coerce_event_status(status) if status is not None else None
        out: list[LifecycleEvent] = []
        for ev in self.events:
            if target_type is not None and ev.event_type != target_type:
                continue
            if target_status is not None and ev.status != target_status:
                continue
            if as_of is not None and not ev.is_known_at(as_of):
                continue
            out.append(ev)
        return tuple(out)

    def get_dependencies(
        self,
        event_id: LifecycleEventId | str | None = None,
    ) -> tuple[LifecycleDependency, ...]:
        """Return all directed event dependency relationships, optionally scoped to one event."""
        target_id = LifecycleEventId(event_id) if event_id is not None else None
        deps: list[LifecycleDependency] = []
        seen_pairs: set[tuple[LifecycleEventId, LifecycleEventId, str]] = set()
        for ev in self.events:
            if target_id is not None and ev.event_id != target_id:
                continue
            for link in ev.dependency_links:
                key = (link.source_event_id, link.target_event_id, _str_value(link.relationship))
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    deps.append(link)
            for prereq_id in ev.dependencies:
                key = (prereq_id, ev.event_id, EventRelationship.SAME_CONTRACT.value)
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    deps.append(
                        LifecycleDependency(
                            source_event_id=prereq_id,
                            target_event_id=ev.event_id,
                            relationship=EventRelationship.SAME_CONTRACT,
                        )
                    )
        return tuple(deps)

    # ------------------------------------------------------------------
    # State & point-in-time reconstruction
    # ------------------------------------------------------------------

    def _build_state(
        self,
        *,
        visible_events: tuple[LifecycleEvent, ...],
        visible_transitions: tuple[LifecycleTransition, ...],
        as_of: UTCTimestamp | None,
    ) -> LifecycleState:
        current = visible_transitions[-1].to_state if visible_transitions else self.initial_state
        effective_at = visible_transitions[-1].effective_at if visible_transitions else None
        entered_at = (
            visible_transitions[-1].occurred_at or visible_transitions[-1].effective_at
            if visible_transitions
            else None
        )
        active_ids: list[LifecycleEventId] = []
        completed_ids: list[LifecycleEventId] = []
        pending_ids: list[LifecycleEventId] = []
        for ev in visible_events:
            st = _str_value(ev.status)
            if st in _COMPLETED_EVENT_STATUSES:
                completed_ids.append(ev.event_id)
            elif st in _INACTIVE_EVENT_STATUSES:
                continue
            elif st in {LifecycleEventStatus.DUE.value, LifecycleEventStatus.PARTIALLY_COMPLETED.value, LifecycleEventStatus.DISPUTED.value}:
                active_ids.append(ev.event_id)
            else:
                pending_ids.append(ev.event_id)
        return LifecycleState(
            lifecycle_id=self.lifecycle_id,
            instrument_id=self.instrument_id,
            state=current,
            as_of=as_of,
            effective_at=effective_at,
            entered_at=entered_at,
            active_event_ids=tuple(active_ids),
            completed_event_ids=tuple(completed_ids),
            pending_event_ids=tuple(pending_ids),
            specification_version=self.specification_version,
            metadata=self.metadata,
        )

    def get_state(self) -> LifecycleState:
        """Return the current lifecycle state based on all recorded events and transitions."""
        return self._build_state(
            visible_events=self.events,
            visible_transitions=self.transitions,
            as_of=None,
        )

    def get_state_as_of(
        self,
        as_of: date | datetime | UTCTimestamp | None = None,
        *,
        effective_at: date | datetime | UTCTimestamp | None = None,
    ) -> LifecycleState:
        """Reconstruct historical lifecycle state using separate valid-time (``effective_at``) and knowledge-time (``as_of``)."""
        if as_of is None and effective_at is None:
            return self.get_state()
        knowledge_cutoff = _temporal_point(as_of, "as_of") if as_of is not None else _temporal_point(effective_at, "effective_at")
        assert knowledge_cutoff is not None
        valid_cutoff = _temporal_point(effective_at, "effective_at") if effective_at is not None else knowledge_cutoff
        assert valid_cutoff is not None

        as_of_utc = (
            _utc_instant(as_of, "as_of")
            if as_of is not None and type(as_of) is not date
            else (_utc_instant(effective_at, "effective_at") if effective_at is not None and type(effective_at) is not date else None)
        )
        vis_events = self.get_events(as_of=knowledge_cutoff)
        if effective_at is not None:
            filtered_events: list[LifecycleEvent] = []
            for ev in vis_events:
                ev_eff = ev.occurred_at or ev.effective_at or ev.scheduled_at
                if ev_eff is None or _compare_temporal_for_query(ev_eff, valid_cutoff) <= 0:
                    filtered_events.append(ev)
            vis_events = tuple(filtered_events)

        vis_transitions = tuple(
            tr
            for tr in self.transitions
            if _transition_visible_at(tr, knowledge_cutoff)
            and (
                tr.effective_at is None
                or _compare_temporal_for_query(tr.effective_at, valid_cutoff) <= 0
            )
        )
        return self._build_state(
            visible_events=vis_events,
            visible_transitions=vis_transitions,
            as_of=as_of_utc,
        )

    # ------------------------------------------------------------------
    # Section 28 convenience date & upcoming event queries
    # ------------------------------------------------------------------

    def _milestone_date(self, event_type: LifecycleEventType, *, prefer_latest: bool = False) -> TemporalPoint | None:
        matches = [
            ev
            for ev in self.events
            if ev.event_type == event_type or _str_value(ev.event_type) == event_type.value
        ]
        if not matches:
            return None
        chosen = matches[-1] if prefer_latest else matches[0]
        return chosen.occurred_at or chosen.effective_at or chosen.scheduled_at

    def get_first_trade_date(self) -> TemporalPoint | None:
        """Return the instrument's first trading date/timestamp."""
        return self._milestone_date(LifecycleEventType.FIRST_TRADE)

    def get_first_notice_date(self) -> TemporalPoint | None:
        """Return the instrument's first notice date/timestamp."""
        return self._milestone_date(LifecycleEventType.FIRST_NOTICE)

    def get_last_trade_date(self) -> TemporalPoint | None:
        """Return the instrument's last trading date/timestamp."""
        return self._milestone_date(LifecycleEventType.LAST_TRADE, prefer_latest=True)

    def get_expiry_date(self) -> TemporalPoint | None:
        """Return the instrument's contractual expiry date/timestamp."""
        return self._milestone_date(LifecycleEventType.EXPIRY, prefer_latest=True)

    def get_first_delivery_date(self) -> TemporalPoint | None:
        """Return the instrument's first delivery date/timestamp."""
        return self._milestone_date(LifecycleEventType.FIRST_DELIVERY) or self._milestone_date(
            LifecycleEventType.DELIVERY_START
        )

    def get_last_delivery_date(self) -> TemporalPoint | None:
        """Return the instrument's last delivery date/timestamp."""
        return self._milestone_date(LifecycleEventType.LAST_DELIVERY, prefer_latest=True) or self._milestone_date(
            LifecycleEventType.DELIVERY_END, prefer_latest=True
        )

    def get_final_settlement_date(self) -> TemporalPoint | None:
        """Return the instrument's final settlement date/timestamp."""
        return self._milestone_date(LifecycleEventType.FINAL_SETTLEMENT, prefer_latest=True)

    def get_upcoming_events(
        self,
        *,
        start: date | datetime | UTCTimestamp,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        """Return active events scheduled between ``start`` and optional ``end``."""
        st = _temporal_point(start, "start")
        en = _temporal_point(end, "end") if end is not None else None
        assert st is not None
        out: list[LifecycleEvent] = []
        for ev in self.get_events(as_of=as_of):
            if _str_value(ev.status) in _INACTIVE_EVENT_STATUSES or _str_value(ev.status) in _COMPLETED_EVENT_STATUSES:
                continue
            pt = ev.scheduled_at or ev.effective_at or ev.occurred_at
            if pt is None:
                continue
            if _compare_temporal_for_query(pt, st) < 0:
                continue
            if en is not None and _compare_temporal_for_query(pt, en) > 0:
                continue
            out.append(ev)
        return tuple(out)

    # ------------------------------------------------------------------
    # Temporal navigation (next / previous event)
    # ------------------------------------------------------------------

    def get_next_event(
        self,
        reference_time: date | datetime | UTCTimestamp,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
        include_equal: bool = False,
        exclude_terminal: bool = True,
    ) -> LifecycleEvent | None:
        """Return the earliest event occurring after (or at) ``reference_time``."""
        ref = _temporal_point(reference_time, "reference_time")
        assert ref is not None
        for ev in self.get_events(as_of=as_of):
            if exclude_terminal and _str_value(ev.status) in _INACTIVE_EVENT_STATUSES:
                continue
            pt = ev.primary_time
            if pt is None:
                continue
            cmp = _compare_temporal_for_query(pt, ref)
            if cmp > 0 or (include_equal and cmp == 0):
                return ev
        return None

    def get_previous_event(
        self,
        reference_time: date | datetime | UTCTimestamp,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
        include_equal: bool = False,
        exclude_cancelled: bool = True,
    ) -> LifecycleEvent | None:
        """Return the most recent event occurring before (or at) ``reference_time``."""
        ref = _temporal_point(reference_time, "reference_time")
        assert ref is not None
        candidate: LifecycleEvent | None = None
        for ev in self.get_events(as_of=as_of):
            if exclude_cancelled and _str_value(ev.status) in {
                LifecycleEventStatus.CANCELLED.value,
                LifecycleEventStatus.SUPERSEDED.value,
                EventResolutionStatus.CANCELLED.value,
                EventResolutionStatus.WITHDRAWN.value,
            }:
                continue
            pt = ev.primary_time
            if pt is None:
                continue
            cmp = _compare_temporal_for_query(pt, ref)
            if cmp < 0 or (include_equal and cmp == 0):
                candidate = ev
        return candidate

    # ------------------------------------------------------------------
    # Status predicates & obligations
    # ------------------------------------------------------------------

    def is_complete(self, as_of: date | datetime | UTCTimestamp | None = None) -> bool:
        """Return True if the instrument lifecycle has reached contractual completion/discharge."""
        if self.get_outstanding_obligations(as_of=as_of):
            return False
        state = self.get_state_as_of(as_of) if as_of is not None else self.get_state()
        if _str_value(state.state) in _COMPLETED_STATES:
            return True
        events = self.get_events(as_of=as_of)
        cutoff = _temporal_point(as_of, "as_of")
        return any(
            _str_value(e.event_type) in _COMPLETION_EVENT_TYPES and _str_value(e.status) in _COMPLETED_EVENT_STATUSES
            and (cutoff is None or (e.occurred_at is not None and
                                   _compare_temporal_for_query(e.occurred_at, cutoff) <= 0))
            for e in events
        )

    def is_terminated(self, as_of: date | datetime | UTCTimestamp | None = None) -> bool:
        """Return True if the instrument lifecycle has been terminated, cancelled, defaulted, or delisted."""
        state = self.get_state_as_of(as_of) if as_of is not None else self.get_state()
        if _str_value(state.state) in _TERMINATED_STATES:
            return True
        events = self.get_events(as_of=as_of)
        return any(
            _str_value(e.event_type) in _TERMINATION_EVENT_TYPES and _str_value(e.status) in _COMPLETED_EVENT_STATUSES
            for e in events
        )

    def is_active(self, as_of: date | datetime | UTCTimestamp | None = None) -> bool:
        """Return True when the lifecycle is neither complete nor terminated."""
        return not self.is_complete(as_of=as_of) and not self.is_terminated(as_of=as_of)

    def get_outstanding_obligations(
        self,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[object, ...]:
        """Return contractual obligations that have not yet been discharged or settled."""
        from .obligations.types import LinkedObligation

        if as_of is not None:
            cutoff = _temporal_point(as_of, "as_of")
            assert cutoff is not None
            out: list[object] = []
            for ob in self.obligations:
                if isinstance(ob, LinkedObligation):
                    visible = ob.at(cutoff)
                    if visible is not None and not visible.status.resolved:
                        out.append(visible)
                    continue
                if not _is_obligation_outstanding(ob):
                    continue
                created = getattr(ob, "recorded_at", None) or getattr(ob, "published_at", None)
                if created is not None:
                    created_pt = _temporal_point(created, "obligation timestamp")
                    if created_pt is not None and _compare_temporal_for_query(created_pt, cutoff) > 0:
                        continue
                out.append(ob)
            return tuple(out)
        return tuple(ob for ob in self.obligations if _is_obligation_outstanding(ob))

    # ------------------------------------------------------------------
    # Fingerprinting & snapshot / schedule projections
    # ------------------------------------------------------------------

    def fingerprint(self) -> str:
        """Compute deterministic SHA-256 content hash for caching and historical reproducibility."""
        payload = {
            "lifecycle_id": str(self.lifecycle_id),
            "instrument_id": str(self.instrument_id),
            "version": self.version,
            "specification_version": str(self.specification_version) if self.specification_version else None,
            "initial_state": _str_value(self.initial_state),
            "events": [
                (
                    str(e.event_id),
                    _str_value(e.event_type),
                    _str_value(e.status),
                    {k: (v.isoformat() if v is not None else None) for k, v in e.timestamps.items()},
                    tuple(str(d) for d in e.dependencies),
                    str(e.supersedes_event_id) if e.supersedes_event_id else None,
                )
                for e in self.events
            ],
            "transitions": [
                (
                    t.transition_id,
                    _str_value(t.from_state),
                    _str_value(t.to_state),
                    str(t.trigger_event_id) if t.trigger_event_id else None,
                    t.effective_at.isoformat() if t.effective_at is not None else None,
                )
                for t in self.transitions
            ],
            "revisions": [(r.revision_id, r.version) for r in self.revisions],
        }
        from .obligations.types import LinkedObligation

        linked = tuple(o for o in self.obligations if isinstance(o, LinkedObligation))
        if linked:
            from .obligations.base import fingerprint_terms

            payload["linked_obligations"] = tuple(fingerprint_terms(o) for o in linked)
        return _lifecycle_hash(payload)

    def to_schedule(
        self,
        schedule_id: str,
        *,
        as_of: datetime | UTCTimestamp | None = None,
        completeness: LifecycleCompleteness = LifecycleCompleteness.COMPLETE,
    ) -> LifecycleSchedule:
        """Project this lifecycle's events into an immutable :class:`LifecycleSchedule`."""
        return LifecycleSchedule(
            schedule_id=schedule_id,
            lifecycle_id=self.lifecycle_id,
            instrument_id=self.instrument_id,
            events=self.get_events(as_of=as_of),
            as_of=as_of,
            specification_version=self.specification_version,
            completeness=completeness,
            metadata=self.metadata,
        )

    def to_snapshot(
        self,
        snapshot_id: str,
        *,
        as_of: datetime | UTCTimestamp,
        captured_at: datetime | UTCTimestamp | None = None,
    ) -> LifecycleSnapshot:
        """Capture an immutable fingerprinted :class:`LifecycleSnapshot` as of ``as_of``."""
        as_of_ts = _utc_instant(as_of, "as_of")
        assert as_of_ts is not None
        return LifecycleSnapshot(
            snapshot_id=snapshot_id,
            lifecycle_id=self.lifecycle_id,
            instrument_id=self.instrument_id,
            state=self.get_state_as_of(as_of_ts),
            as_of=as_of_ts,
            events=self.get_events(as_of=as_of_ts),
            transitions=tuple(tr for tr in self.transitions if _transition_visible_at(tr, as_of_ts)),
            revisions=self.revisions,
            captured_at=captured_at,
            specification_version=self.specification_version,
            metadata=self.metadata,
        )


@dataclass(frozen=True, kw_only=True)
class InstrumentLifecycle(BaseLifecycle):
    """Concrete immutable commodity instrument lifecycle."""

    def _validate_subclass(self, context: LifecycleContext | None = None) -> None:
        return None


class LifecycleProcessor(ABC):
    """Event-type-scoped abstract processor interface.

    Deliberately avoids forcing heterogeneous events (scheduled benchmark
    fixing, option exercise, physical delivery, invoicing) into a single
    uniform input schema. Each concrete processor declares the event types it
    handles and validates its own required inputs.
    """

    @abstractmethod
    def supported_event_types(self) -> frozenset[LifecycleEventType]:
        """Return the set of :class:`LifecycleEventType` values handled by this processor."""

    def can_process(self, event: LifecycleEvent) -> bool:
        """Return True if this processor is registered to handle ``event``."""
        if not isinstance(event, LifecycleEvent):
            raise TypeError("event must be a LifecycleEvent")
        return event.event_type in self.supported_event_types()

    def validate_inputs(
        self,
        event: LifecycleEvent,
        inputs: Mapping[str, object],
        context: LifecycleContext | None = None,
    ) -> None:
        """Validate event-specific inputs before processing (override in concrete processors)."""
        if not self.can_process(event):
            raise ValueError(
                f"{type(self).__name__} cannot process event type {event.event_type!r}"
            )
        if not isinstance(inputs, Mapping):
            raise TypeError("inputs must be a mapping")

    @abstractmethod
    def process_event(
        self,
        lifecycle: BaseLifecycle,
        event: LifecycleEvent,
        *,
        inputs: Mapping[str, object] | None = None,
        context: LifecycleContext | None = None,
    ) -> LifecycleResult:
        """Process ``event`` against ``lifecycle`` with event-specific ``inputs`` without mutating ``lifecycle``."""
