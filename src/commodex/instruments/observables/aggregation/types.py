"""Immutable core data models and policies for observable-aware aggregation (Section 31).

Never returns bare numbers: every aggregation produces an :class:`AggregationResult`
carrying units, currencies, included/excluded observation lineage & versions, weights,
coverage, preliminary/final status, and provenance.
"""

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
from ..enums import ObservationStatus
from . import __name__ as _PKG_NAME

__all__ = (
    "AggregationMethodKind",
    "MissingObservationHandling",
    "AggregationInput",
    "ExcludedObservationRecord",
    "AggregationCoverage",
    "AggregationProvenance",
    "AggregationResult",
)

_ZERO = Decimal("0")


class AggregationMethodKind(StrEnum):
    """Supported observable aggregation methodologies (Section 31.1)."""

    ARITHMETIC_MEAN = "arithmetic_mean"
    GEOMETRIC_MEAN = "geometric_mean"
    WEIGHTED_MEAN = "weighted_mean"
    VOLUME_WEIGHTED_MEAN = "volume_weighted_mean"
    TIME_WEIGHTED_MEAN = "time_weighted_mean"
    QUANTITY_WEIGHTED_MEAN = "quantity_weighted_mean"
    DELIVERY_HOUR_WEIGHTED_MEAN = "delivery_hour_weighted_mean"
    SUM = "sum"
    MINIMUM = "minimum"
    MAXIMUM = "maximum"
    MEDIAN = "median"
    CUMULATIVE_SUM = "cumulative_sum"
    ROLLING = "rolling"
    GROUPED = "grouped"
    COMPOSITE = "composite"


class MissingObservationHandling(StrEnum):
    """Explicit treatment of missing or ineligible observations during aggregation."""

    RAISE = "raise"
    EXCLUDE = "exclude"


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
class AggregationInput:
    """Immutable observable input item carrying value, unit, currency, weights, revision, and PIT metadata."""

    observation_id: str
    value: Decimal | None
    unit: str
    currency: str | None = None
    weight: Decimal | None = None
    volume: Decimal | None = None
    quantity: Decimal | None = None
    duration_hours: Decimal | None = None
    delivery_hours: Decimal | None = None
    observation_date: date | None = None
    timestamp: datetime | None = None
    available_at: datetime | None = None
    revision: int = 0
    status: ObservationStatus | str = ObservationStatus.FINAL
    is_eligible: bool = True
    is_additive: bool = True
    group_key: str | None = None
    source_reference: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        if self.value is not None:
            object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        if self.weight is not None:
            object.__setattr__(self, "weight", _non_negative_decimal(self.weight, "weight"))
        if self.volume is not None:
            object.__setattr__(self, "volume", _non_negative_decimal(self.volume, "volume"))
        if self.quantity is not None:
            object.__setattr__(self, "quantity", _non_negative_decimal(self.quantity, "quantity"))
        if self.duration_hours is not None:
            object.__setattr__(self, "duration_hours", _non_negative_decimal(self.duration_hours, "duration_hours"))
        if self.delivery_hours is not None:
            object.__setattr__(self, "delivery_hours", _non_negative_decimal(self.delivery_hours, "delivery_hours"))
        object.__setattr__(self, "observation_date", _opt_date(self.observation_date, "observation_date"))
        object.__setattr__(self, "timestamp", _opt_utc(self.timestamp, "timestamp"))
        object.__setattr__(self, "available_at", _opt_utc(self.available_at, "available_at"))
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 0:
            raise ValueError("revision must be a non-negative integer")
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        if not isinstance(self.is_eligible, bool):
            raise TypeError("is_eligible must be a bool")
        if not isinstance(self.is_additive, bool):
            raise TypeError("is_additive must be a bool")
        object.__setattr__(self, "group_key", _opt_text(self.group_key, "group_key"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class ExcludedObservationRecord:
    """Audit entry explaining why a candidate observation was excluded from an aggregate."""

    observation_id: str
    revision: int
    reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class AggregationCoverage:
    """Coverage metrics comparing included vs expected observation count and weight."""

    expected_count: int
    included_count: int
    excluded_count: int
    expected_weight: Decimal
    included_weight: Decimal
    count_coverage_ratio: Decimal
    weight_coverage_ratio: Decimal
    is_complete: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class AggregationProvenance:
    """Version-preserving audit trail for an :class:`AggregationResult`."""

    method: AggregationMethodKind
    as_of: date | datetime | None = None
    observation_versions: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))
    core_convention_used: str | None = None
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE
    notes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "method",
            self.method if isinstance(self.method, AggregationMethodKind) else AggregationMethodKind(str(self.method)),
        )
        object.__setattr__(self, "observation_versions", _freeze_meta(self.observation_versions))
        object.__setattr__(self, "core_convention_used", _opt_text(self.core_convention_used, "core_convention_used"))
        object.__setattr__(
            self,
            "missing_policy",
            self.missing_policy
            if isinstance(self.missing_policy, MissingObservationHandling)
            else MissingObservationHandling(str(self.missing_policy)),
        )
        object.__setattr__(self, "notes", _freeze_meta(self.notes))


@dataclass(frozen=True, slots=True, kw_only=True)
class AggregationResult:
    """Structured observable aggregation result (Section 31.3)."""

    value: Decimal
    unit: str
    currency: str | None
    included_observations: tuple[str, ...]
    excluded_observations: tuple[ExcludedObservationRecord, ...]
    expected_weight: Decimal
    included_weight: Decimal
    coverage: AggregationCoverage
    methodology_reference: str
    status: ObservationStatus
    provenance: AggregationProvenance

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "included_observations", tuple(_text(i, "included_observation") for i in self.included_observations))
        object.__setattr__(self, "excluded_observations", tuple(self.excluded_observations))
        object.__setattr__(self, "expected_weight", _non_negative_decimal(self.expected_weight, "expected_weight"))
        object.__setattr__(self, "included_weight", _non_negative_decimal(self.included_weight, "included_weight"))
        if not isinstance(self.coverage, AggregationCoverage):
            raise TypeError("coverage must be an AggregationCoverage")
        object.__setattr__(self, "methodology_reference", _text(self.methodology_reference, "methodology_reference"))
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        if not isinstance(self.provenance, AggregationProvenance):
            raise TypeError("provenance must be an AggregationProvenance")

    @property
    def is_final(self) -> bool:
        """True only when status is FINAL/CORRECTED and coverage is complete."""
        return self.status in (ObservationStatus.FINAL, ObservationStatus.CORRECTED) and self.coverage.is_complete
