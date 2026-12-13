"""Base schedule generator interface and partial date-range schedule slicing."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date

from ..context import LifecycleGenerationContext
from ..types import LifecycleDeadline, LifecycleSchedule, LifecycleWindow

__all__ = (
    "LifecycleSchedule",
    "LifecycleWindow",
    "LifecycleDeadline",
    "BaseScheduleGenerator",
    "filter_schedule_by_range",
)


class BaseScheduleGenerator(ABC):
    """Abstract base interface for instrument lifecycle schedule generators."""

    @abstractmethod
    def generate(self, context: LifecycleGenerationContext) -> LifecycleSchedule:
        """Generate an immutable :class:`LifecycleSchedule` for ``context``."""


def filter_schedule_by_range(
    schedule: LifecycleSchedule,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> LifecycleSchedule:
    """Return a partial :class:`LifecycleSchedule` restricted to inclusive ``[start_date, end_date]``."""
    if start_date is not None and type(start_date) is not date:
        raise TypeError("start_date must be an exact civil date")
    if end_date is not None and type(end_date) is not date:
        raise TypeError("end_date must be an exact civil date")
    if start_date is not None and end_date is not None and start_date > end_date:
        raise ValueError("start_date cannot follow end_date")
    if start_date is None and end_date is None:
        return schedule

    kept = []
    for ev in schedule.events:
        pt = ev.primary_time
        if pt is None:
            continue
        day = pt if type(pt) is date else pt.value.date()
        if start_date is not None and day < start_date:
            continue
        if end_date is not None and day > end_date:
            continue
        kept.append(ev)

    return LifecycleSchedule(
        schedule_id=schedule.schedule_id,
        lifecycle_id=schedule.lifecycle_id,
        instrument_id=schedule.instrument_id,
        events=tuple(kept),
        windows=schedule.windows,
        deadlines=schedule.deadlines,
        as_of=schedule.as_of,
        specification_version=schedule.specification_version,
        calendar_versions=schedule.calendar_versions,
        completeness=schedule.completeness,
        metadata=schedule.metadata,
    )
