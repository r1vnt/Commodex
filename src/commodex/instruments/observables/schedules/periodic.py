"""Periodic (weekly, monthly, quarterly, annual) discrete observation schedules (Section 28.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...base.types import CalendarReference
from ...specifications.identifiers import _text
from ..enums import MissingObservationPolicy
from ..types import ObservationKey
from .base import BaseObservationSchedule
from .types import (
    MonitoringMode,
    PeriodicCadence,
    ScheduleKind,
    ScheduledObservationItem,
    _coerce_calendar_ref,
    _coerce_missing_policy,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _req_date,
)

__all__ = (
    "PeriodicObservationSchedule",
    "create_periodic_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PeriodicObservationSchedule(BaseObservationSchedule):
    """Immutable weekly/monthly/quarterly/annual observation schedule bound to Calendar dates."""

    schedule_id: str
    observable_reference: str
    cadence: PeriodicCadence | str
    dates: tuple[date, ...]
    calendar_reference: CalendarReference | str | None = None
    weights: tuple[Decimal, ...] = ()
    unit: str | None = None
    currency: str | None = None
    missing_policy: MissingObservationPolicy | str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        object.__setattr__(
            self,
            "cadence",
            self.cadence if isinstance(self.cadence, PeriodicCadence) else PeriodicCadence(str(self.cadence).strip().lower()),
        )
        coerced = tuple(_req_date(d, "date") for d in self.dates)
        if not coerced:
            raise ValueError("PeriodicObservationSchedule requires at least one date")
        if len(set(coerced)) != len(coerced):
            raise ValueError("Duplicate dates in PeriodicObservationSchedule")
        for prev, curr in zip(coerced, coerced[1:]):
            if curr <= prev:
                raise ValueError("dates must be strictly chronological")
        object.__setattr__(self, "dates", coerced)
        object.__setattr__(self, "calendar_reference", _coerce_calendar_ref(self.calendar_reference))
        if self.weights:
            w = tuple(_non_negative_decimal(x, "weight") for x in self.weights)
            if len(w) != len(coerced):
                raise ValueError("weights length must match dates length")
            object.__setattr__(self, "weights", w)
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "missing_policy", _coerce_missing_policy(self.missing_policy))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def schedule_kind(self) -> ScheduleKind:
        return ScheduleKind.PERIODIC

    @property
    def monitoring_mode(self) -> MonitoringMode:
        return MonitoringMode.DISCRETE

    def to_scheduled_items(self) -> tuple[ScheduledObservationItem, ...]:
        return tuple(
            ScheduledObservationItem(
                observable_reference=self.observable_reference,
                observation_key=ObservationKey(observation_date=d),
                weight=self.weights[i] if self.weights else None,
                unit=self.unit,
                currency=self.currency,
                missing_policy=self.missing_policy,
                label=self.cadence.value,
            )
            for i, d in enumerate(self.dates)
        )


def create_periodic_schedule(
    schedule_id: str,
    *,
    observable_reference: str,
    cadence: PeriodicCadence | str,
    dates: Sequence[date],
    **kwargs: Any,
) -> PeriodicObservationSchedule:
    """Create an immutable :class:`PeriodicObservationSchedule`."""
    return PeriodicObservationSchedule(
        schedule_id=schedule_id,
        observable_reference=observable_reference,
        cadence=cadence,
        dates=tuple(dates),
        **kwargs,
    )
