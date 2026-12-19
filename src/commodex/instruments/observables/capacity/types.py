"""Immutable data models and vocabularies for commodity capacity observables (Section 21)."""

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
    "CapacityCategory",
    "CapacityDimensionKind",
    "CapacityAssetKind",
    "CapacityFirmness",
    "OutageKind",
    "CapacityObservation",
)

_ZERO = Decimal("0")


class CapacityCategory(StrEnum):
    """Capacity observable stages and operational states (Section 21.1)."""

    TECHNICAL = "technical"
    AVAILABLE = "available"
    BOOKED = "booked"
    RESERVED = "reserved"
    NOMINATED = "nominated"
    CONFIRMED = "confirmed"
    UTILISED = "utilised"
    REMAINING = "remaining"
    RESTRICTED = "restricted"
    DERATED = "derated"
    OUTAGE = "outage"


class CapacityDimensionKind(StrEnum):
    """Strict dimensional distinction between storage stock capacity and throughput-rate capacity (Section 21.1)."""

    STOCK = "stock"
    THROUGHPUT_RATE = "throughput_rate"


class CapacityAssetKind(StrEnum):
    """Infrastructure asset class to which a capacity observation applies."""

    PIPELINE = "pipeline"
    TRANSMISSION = "transmission"
    GENERATION = "generation"
    STORAGE = "storage"
    TERMINAL = "terminal"
    PROCESSING = "processing"
    CUSTOM = "custom"


class CapacityFirmness(StrEnum):
    """Contractual firmness of booked or available capacity."""

    FIRM = "firm"
    INTERRUPTIBLE = "interruptible"
    CONDITIONAL = "conditional"
    BACKHAUL = "backhaul"
    BUNDLED = "bundled"
    UNBUNDLED = "unbundled"


class OutageKind(StrEnum):
    """Classification of an operational capacity outage."""

    PLANNED = "planned"
    UNPLANNED = "unplanned"
    FORCED = "forced"
    PARTIAL = "partial"
    FULL = "full"


def _non_negative_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    if dec < _ZERO:
        raise ValueError(f"{name} cannot be negative (got {dec})")
    return dec


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime, UTCTimestamp, or None")


def _opt_date(value: date | None, name: str) -> date | None:
    if value is None:
        return None
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date or None")
    return value


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class CapacityObservation:
    """Immutable infrastructure capacity observation distinguishing stock vs throughput-rate dimensions."""

    capacity_id: str
    asset_id: str
    value: Decimal
    unit: str
    category: CapacityCategory | str = CapacityCategory.TECHNICAL
    dimension_kind: CapacityDimensionKind | str = CapacityDimensionKind.THROUGHPUT_RATE
    asset_kind: CapacityAssetKind | str = CapacityAssetKind.CUSTOM
    firmness: CapacityFirmness | str | None = None
    commodity: str | None = None
    direction: str | None = None
    interval: ObservationWindow | None = None
    as_of_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    location: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "capacity_id", _text(self.capacity_id, "capacity_id"))
        object.__setattr__(self, "asset_id", _text(self.asset_id, "asset_id"))
        object.__setattr__(self, "value", _non_negative_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "category", CapacityCategory(str(self.category).strip().lower()))
        object.__setattr__(
            self, "dimension_kind", CapacityDimensionKind(str(self.dimension_kind).strip().lower())
        )
        object.__setattr__(self, "asset_kind", CapacityAssetKind(str(self.asset_kind).strip().lower()))
        if self.firmness is not None:
            object.__setattr__(self, "firmness", CapacityFirmness(str(self.firmness).strip().lower()))
        object.__setattr__(self, "commodity", _opt_text(self.commodity, "commodity"))
        object.__setattr__(self, "direction", _opt_text(self.direction, "direction"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        object.__setattr__(self, "as_of_date", _opt_date(self.as_of_date, "as_of_date"))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "location", _opt_text(self.location, "location"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_stock_measure(self) -> bool:
        return self.dimension_kind is CapacityDimensionKind.STOCK

    @property
    def is_throughput_rate(self) -> bool:
        return self.dimension_kind is CapacityDimensionKind.THROUGHPUT_RATE
