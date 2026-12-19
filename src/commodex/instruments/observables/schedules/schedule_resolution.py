"""Observation schedule resolution and point-in-time elapsed/remaining partitioning (Section 28)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from ..types import ObservationSchedule
from .base import BaseObservationSchedule
from .continuous import ContinuousObservationSchedule
from .types import MonitoringMode, ScheduleKind, ScheduledObservationItem, _req_utc

__all__ = (
    "ResolvedObservationSchedule",
    "SchedulePartition",
    "resolve_observation_schedule",
    "partition_schedule_as_of",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedObservationSchedule:
    """Resolved representation of any :class:`BaseObservationSchedule` preserving continuous semantics."""

    schedule_id: str
    observable_reference: str
    schedule_kind: ScheduleKind
    monitoring_mode: MonitoringMode
    requires_continuous_monitoring: bool
    items: tuple[ScheduledObservationItem, ...] = ()
    observation_schedule: ObservationSchedule | None = None
    continuous_windows: tuple[object, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class SchedulePartition:
    """Point-in-time split of scheduled observation items into elapsed vs remaining as of ``as_of``."""

    as_of: date | datetime
    elapsed: tuple[ScheduledObservationItem, ...]
    remaining: tuple[ScheduledObservationItem, ...]


def resolve_observation_schedule(schedule: BaseObservationSchedule) -> ResolvedObservationSchedule:
    """Resolve ``schedule`` without ever silently discretising continuous monitoring schedules."""
    if not isinstance(schedule, BaseObservationSchedule):
        raise TypeError("schedule must be a BaseObservationSchedule")

    if schedule.requires_continuous_monitoring:
        windows: list[object] = []
        if isinstance(schedule, ContinuousObservationSchedule):
            windows.append(schedule.monitoring_window)
        return ResolvedObservationSchedule(
            schedule_id=schedule.schedule_id,
            observable_reference=schedule.observable_reference,
            schedule_kind=schedule.schedule_kind,
            monitoring_mode=schedule.monitoring_mode,
            requires_continuous_monitoring=True,
            items=(),
            observation_schedule=None,
            continuous_windows=tuple(windows),
        )

    items = schedule.to_scheduled_items()
    obs_sched: ObservationSchedule | None = None
    if items and len({type(i.observation_key.start) for i in items}) == 1:
        keys = tuple(i.observation_key for i in items)
        if len(set(keys)) == len(keys):
            obs_sched = ObservationSchedule(
                keys=keys,
                schedule_id=schedule.schedule_id,
                calendar_reference=getattr(schedule, "calendar_reference", None),
            )

    return ResolvedObservationSchedule(
        schedule_id=schedule.schedule_id,
        observable_reference=schedule.observable_reference,
        schedule_kind=schedule.schedule_kind,
        monitoring_mode=schedule.monitoring_mode,
        requires_continuous_monitoring=False,
        items=items,
        observation_schedule=obs_sched,
    )


def partition_schedule_as_of(
    schedule: BaseObservationSchedule,
    *,
    as_of: date | datetime,
) -> SchedulePartition:
    """Split a discrete/interval schedule into elapsed (``<= as_of``) and remaining (``> as_of``) items."""
    if not isinstance(schedule, BaseObservationSchedule):
        raise TypeError("schedule must be a BaseObservationSchedule")
    if schedule.requires_continuous_monitoring:
        raise ValueError("Cannot partition a continuous-monitoring schedule into discrete elapsed/remaining items")

    is_dt = isinstance(as_of, datetime)
    cutoff_dt = _req_utc(as_of, "as_of") if is_dt else None
    cutoff_date = as_of.date() if is_dt else as_of
    if not is_dt and type(as_of) is not date:
        raise TypeError("as_of must be an exact civil date or timezone-aware datetime")

    elapsed: list[ScheduledObservationItem] = []
    remaining: list[ScheduledObservationItem] = []
    for item in schedule.to_scheduled_items():
        key = item.observation_key
        if key.observation_date is not None:
            if key.observation_date <= cutoff_date:
                elapsed.append(item)
            else:
                remaining.append(item)
        elif key.instant is not None:
            if cutoff_dt is not None:
                if key.instant <= cutoff_dt:
                    elapsed.append(item)
                else:
                    remaining.append(item)
            else:
                if key.instant.date() <= cutoff_date:
                    elapsed.append(item)
                else:
                    remaining.append(item)
        else:
            assert key.window is not None
            if cutoff_dt is not None:
                if key.window.end <= cutoff_dt:
                    elapsed.append(item)
                else:
                    remaining.append(item)
            else:
                if key.window.end.date() <= cutoff_date:
                    elapsed.append(item)
                else:
                    remaining.append(item)

    return SchedulePartition(
        as_of=cutoff_dt if cutoff_dt is not None else cutoff_date,
        elapsed=tuple(elapsed),
        remaining=tuple(remaining),
    )
