"""Daily discrete observation schedules bound to Core Calendar dates (Section 28.1).

A daily sampling schedule is strictly ``MonitoringMode.DISCRETE`` and must never
be equated with continuous monitoring.
"""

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
    "DailyObservationSchedule",
    "create_daily_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DailyObservationSchedule(BaseObservationSchedule):
    """Immutable daily discrete observation schedule consuming Core Calendar-generated dates."""

    schedule_id: str
    observable_reference: str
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
        coerced = tuple(_req_date(d, "date") for d in self.dates)
        if not coerced:
            raise ValueError("DailyObservationSchedule requires at least one date")
        if len(set(coerced)) != len(coerced):
            raise ValueError("Duplicate dates in DailyObservationSchedule")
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
        return ScheduleKind.DAILY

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
            )
            for i, d in enumerate(self.dates)
        )


def create_daily_schedule(
    schedule_id: str,
    *,
    observable_reference: str,
    dates: Sequence[date],
    **kwargs: Any,
) -> DailyObservationSchedule:
    """Create an immutable :class:`DailyObservationSchedule` from Calendar-generated dates."""
    return DailyObservationSchedule(
        schedule_id=schedule_id,
        observable_reference=observable_reference,
        dates=tuple(dates),
        **kwargs,
    )
