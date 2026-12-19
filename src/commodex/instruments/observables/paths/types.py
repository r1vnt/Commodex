"""Immutable core types and vocabularies for observation paths (Section 34)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow

__all__ = (
    "PathCategory",
    "PathSamplingDensity",
    "BarrierMonitoringOutcome",
    "PathPoint",
    "ObservationPath",
)

_ZERO = Decimal("0")


class PathCategory(StrEnum):
    """Canonical path categories distinguishing realised history from forecast/scenario/simulated paths (Section 34.1)."""

    REALISED = "realised"
    PARTIAL_REALISED = "partial_realised"
    FORECAST = "forecast"
    SCENARIO = "scenario"
    SIMULATED = "simulated"
    MULTI_UNDERLYING = "multi_underlying"
    SEGMENTED = "segmented"


class PathSamplingDensity(StrEnum):
    """Explicit sampling density of an observation path (critical for continuous barrier epistemology)."""

    SPARSE_OR_DISCRETE = "sparse_or_discrete"
    INTRADAY_SAMPLED = "intraday_sampled"
    CONTINUOUS_VERIFIED = "continuous_verified"
    IRREGULAR = "irregular"


class BarrierMonitoringOutcome(StrEnum):
    """Four-state epistemological outcome for barrier evaluation (Section 34.2).

    A sparsely observed path must NEVER return ``CONFIRMED_NOT_TRIGGERED`` for a
    continuously monitored barrier; it must return ``NOT_TRIGGERED_AT_OBSERVED_POINTS``
    or ``INDETERMINATE``.
    """

    CONFIRMED_TRIGGERED = "confirmed_triggered"
    CONFIRMED_NOT_TRIGGERED = "confirmed_not_triggered"
    NOT_TRIGGERED_AT_OBSERVED_POINTS = "not_triggered_at_observed_points"
    INDETERMINATE = "indeterminate"


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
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


def _opt_date(value: date | None, name: str) -> date | None:
    if value is None:
        return None
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date or None")
    return value


def _normalize_currency(code: str | None, name: str = "currency") -> str | None:
    if code is None:
        return None
    txt = _text(code, name).upper()
    if len(txt) != 3 or not txt.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code (got {code!r})")
    return txt


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class PathPoint:
    """Single chronological point (or interval observation) along an observation path."""

    observation_id: str
    timestamp: datetime
    value: Decimal
    unit: str
    currency: str | None = None
    interval: ObservationWindow | None = None
    is_realised: bool = True
    is_additive: bool = False
    revision: int = 0
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "timestamp", _req_utc(self.timestamp, "timestamp"))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        if not isinstance(self.is_realised, bool):
            raise TypeError("is_realised must be a bool")
        if not isinstance(self.is_additive, bool):
            raise TypeError("is_additive must be a bool")
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 0:
            raise ValueError("revision must be a non-negative integer")
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationPath:
    """Immutable chronological observation path with explicit category, density, and coverage bounds."""

    path_id: str
    observable_reference: str
    category: PathCategory | str
    points: tuple[PathPoint, ...]
    unit: str
    currency: str | None = None
    required_window: ObservationWindow | None = None
    sampling_density: PathSamplingDensity | str = PathSamplingDensity.SPARSE_OR_DISCRETE
    is_complete: bool = False
    as_of: datetime | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "path_id", _text(self.path_id, "path_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        cat = self.category if isinstance(self.category, PathCategory) else PathCategory(str(self.category))
        object.__setattr__(self, "category", cat)
        pts = tuple(self.points)
        unit = _text(self.unit, "unit")
        ccy = _normalize_currency(self.currency, "currency")
        for p in pts:
            if not isinstance(p, PathPoint):
                raise TypeError("points must contain PathPoint instances")
            if p.unit != unit:
                raise ValueError(f"Point {p.observation_id!r} unit ({p.unit!r}) != path unit ({unit!r})")
            if p.currency != ccy:
                raise ValueError(f"Point {p.observation_id!r} currency ({p.currency!r}) != path currency ({ccy!r})")
        for prev, curr in zip(pts, pts[1:]):
            if curr.timestamp < prev.timestamp:
                raise ValueError("Path points must be in chronological order")
        object.__setattr__(self, "points", pts)
        object.__setattr__(self, "unit", unit)
        object.__setattr__(self, "currency", ccy)
        if self.required_window is not None and not isinstance(self.required_window, ObservationWindow):
            raise TypeError("required_window must be an ObservationWindow or None")
        object.__setattr__(
            self,
            "sampling_density",
            self.sampling_density
            if isinstance(self.sampling_density, PathSamplingDensity)
            else PathSamplingDensity(str(self.sampling_density)),
        )
        if not isinstance(self.is_complete, bool):
            raise TypeError("is_complete must be a bool")
        object.__setattr__(self, "as_of", _opt_utc(self.as_of, "as_of"))
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_realised_only(self) -> bool:
        """True if category is REALISED or PARTIAL_REALISED and every point is realised."""
        return self.category in (PathCategory.REALISED, PathCategory.PARTIAL_REALISED) and all(
            p.is_realised for p in self.points
        )

    @property
    def is_continuous_verified(self) -> bool:
        """True ONLY when path comes from a verified continuous observation feed covering the required window."""
        return self.sampling_density is PathSamplingDensity.CONTINUOUS_VERIFIED and self.is_complete
