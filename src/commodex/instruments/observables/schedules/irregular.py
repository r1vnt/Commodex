"""Irregular non-uniform observation schedules (loading dates, shipments, bespoke fixings) (Section 28.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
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
    _opt_text,
)

__all__ = (
    "IrregularObservationSchedule",
    "create_irregular_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class IrregularObservationSchedule(BaseObservationSchedule):
    """Immutable schedule over arbitrary chronological :class:`ObservationKey` occurrences."""

    schedule_id: str
    observable_reference: str
    keys: tuple[ObservationKey, ...]
    labels: tuple[str, ...] = ()
    calendar_reference: CalendarReference | str | None = None
    unit: str | None = None
    currency: str | None = None
    missing_policy: MissingObservationPolicy | str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        coerced = tuple(self.keys)
        if not coerced:
            raise ValueError("IrregularObservationSchedule requires at least one ObservationKey")
        for k in coerced:
            if not isinstance(k, ObservationKey):
                raise TypeError("All keys must be ObservationKey instances")
        if len(set(coerced)) != len(coerced):
            raise ValueError("Duplicate ObservationKey in IrregularObservationSchedule")
        for prev, curr in zip(coerced, coerced[1:]):
            if type(prev.start) is not type(curr.start) or prev.start > curr.start:
                raise ValueError("keys must be chronological with matching temporal precision")
        object.__setattr__(self, "keys", coerced)
        if self.labels:
            lbls = tuple(_text(x, "label") for x in self.labels)
            if len(lbls) != len(coerced):
                raise ValueError("labels length must match keys length")
            object.__setattr__(self, "labels", lbls)
        object.__setattr__(self, "calendar_reference", _coerce_calendar_ref(self.calendar_reference))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "missing_policy", _coerce_missing_policy(self.missing_policy))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def schedule_kind(self) -> ScheduleKind:
        return ScheduleKind.IRREGULAR

    @property
    def monitoring_mode(self) -> MonitoringMode:
        return MonitoringMode.INTERVAL if self.keys[0].window is not None else MonitoringMode.DISCRETE

    def to_scheduled_items(self) -> tuple[ScheduledObservationItem, ...]:
        return tuple(
            ScheduledObservationItem(
                observable_reference=self.observable_reference,
                observation_key=k,
                unit=self.unit,
                currency=self.currency,
                missing_policy=self.missing_policy,
                label=self.labels[i] if self.labels else "irregular",
            )
            for i, k in enumerate(self.keys)
        )


def create_irregular_schedule(
    schedule_id: str,
    *,
    observable_reference: str,
    keys: Sequence[ObservationKey],
    **kwargs: Any,
) -> IrregularObservationSchedule:
    """Create an immutable :class:`IrregularObservationSchedule`."""
    return IrregularObservationSchedule(
        schedule_id=schedule_id,
        observable_reference=observable_reference,
        keys=tuple(keys),
        **kwargs,
    )
