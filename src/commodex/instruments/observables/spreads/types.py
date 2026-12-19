"""Immutable data models and vocabularies for commodity spread observables (Section 11)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Literal

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.quotation.enums import SpreadQuotationMode, SpreadType
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus

__all__ = (
    "SpreadType",
    "SpreadQuotationMode",
    "SpreadCategory",
    "SpreadOriginKind",
    "TimingSynchronisationPolicy",
    "SpreadAdjustment",
    "SpreadLegObservation",
    "SpreadProvenance",
    "SpreadObservation",
)


class SpreadCategory(StrEnum):
    """Commodity spread observable taxonomy (Section 11)."""

    CALENDAR = "calendar"
    LOCATION = "location"
    BASIS = "basis"
    QUALITY = "quality"
    INTERCOMMODITY = "intercommodity"
    CRACK = "crack"
    SPARK = "spark"
    DARK = "dark"
    CLEAN_SPARK = "clean_spark"
    CLEAN_DARK = "clean_dark"
    CRUSH = "crush"
    FREIGHT = "freight"
    PROCESSING = "processing"
    RATIO = "ratio"
    CUSTOM = "custom"


class SpreadOriginKind(StrEnum):
    """Distinguishes directly quoted market spreads from leg-derived spreads (Section 11)."""

    DIRECTLY_OBSERVED = "directly_observed"
    DERIVED_FROM_LEGS = "derived_from_legs"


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


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime, UTCTimestamp, or None")


def _exact_date(value: date, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date")
    return value


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class TimingSynchronisationPolicy:
    """Controls maximum permissible timestamp mismatch and date alignment across spread legs."""

    max_timing_mismatch: timedelta | None = None
    require_same_reference_date: bool = True
    require_timestamps: bool = False

    def __post_init__(self) -> None:
        if self.max_timing_mismatch is not None:
            if not isinstance(self.max_timing_mismatch, timedelta) or self.max_timing_mismatch < timedelta(0):
                raise ValueError("max_timing_mismatch must be a non-negative timedelta or None")
        if type(self.require_same_reference_date) is not bool:
            raise TypeError("require_same_reference_date must be bool")
        if type(self.require_timestamps) is not bool:
            raise TypeError("require_timestamps must be bool")


@dataclass(frozen=True, slots=True, kw_only=True)
class SpreadAdjustment:
    """Explicit additive location, grade, quality, transport, or processing adjustment."""

    adjustment_type: str
    amount: Decimal
    currency: str
    unit: str
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "adjustment_type", _text(self.adjustment_type, "adjustment_type").lower())
        object.__setattr__(self, "amount", _exact_decimal(self.amount, "amount"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True, kw_only=True)
class SpreadLegObservation:
    """Single leg price observation carrying independent timestamp, unit, currency, location, and grade."""

    leg_id: str
    observable_id: str
    price: Decimal
    currency: str
    quotation_unit: str
    reference_date: date
    observed_at: datetime | None = None
    published_at: datetime | None = None
    sign: Literal[1, -1] = 1
    ratio: Decimal = Decimal("1")
    location: str | None = None
    grade: str | None = None
    delivery_period: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        object.__setattr__(self, "observable_id", _text(self.observable_id, "observable_id"))
        object.__setattr__(self, "price", _exact_decimal(self.price, "price"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        if type(self.sign) is not int or self.sign not in (1, -1):
            raise ValueError("sign must be +1 or -1")
        ratio_d = _exact_decimal(self.ratio, "ratio")
        if ratio_d <= 0:
            raise ValueError("ratio must be positive")
        object.__setattr__(self, "ratio", ratio_d)
        object.__setattr__(self, "location", _opt_text(self.location, "location"))
        object.__setattr__(self, "grade", _opt_text(self.grade, "grade"))
        object.__setattr__(self, "delivery_period", _opt_text(self.delivery_period, "delivery_period"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def effective_timestamp(self) -> datetime | None:
        return self.observed_at or self.published_at


@dataclass(frozen=True, slots=True, kw_only=True)
class SpreadProvenance:
    """Full provenance for either a directly observed spread or a leg-derived spread."""

    origin_kind: SpreadOriginKind
    convention_id: str | None = None
    provider_id: str | None = None
    venue_id: str | None = None
    leg_observable_ids: tuple[str, ...] = ()
    timing_mismatch: timedelta | None = None
    fx_rates_applied: Mapping[str, Decimal] = field(default_factory=dict)
    unit_factors_applied: Mapping[str, Decimal] = field(default_factory=dict)
    output_divisor: Decimal = Decimal("1")
    notes: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "origin_kind", SpreadOriginKind(str(self.origin_kind).strip().lower()))
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "venue_id", _opt_text(self.venue_id, "venue_id"))
        object.__setattr__(self, "leg_observable_ids", tuple(str(x) for x in self.leg_observable_ids))
        if self.timing_mismatch is not None:
            if not isinstance(self.timing_mismatch, timedelta) or self.timing_mismatch < timedelta(0):
                raise ValueError("timing_mismatch must be a non-negative timedelta or None")
        object.__setattr__(
            self,
            "fx_rates_applied",
            MappingProxyType(
                {str(k): _exact_decimal(v, f"fx_rates_applied[{k}]") for k, v in sorted(self.fx_rates_applied.items())}
            ),
        )
        object.__setattr__(
            self,
            "unit_factors_applied",
            MappingProxyType(
                {
                    str(k): _exact_decimal(v, f"unit_factors_applied[{k}]")
                    for k, v in sorted(self.unit_factors_applied.items())
                }
            ),
        )
        div = _exact_decimal(self.output_divisor, "output_divisor")
        if div <= 0:
            raise ValueError("output_divisor must be positive")
        object.__setattr__(self, "output_divisor", div)
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")


@dataclass(frozen=True, slots=True, kw_only=True)
class SpreadObservation:
    """Immutable commodity spread observation (either directly observed or derived from leg observations)."""

    spread_id: str
    category: SpreadCategory | str
    value: Decimal
    currency: str
    quotation_unit: str
    reference_date: date
    quotation_mode: SpreadQuotationMode | str = SpreadQuotationMode.DIFFERENCE
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    origin_kind: SpreadOriginKind | str = SpreadOriginKind.DIRECTLY_OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    observed_at: datetime | None = None
    published_at: datetime | None = None
    legs: tuple[SpreadLegObservation, ...] = ()
    adjustments: tuple[SpreadAdjustment, ...] = ()
    provenance: SpreadProvenance | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "spread_id", _text(self.spread_id, "spread_id"))
        object.__setattr__(self, "category", SpreadCategory(str(self.category).strip().lower()))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(
            self,
            "quotation_mode",
            SpreadQuotationMode(str(self.quotation_mode).strip().lower()),
        )
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        origin_k = SpreadOriginKind(str(self.origin_kind).strip().lower())
        object.__setattr__(self, "origin_kind", origin_k)
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        legs_t = tuple(self.legs)
        if any(not isinstance(leg, SpreadLegObservation) for leg in legs_t):
            raise TypeError("legs must contain SpreadLegObservation instances")
        object.__setattr__(self, "legs", legs_t)
        adj_t = tuple(self.adjustments)
        if any(not isinstance(a, SpreadAdjustment) for a in adj_t):
            raise TypeError("adjustments must contain SpreadAdjustment instances")
        object.__setattr__(self, "adjustments", adj_t)
        if self.provenance is None:
            object.__setattr__(
                self,
                "provenance",
                SpreadProvenance(
                    origin_kind=origin_k,
                    leg_observable_ids=tuple(leg.observable_id for leg in legs_t),
                ),
            )
        elif not isinstance(self.provenance, SpreadProvenance):
            raise TypeError("provenance must be a SpreadProvenance or None")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_directly_observed(self) -> bool:
        return self.origin_kind is SpreadOriginKind.DIRECTLY_OBSERVED

    @property
    def is_derived(self) -> bool:
        return self.origin_kind is SpreadOriginKind.DERIVED_FROM_LEGS
