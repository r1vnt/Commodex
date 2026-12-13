"""Lifecycle status summaries and predicate queries (Section 23)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId
from ..base import BaseLifecycle
from ..enums import LifecycleEventStatus
from ..types import LifecycleState, TemporalPoint, _temporal_point
from .events import LifecycleEventSource, extract_events

__all__ = (
    "LifecycleStatusSummary",
    "get_lifecycle_status",
    "is_instrument_active",
    "is_instrument_complete",
    "is_instrument_terminated",
    "get_event_status_counts",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleStatusSummary:
    """Structured snapshot of an instrument's current or point-in-time lifecycle status."""

    instrument_id: InstrumentId
    state: LifecycleState
    is_active: bool
    is_complete: bool
    is_terminated: bool
    has_outstanding_obligations: bool
    total_events: int
    completed_events: int
    pending_events: int
    failed_events: int
    as_of: TemporalPoint | None = None


def get_event_status_counts(source: LifecycleEventSource) -> dict[LifecycleEventStatus, int]:
    """Count lifecycle events grouped by :class:`LifecycleEventStatus`."""
    counts: dict[LifecycleEventStatus, int] = {}
    for ev in extract_events(source):
        try:
            st = LifecycleEventStatus(ev.status)
        except ValueError:
            continue
        counts[st] = counts.get(st, 0) + 1
    return counts


def get_lifecycle_status(
    lifecycle: BaseLifecycle,
    *,
    as_of: date | datetime | UTCTimestamp | None = None,
) -> LifecycleStatusSummary:
    """Return a consolidated :class:`LifecycleStatusSummary` for ``lifecycle``."""
    if not isinstance(lifecycle, BaseLifecycle):
        raise TypeError("lifecycle must be a BaseLifecycle")
    ref = _temporal_point(as_of, "as_of")
    st = lifecycle.get_state_as_of(ref) if ref is not None else lifecycle.get_state()
    events = lifecycle.get_events()
    completed = sum(
        1
        for ev in events
        if str(ev.status) in {LifecycleEventStatus.OCCURRED.value, LifecycleEventStatus.COMPLETED.value}
    )
    failed = sum(1 for ev in events if str(ev.status) == LifecycleEventStatus.FAILED.value)
    pending = sum(
        1
        for ev in events
        if str(ev.status)
        in {
            LifecycleEventStatus.PROJECTED.value,
            LifecycleEventStatus.SCHEDULED.value,
            LifecycleEventStatus.PENDING.value,
            LifecycleEventStatus.DUE.value,
        }
    )
    outstanding = lifecycle.get_outstanding_obligations()
    return LifecycleStatusSummary(
        instrument_id=lifecycle.instrument_id,
        state=st,
        is_active=lifecycle.is_active(),
        is_complete=lifecycle.is_complete(),
        is_terminated=lifecycle.is_terminated(),
        has_outstanding_obligations=len(outstanding) > 0,
        total_events=len(events),
        completed_events=completed,
        pending_events=pending,
        failed_events=failed,
        as_of=ref,
    )


def is_instrument_active(lifecycle: BaseLifecycle) -> bool:
    """Delegate active-status check to :meth:`BaseLifecycle.is_active`."""
    if not isinstance(lifecycle, BaseLifecycle):
        raise TypeError("lifecycle must be a BaseLifecycle")
    return lifecycle.is_active()


def is_instrument_complete(lifecycle: BaseLifecycle) -> bool:
    """Delegate completion check to :meth:`BaseLifecycle.is_complete`."""
    if not isinstance(lifecycle, BaseLifecycle):
        raise TypeError("lifecycle must be a BaseLifecycle")
    return lifecycle.is_complete()


def is_instrument_terminated(lifecycle: BaseLifecycle) -> bool:
    """Delegate termination check to :meth:`BaseLifecycle.is_terminated`."""
    if not isinstance(lifecycle, BaseLifecycle):
        raise TypeError("lifecycle must be a BaseLifecycle")
    return lifecycle.is_terminated()
