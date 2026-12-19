"""Immutable core types, policies, and lineage records for observation sampling (Section 29).

Every sampled observation records its sampling methodology and lineage. A daily closing
price constructed from intraday samples is NEVER labelled as an official exchange closing
price unless an explicit ``official_definition_reference`` is supplied.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin
from ..types import ObservationWindow

__all__ = (
    "SamplingMethodKind",
    "IntervalBoundaryMode",
    "DuplicateTimestampPolicy",
    "EmptyWindowPolicy",
    "PartialIntervalPolicy",
    "BucketLabelSide",
    "SampleInput",
    "SamplingLineage",
    "SampledObservation",
)

_ZERO = Decimal("0")


class SamplingMethodKind(StrEnum):
    """Supported observation sampling methodologies (Section 29.1)."""

    EXACT_POINT = "exact_point"
    FIRST = "first"
    LAST = "last"
    MINIMUM = "minimum"
    MAXIMUM = "maximum"
    MEAN = "mean"
    SUM = "sum"
    OHLC = "ohlc"
    WEIGHTED = "weighted"
    INTERVAL_OVERLAP = "interval_overlap"


class IntervalBoundaryMode(StrEnum):
    """Explicit interval boundary inclusion convention."""

    LEFT_CLOSED_RIGHT_OPEN = "left_closed_right_open"  # [start, end)
    LEFT_OPEN_RIGHT_CLOSED = "left_open_right_closed"  # (start, end]
    CLOSED = "closed"  # [start, end]
    OPEN = "open"  # (start, end)


class DuplicateTimestampPolicy(StrEnum):
    """Explicit handling of duplicate timestamps within a sampling window."""

    RAISE = "raise"
    KEEP_FIRST = "keep_first"
    KEEP_LAST = "keep_last"
    KEEP_ALL = "keep_all"


class EmptyWindowPolicy(StrEnum):
    """Explicit handling of empty sampling windows or windows below min_sample_count."""

    RETURN_EMPTY = "return_empty"
    RAISE = "raise"


class PartialIntervalPolicy(StrEnum):
    """Policy for observations whose measurement interval partially overlaps a sampling window."""

    INCLUDE_PRO_RATA = "include_pro_rata"
    INCLUDE_FULL = "include_full"
    EXCLUDE = "exclude"
    RAISE = "raise"


class BucketLabelSide(StrEnum):
    """Which boundary of a bucket labels the resampled timestamp."""

    LEFT = "left"
    RIGHT = "right"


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


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class SampleInput:
    """Immutable externally supplied atomic input observation for sampling operations."""

    observation_id: str
    timestamp: datetime
    value: Decimal
    unit: str
    weight: Decimal | None = None
    interval: ObservationWindow | None = None
    is_additive: bool = True
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "timestamp", _req_utc(self.timestamp, "timestamp"))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if self.weight is not None:
            object.__setattr__(self, "weight", _non_negative_decimal(self.weight, "weight"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        if not isinstance(self.is_additive, bool):
            raise TypeError("is_additive must be a bool")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class SamplingLineage:
    """Immutable provenance recording how a sampled observation was constructed (Section 29.2)."""

    sampling_method: SamplingMethodKind
    boundary_mode: IntervalBoundaryMode
    source_observation_ids: tuple[str, ...]
    sample_count: int
    min_sample_count: int = 1
    duplicate_policy: DuplicateTimestampPolicy = DuplicateTimestampPolicy.KEEP_ALL
    window: ObservationWindow | None = None
    is_partial_window: bool = False
    is_constructed_from_samples: bool = True
    official_definition_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "sampling_method",
            self.sampling_method
            if isinstance(self.sampling_method, SamplingMethodKind)
            else SamplingMethodKind(str(self.sampling_method)),
        )
        object.__setattr__(
            self,
            "boundary_mode",
            self.boundary_mode
            if isinstance(self.boundary_mode, IntervalBoundaryMode)
            else IntervalBoundaryMode(str(self.boundary_mode)),
        )
        object.__setattr__(self, "source_observation_ids", tuple(_text(i, "source_observation_id") for i in self.source_observation_ids))
        if isinstance(self.sample_count, bool) or not isinstance(self.sample_count, int) or self.sample_count < 0:
            raise ValueError("sample_count must be a non-negative integer")
        if isinstance(self.min_sample_count, bool) or not isinstance(self.min_sample_count, int) or self.min_sample_count < 0:
            raise ValueError("min_sample_count must be a non-negative integer")
        object.__setattr__(
            self,
            "duplicate_policy",
            self.duplicate_policy
            if isinstance(self.duplicate_policy, DuplicateTimestampPolicy)
            else DuplicateTimestampPolicy(str(self.duplicate_policy)),
        )
        if self.window is not None and not isinstance(self.window, ObservationWindow):
            raise TypeError("window must be an ObservationWindow or None")
        if not isinstance(self.is_partial_window, bool):
            raise TypeError("is_partial_window must be a bool")
        if not isinstance(self.is_constructed_from_samples, bool):
            raise TypeError("is_constructed_from_samples must be a bool")
        object.__setattr__(
            self,
            "official_definition_reference",
            _opt_text(self.official_definition_reference, "official_definition_reference"),
        )

    @property
    def is_official_exchange_price(self) -> bool:
        """True ONLY when an explicit official_definition_reference confirms official exchange methodology."""
        return self.official_definition_reference is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class SampledObservation:
    """Immutable sampled observation output preserving full sampling lineage."""

    sample_id: str
    value: Decimal | None
    unit: str | None
    lineage: SamplingLineage
    timestamp: datetime | None = None
    window: ObservationWindow | None = None
    is_empty: bool = False
    origin: ObservationOrigin = ObservationOrigin.CALCULATED
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "sample_id", _text(self.sample_id, "sample_id"))
        if self.value is not None:
            object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        if not isinstance(self.lineage, SamplingLineage):
            raise TypeError("lineage must be a SamplingLineage")
        object.__setattr__(self, "timestamp", _opt_utc(self.timestamp, "timestamp"))
        if self.window is not None and not isinstance(self.window, ObservationWindow):
            raise TypeError("window must be an ObservationWindow or None")
        if not isinstance(self.is_empty, bool):
            raise TypeError("is_empty must be a bool")
        if self.is_empty and self.value is not None:
            raise ValueError("Empty SampledObservation cannot carry a non-None value")
        if not self.is_empty and self.value is None:
            raise ValueError("Non-empty SampledObservation must carry a value")
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))
