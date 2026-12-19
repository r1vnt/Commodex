"""Publication-aware observation schedules pairing observation keys with expected availability timestamps (Section 28)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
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
    _req_utc,
)

__all__ = (
    "PublicationExpectation",
    "PublicationObservationSchedule",
    "create_publication_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PublicationExpectation:
    """Expected publication/availability timestamp for one scheduled observation key."""

    observation_key: ObservationKey
    expected_published_at: datetime
    publisher_reference: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.observation_key, ObservationKey):
            raise TypeError("observation_key must be an ObservationKey")
        object.__setattr__(self, "expected_published_at", _req_utc(self.expected_published_at, "expected_published_at"))
        object.__setattr__(self, "publisher_reference", _opt_text(self.publisher_reference, "publisher_reference"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PublicationObservationSchedule(BaseObservationSchedule):
    """Immutable schedule binding benchmark/assessment observation keys to expected publication timestamps."""

    schedule_id: str
    observable_reference: str
    expectations: tuple[PublicationExpectation, ...]
    calendar_reference: CalendarReference | str | None = None
    unit: str | None = None
    currency: str | None = None
    missing_policy: MissingObservationPolicy | str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        exps = tuple(self.expectations)
        if not exps:
            raise ValueError("PublicationObservationSchedule requires at least one PublicationExpectation")
        for e in exps:
            if not isinstance(e, PublicationExpectation):
                raise TypeError("expectations must contain PublicationExpectation instances")
        for prev, curr in zip(exps, exps[1:]):
            if type(prev.observation_key.start) is not type(curr.observation_key.start) or prev.observation_key.start > curr.observation_key.start:
                raise ValueError("expectations must be chronological with matching observation key precision")
        object.__setattr__(self, "expectations", exps)
        object.__setattr__(self, "calendar_reference", _coerce_calendar_ref(self.calendar_reference))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "missing_policy", _coerce_missing_policy(self.missing_policy))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def schedule_kind(self) -> ScheduleKind:
        return ScheduleKind.PUBLICATION

    @property
    def monitoring_mode(self) -> MonitoringMode:
        return MonitoringMode.INTERVAL if self.expectations[0].observation_key.window is not None else MonitoringMode.DISCRETE

    def to_scheduled_items(self) -> tuple[ScheduledObservationItem, ...]:
        return tuple(
            ScheduledObservationItem(
                observable_reference=self.observable_reference,
                observation_key=e.observation_key,
                expected_available_at=e.expected_published_at,
                unit=self.unit,
                currency=self.currency,
                missing_policy=self.missing_policy,
                label="publication",
                metadata={"publisher_reference": e.publisher_reference} if e.publisher_reference else {},
            )
            for e in self.expectations
        )


def create_publication_schedule(
    schedule_id: str,
    *,
    observable_reference: str,
    expectations: Sequence[PublicationExpectation],
    **kwargs: Any,
) -> PublicationObservationSchedule:
    """Create an immutable :class:`PublicationObservationSchedule`."""
    return PublicationObservationSchedule(
        schedule_id=schedule_id,
        observable_reference=observable_reference,
        expectations=tuple(expectations),
        **kwargs,
    )
