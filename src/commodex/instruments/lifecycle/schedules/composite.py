"""Composite schedule merging with deterministic ordering and conflict handling."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from ...specifications.identifiers import InstrumentId
from ..enums import LifecycleCompleteness
from ..events.ordering import EventOrderingPolicy, order_events
from ..events.serialisation import event_fingerprint
from ..types import (
    LifecycleDeadline,
    LifecycleEvent,
    LifecycleEventId,
    LifecycleId,
    LifecycleMetadata,
    LifecycleSchedule,
    LifecycleWindow,
)

__all__ = ("merge_schedules",)


def merge_schedules(
    schedules: Iterable[LifecycleSchedule],
    *,
    schedule_id: str,
    lifecycle_id: LifecycleId | str | None = None,
    instrument_id: InstrumentId | str | None = None,
    conflict_policy: Literal["raise", "prefer_first", "prefer_last"] = "raise",
    ordering_policy: EventOrderingPolicy | None = None,
    metadata: LifecycleMetadata | None = None,
) -> LifecycleSchedule:
    """Merge multiple partial :class:`LifecycleSchedule` objects into one deterministically ordered schedule."""
    sched_tuple = tuple(schedules)
    if not sched_tuple:
        raise ValueError("merge_schedules requires at least one LifecycleSchedule")
    if conflict_policy not in ("raise", "prefer_first", "prefer_last"):
        raise ValueError(f"Unsupported conflict_policy: {conflict_policy!r}")

    lc_id = LifecycleId(lifecycle_id) if lifecycle_id is not None else sched_tuple[0].lifecycle_id
    inst_id = InstrumentId(instrument_id) if instrument_id is not None else sched_tuple[0].instrument_id

    by_id: dict[LifecycleEventId, LifecycleEvent] = {}
    windows_by_id: dict[str, LifecycleWindow] = {}
    deadlines_by_id: dict[str, LifecycleDeadline] = {}
    cal_versions: dict[str, str] = {}
    latest_as_of = None
    completeness = LifecycleCompleteness.COMPLETE

    for sched in sched_tuple:
        if sched.instrument_id != inst_id:
            raise ValueError(
                f"Cannot merge schedule for instrument {sched.instrument_id!r} into {inst_id!r}"
            )
        if sched.completeness is not LifecycleCompleteness.COMPLETE:
            completeness = sched.completeness
        if sched.as_of is not None and (latest_as_of is None or sched.as_of > latest_as_of):
            latest_as_of = sched.as_of
        cal_versions.update(sched.calendar_versions)
        for win in sched.windows:
            windows_by_id[win.window_id] = win
        for dl in sched.deadlines:
            deadlines_by_id[dl.deadline_id] = dl
        for ev in sched.events:
            if ev.event_id not in by_id:
                by_id[ev.event_id] = ev
            elif event_fingerprint(by_id[ev.event_id]) != event_fingerprint(ev):
                if conflict_policy == "raise":
                    raise ValueError(
                        f"Conflicting definitions for event_id {ev.event_id!r} during merge_schedules"
                    )
                if conflict_policy == "prefer_last":
                    by_id[ev.event_id] = ev

    ordered = order_events(by_id.values(), policy=ordering_policy)
    return LifecycleSchedule(
        schedule_id=schedule_id,
        lifecycle_id=lc_id,
        instrument_id=inst_id,
        events=ordered,
        windows=tuple(windows_by_id[k] for k in sorted(windows_by_id)),
        deadlines=tuple(deadlines_by_id[k] for k in sorted(deadlines_by_id)),
        as_of=latest_as_of,
        specification_version=sched_tuple[0].specification_version,
        calendar_versions=cal_versions,
        completeness=completeness,
        metadata=metadata or sched_tuple[0].metadata,
    )
