"""Immutable shared types and vocabularies for observation schedules (Section 28).

Core Calendar calculates dates and intervals; this package binds them to explicit
observation requirements while strictly separating continuous monitoring from discrete sampling.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import TimeInterval, UTCTimestamp
from ...base.types import CalendarReference
from ...specifications.identifiers import _text
from ..enums import MissingObservationPolicy
from ..types import ObservationKey, ObservationWindow

__all__ = (
    "ScheduleKind",
    "MonitoringMode",
    "PeriodicCadence",
    "CompositeCombineMode",
    "ScheduledObservationItem",
)

_ZERO = Decimal("0")


class ScheduleKind(StrEnum):
    """Supported observation schedule archetypes (Section 28.1)."""

    TERMINAL = "terminal"
    DAILY = "daily"
    PERIODIC = "periodic"
    INTRADAY = "intraday"
    WINDOW = "window"
    CONTINUOUS = "continuous"
    IRREGULAR = "irregular"
    CONDITIONAL = "conditional"
    EVENT_DRIVEN = "event_driven"
    DELIVERY_MATCHED = "delivery_matched"
    PUBLICATION = "publication"
    COMPOSITE = "composite"


class MonitoringMode(StrEnum):
    """Fundamental monitoring semantics — continuous monitoring is NEVER equivalent to discrete sampling."""

    DISCRETE = "discrete"
    INTERVAL = "interval"
    CONTINUOUS = "continuous"
    EVENT_DRIVEN = "event_driven"
    CONDITIONAL = "conditional"


class PeriodicCadence(StrEnum):
    """Cadence label for Calendar-generated periodic observation schedules."""

    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEMI_ANNUAL = "semi_annual"
    ANNUAL = "annual"
    CUSTOM = "custom"


class CompositeCombineMode(StrEnum):
    """Rule for combining multiple observation schedules."""

    UNION = "union"
    INTERSECTION = "intersection"
    SEQUENTIAL = "sequential"
    LAYERED = "layered"


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _non_negative_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec < _ZERO:
        raise ValueError(f"{name} cannot be negative (got {dec})")
    return dec


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _req_utc(value: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    return _req_utc(value, name)


def _req_date(value: date, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date")
    return value


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


def _coerce_calendar_ref(ref: CalendarReference | str | None) -> CalendarReference | None:
    if ref is None:
        return None
    if isinstance(ref, CalendarReference):
        return ref
    return CalendarReference(calendar_id=_text(str(ref), "calendar_reference"))


def _coerce_window(window: ObservationWindow | TimeInterval) -> ObservationWindow:
    if isinstance(window, ObservationWindow):
        return window
    if isinstance(window, TimeInterval):
        return ObservationWindow(start=window.start.value, end=window.end.value)
    raise TypeError("Expected an ObservationWindow or Core Calendar TimeInterval")


def _coerce_missing_policy(policy: MissingObservationPolicy | str | None) -> MissingObservationPolicy | None:
    if policy is None:
        return None
    if isinstance(policy, MissingObservationPolicy):
        return policy
    return MissingObservationPolicy(str(policy))


@dataclass(frozen=True, slots=True, kw_only=True)
class ScheduledObservationItem:
    """Single materialized observation requirement bound to an :class:`ObservationKey`."""

    observable_reference: str
    observation_key: ObservationKey
    weight: Decimal | None = None
    expected_available_at: datetime | None = None
    unit: str | None = None
    currency: str | None = None
    missing_policy: MissingObservationPolicy | None = None
    is_conditional: bool = False
    label: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        if not isinstance(self.observation_key, ObservationKey):
            raise TypeError("observation_key must be an ObservationKey")
        if self.weight is not None:
            object.__setattr__(self, "weight", _non_negative_decimal(self.weight, "weight"))
        object.__setattr__(self, "expected_available_at", _opt_utc(self.expected_available_at, "expected_available_at"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "missing_policy", _coerce_missing_policy(self.missing_policy))
        if not isinstance(self.is_conditional, bool):
            raise TypeError("is_conditional must be a bool")
        object.__setattr__(self, "label", _opt_text(self.label, "label"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))
