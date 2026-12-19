"""Intraday interval and timestamp observation schedules (power, intraday barriers) (Section 28.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import TimeInterval
from ...base.types import CalendarReference
from ...specifications.identifiers import _text
from ..enums import MissingObservationPolicy
from ..types import ObservationKey, ObservationWindow
from .base import BaseObservationSchedule
from .types import (
    MonitoringMode,
    ScheduleKind,
    ScheduledObservationItem,
    _coerce_calendar_ref,
    _coerce_missing_policy,
    _coerce_window,
    _freeze_meta,
    _opt_text,
    _req_utc,
)

__all__ = (
    "IntradayObservationSchedule",
    "create_intraday_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class IntradayObservationSchedule(BaseObservationSchedule):
    """Immutable intraday schedule over Calendar-generated intervals or explicit UTC timestamps."""

    schedule_id: str
    observable_reference: str
    intervals: tuple[ObservationWindow, ...] = ()
    instants: tuple[datetime, ...] = ()
    granularity_minutes: int | None = None
    calendar_reference: CalendarReference | str | None = None
    unit: str | None = None
    currency: str | None = None
    missing_policy: MissingObservationPolicy | str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        has_int = len(self.intervals) > 0
        has_inst = len(self.instants) > 0
        if has_int == has_inst:
            raise ValueError("Specify exactly one non-empty sequence: intervals or instants")
        if has_int:
            wins = tuple(_coerce_window(w) for w in self.intervals)
            for prev, curr in zip(wins, wins[1:]):
                if curr.start < prev.start:
                    raise ValueError("intervals must be chronological")
            object.__setattr__(self, "intervals", wins)
        if has_inst:
            ts = tuple(_req_utc(t, "instant") for t in self.instants)
            for prev, curr in zip(ts, ts[1:]):
                if curr <= prev:
                    raise ValueError("instants must be strictly chronological")
            object.__setattr__(self, "instants", ts)
        if self.granularity_minutes is not None:
            if isinstance(self.granularity_minutes, bool) or not isinstance(self.granularity_minutes, int) or self.granularity_minutes <= 0:
                raise ValueError("granularity_minutes must be a positive integer")
        object.__setattr__(self, "calendar_reference", _coerce_calendar_ref(self.calendar_reference))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "missing_policy", _coerce_missing_policy(self.missing_policy))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def schedule_kind(self) -> ScheduleKind:
        return ScheduleKind.INTRADAY

    @property
    def monitoring_mode(self) -> MonitoringMode:
        return MonitoringMode.INTERVAL if self.intervals else MonitoringMode.DISCRETE

    def to_scheduled_items(self) -> tuple[ScheduledObservationItem, ...]:
        if self.intervals:
            return tuple(
                ScheduledObservationItem(
                    observable_reference=self.observable_reference,
                    observation_key=ObservationKey(window=w),
                    unit=self.unit,
                    currency=self.currency,
                    missing_policy=self.missing_policy,
                    label="intraday_interval",
                )
                for w in self.intervals
            )
        return tuple(
            ScheduledObservationItem(
                observable_reference=self.observable_reference,
                observation_key=ObservationKey(instant=t),
                unit=self.unit,
                currency=self.currency,
                missing_policy=self.missing_policy,
                label="intraday_instant",
            )
            for t in self.instants
        )


def create_intraday_schedule(
    schedule_id: str,
    *,
    observable_reference: str,
    intervals: Sequence[ObservationWindow | TimeInterval] = (),
    instants: Sequence[datetime] = (),
    **kwargs: Any,
) -> IntradayObservationSchedule:
    """Create an immutable :class:`IntradayObservationSchedule`."""
    return IntradayObservationSchedule(
        schedule_id=schedule_id,
        observable_reference=observable_reference,
        intervals=tuple(intervals),  # type: ignore[arg-type]
        instants=tuple(instants),
        **kwargs,
    )
