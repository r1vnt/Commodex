"""Abstract base interface, calendar date-source protocol, and schedule registry (Section 28)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from threading import RLock
from typing import Protocol, runtime_checkable

from ....core.calendar.types import TimeInterval
from ...specifications.identifiers import _text
from ..types import ObservationSchedule
from .types import MonitoringMode, ScheduleKind, ScheduledObservationItem

__all__ = (
    "BaseObservationSchedule",
    "CalendarScheduleSourceProtocol",
    "ObservationScheduleRegistry",
)


class BaseObservationSchedule(ABC):
    """Common abstract interface for all observation schedule types."""

    @property
    @abstractmethod
    def schedule_id(self) -> str:
        """Canonical schedule identifier."""

    @property
    @abstractmethod
    def observable_reference(self) -> str:
        """Observable identifier required by this schedule."""

    @property
    @abstractmethod
    def schedule_kind(self) -> ScheduleKind:
        """Schedule archetype (terminal, daily, continuous, delivery_matched, etc.)."""

    @property
    @abstractmethod
    def monitoring_mode(self) -> MonitoringMode:
        """Monitoring semantics (discrete, interval, continuous, event_driven, conditional)."""

    @property
    def requires_continuous_monitoring(self) -> bool:
        """True if and only if contractual continuous monitoring is required."""
        return self.monitoring_mode is MonitoringMode.CONTINUOUS

    @abstractmethod
    def to_scheduled_items(self) -> tuple[ScheduledObservationItem, ...]:
        """Materialize scheduled discrete/interval observation requirements (raises for pure continuous/event-driven)."""

    def to_observation_schedule(self) -> ObservationSchedule:
        """Convert discrete/interval items to an :class:`ObservationSchedule`."""
        items = self.to_scheduled_items()
        return ObservationSchedule(
            keys=tuple(item.observation_key for item in items),
            schedule_id=self.schedule_id,
            calendar_reference=getattr(self, "calendar_reference", None),
        )


@runtime_checkable
class CalendarScheduleSourceProtocol(Protocol):
    """Pluggable protocol connecting Core Calendar date/interval generators to observation schedules."""

    def get_dates(self, start: date, end: date) -> tuple[date, ...]: ...

    def get_intervals(self, start: date, end: date) -> tuple[TimeInterval, ...]: ...


class ObservationScheduleRegistry:
    """Thread-safe registry for named observation schedules."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._schedules: dict[str, BaseObservationSchedule] = {}

    def register(self, schedule: BaseObservationSchedule, *, overwrite: bool = False) -> None:
        if not isinstance(schedule, BaseObservationSchedule):
            raise TypeError("schedule must be a BaseObservationSchedule")
        with self._lock:
            if not overwrite and schedule.schedule_id in self._schedules:
                raise ValueError(f"Observation schedule {schedule.schedule_id!r} is already registered")
            self._schedules[schedule.schedule_id] = schedule

    def get(self, schedule_id: str) -> BaseObservationSchedule:
        key = _text(schedule_id, "schedule_id")
        with self._lock:
            if key not in self._schedules:
                raise KeyError(f"Unknown observation schedule {key!r}")
            return self._schedules[key]

    def list_schedules(
        self,
        *,
        schedule_kind: ScheduleKind | str | None = None,
        monitoring_mode: MonitoringMode | str | None = None,
    ) -> tuple[BaseObservationSchedule, ...]:
        kind = ScheduleKind(str(schedule_kind)) if schedule_kind is not None else None
        mode = MonitoringMode(str(monitoring_mode)) if monitoring_mode is not None else None
        with self._lock:
            return tuple(
                self._schedules[k]
                for k in sorted(self._schedules)
                if (kind is None or self._schedules[k].schedule_kind is kind)
                and (mode is None or self._schedules[k].monitoring_mode is mode)
            )
