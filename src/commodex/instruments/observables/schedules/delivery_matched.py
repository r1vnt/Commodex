"""Delivery-matched observation schedules bound 1:1 to Core Calendar delivery intervals (Section 28.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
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
)

__all__ = (
    "DeliveryMatchedObservationSchedule",
    "create_delivery_matched_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryMatchedObservationSchedule(BaseObservationSchedule):
    """Immutable schedule matching each Core Calendar physical delivery interval to an observation requirement.

    Used for pay-as-produced PPAs, physical power strips, and gas delivery contracts
    (naturally preserves 23/24/25-hour DST delivery intervals computed by Core Calendar).
    """

    schedule_id: str
    observable_reference: str
    delivery_intervals: tuple[ObservationWindow, ...]
    delivery_period_reference: str | None = None
    calendar_reference: CalendarReference | str | None = None
    unit: str | None = None
    currency: str | None = None
    missing_policy: MissingObservationPolicy | str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        wins = tuple(_coerce_window(w) for w in self.delivery_intervals)
        if not wins:
            raise ValueError("DeliveryMatchedObservationSchedule requires at least one delivery interval")
        for prev, curr in zip(wins, wins[1:]):
            if curr.start < prev.start:
                raise ValueError("delivery_intervals must be chronological")
        object.__setattr__(self, "delivery_intervals", wins)
        object.__setattr__(self, "delivery_period_reference", _opt_text(self.delivery_period_reference, "delivery_period_reference"))
        object.__setattr__(self, "calendar_reference", _coerce_calendar_ref(self.calendar_reference))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "missing_policy", _coerce_missing_policy(self.missing_policy))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def schedule_kind(self) -> ScheduleKind:
        return ScheduleKind.DELIVERY_MATCHED

    @property
    def monitoring_mode(self) -> MonitoringMode:
        return MonitoringMode.INTERVAL

    def to_scheduled_items(self) -> tuple[ScheduledObservationItem, ...]:
        return tuple(
            ScheduledObservationItem(
                observable_reference=self.observable_reference,
                observation_key=ObservationKey(window=w),
                unit=self.unit,
                currency=self.currency,
                missing_policy=self.missing_policy,
                label="delivery_matched",
            )
            for w in self.delivery_intervals
        )


def create_delivery_matched_schedule(
    schedule_id: str,
    *,
    observable_reference: str,
    delivery_intervals: Sequence[ObservationWindow | TimeInterval],
    **kwargs: Any,
) -> DeliveryMatchedObservationSchedule:
    """Create an immutable :class:`DeliveryMatchedObservationSchedule` from Core Calendar delivery intervals."""
    return DeliveryMatchedObservationSchedule(
        schedule_id=schedule_id,
        observable_reference=observable_reference,
        delivery_intervals=tuple(delivery_intervals),  # type: ignore[arg-type]
        **kwargs,
    )
