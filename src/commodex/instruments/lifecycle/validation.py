"""Top-level lifecycle validator checking events, dependencies, transitions, and profiles (Section 26)."""

from __future__ import annotations

from collections.abc import Iterable

from .base import BaseLifecycle
from .enums import LifecycleEventStatus
from .exceptions import (
    CircularEventDependencyError,
    DuplicateLifecycleEventError,
    LifecycleValidationError,
    UnsatisfiedEventDependencyError,
)
from .profiles.base import LifecycleProfile
from .types import LifecycleContext, LifecycleEvent, LifecycleSchedule

__all__ = (
    "LifecycleValidator",
    "validate_lifecycle",
    "validate_event_dependencies",
)

_COMPLETED_STATUSES = frozenset(
    {LifecycleEventStatus.OCCURRED.value, LifecycleEventStatus.COMPLETED.value}
)


def validate_event_dependencies(
    events: Iterable[LifecycleEvent],
    *,
    require_completed_prerequisites: bool = True,
) -> None:
    """Validate event ID uniqueness, dependency graph acyclicity, and completion prerequisite satisfaction."""
    by_id: dict[str, LifecycleEvent] = {}
    for ev in events:
        eid = str(ev.event_id)
        if eid in by_id:
            raise DuplicateLifecycleEventError(
                f"Duplicate lifecycle event_id {eid!r}",
                instrument_id=str(ev.instrument_id),
                event_id=eid,
            )
        by_id[eid] = ev

    adj: dict[str, set[str]] = {eid: set() for eid in by_id}
    for eid, ev in by_id.items():
        for prereq in ev.dependencies:
            pid = str(prereq)
            if pid in adj:
                adj[eid].add(pid)

    visiting: set[str] = set()
    visited: set[str] = set()

    def _dfs(node: str) -> None:
        if node in visiting:
            raise CircularEventDependencyError(
                f"Circular lifecycle event dependency detected involving {node!r}",
                event_id=node,
            )
        if node in visited:
            return
        visiting.add(node)
        for prereq in sorted(adj.get(node, ())):
            _dfs(prereq)
        visiting.remove(node)
        visited.add(node)

    for node in sorted(adj):
        _dfs(node)

    if require_completed_prerequisites:
        for eid, ev in by_id.items():
            if str(ev.status) in _COMPLETED_STATUSES:
                for prereq in ev.dependencies:
                    pid = str(prereq)
                    if pid in by_id and str(by_id[pid].status) not in _COMPLETED_STATUSES:
                        raise UnsatisfiedEventDependencyError(
                            f"Completed event {eid!r} has unsatisfied mandatory prerequisite {pid!r} "
                            f"(status={by_id[pid].status!r})",
                            instrument_id=str(ev.instrument_id),
                            event_id=eid,
                        )


def validate_lifecycle(
    target: BaseLifecycle | LifecycleSchedule | Iterable[LifecycleEvent],
    *,
    context: LifecycleContext | None = None,
    profile: LifecycleProfile | None = None,
    strict_required: bool = False,
    require_completed_prerequisites: bool = True,
) -> None:
    """Run full structural, dependency, and optional profile validation on a lifecycle or schedule."""
    if isinstance(target, BaseLifecycle):
        try:
            target.validate(context=context)
        except ValueError as exc:
            msg = str(exc)
            if "Circular" in msg:
                raise CircularEventDependencyError(msg, instrument_id=str(target.instrument_id)) from exc
            if "Duplicate" in msg:
                raise DuplicateLifecycleEventError(msg, instrument_id=str(target.instrument_id)) from exc
            raise LifecycleValidationError(msg, instrument_id=str(target.instrument_id)) from exc
        events = target.get_events()
    elif isinstance(target, LifecycleSchedule):
        events = target.events
    else:
        events = tuple(target)

    validate_event_dependencies(
        events,
        require_completed_prerequisites=require_completed_prerequisites,
    )

    if profile is not None:
        report = profile.validate_lifecycle(events, strict_required=strict_required)
        if not report.valid:
            raise LifecycleValidationError(
                f"Lifecycle failed validation against profile {profile.profile_id!r}: "
                + "; ".join(report.errors)
            )


class LifecycleValidator:
    """Reusable validator object conforming to :class:`LifecycleValidatorProtocol`."""

    def __init__(
        self,
        *,
        profile: LifecycleProfile | None = None,
        strict_required: bool = False,
        require_completed_prerequisites: bool = True,
    ) -> None:
        self.profile = profile
        self.strict_required = strict_required
        self.require_completed_prerequisites = require_completed_prerequisites

    def validate(
        self,
        target: BaseLifecycle | LifecycleSchedule | Iterable[LifecycleEvent],
        context: LifecycleContext | None = None,
    ) -> None:
        validate_lifecycle(
            target,
            context=context,
            profile=self.profile,
            strict_required=self.strict_required,
            require_completed_prerequisites=self.require_completed_prerequisites,
        )
