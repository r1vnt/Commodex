"""Immutable data structures and vocabularies for commodity production observables (Section 19)."""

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
    "ProductionCategory",
    "ProductionBasisKind",
    "ProductionMeasurementKind",
    "CurtailmentReason",
    "ProductionObservation",
    "ProductionShortfallObservation",
    "EfficiencyObservation",
    "HeatRateObservation",
    "ProductionLossObservation",
)

_ZERO = Decimal("0")


class ProductionCategory(StrEnum):
    """Production observable categories covering Section 19.1."""

    GENERATION = "generation"
    OIL_PRODUCTION = "oil_production"
    GAS_PRODUCTION = "gas_production"
    MINING_OUTPUT = "mining_output"
    REFINING = "refining"
    PROCESSING = "processing"
    AGRICULTURAL_YIELD = "agricultural_yield"
    PLANT_OUTPUT = "plant_output"
    FEEDSTOCK_CONSUMPTION = "feedstock_consumption"
    CURTAILMENT = "curtailment"
    AVAILABILITY = "availability"
    EFFICIENCY = "efficiency"
    HEAT_RATE = "heat_rate"
    LOSSES = "losses"
    SHORTFALL = "shortfall"
    CUSTOM = "custom"


class ProductionBasisKind(StrEnum):
    """Strict provenance boundary separating actual output, forecasts, and theoretical capacity (Section 19.1)."""

    ACTUAL = "actual"
    FORECAST = "forecast"
    THEORETICAL_CAPACITY = "theoretical_capacity"
    AVAILABLE_CAPACITY = "available_capacity"
    CURTAILED = "curtailed"
    DEEMED = "deemed"
    SHORTFALL = "shortfall"


class ProductionMeasurementKind(StrEnum):
    """Dimensional form of a production observation."""

    VOLUME = "volume"
    RATE = "rate"
    YIELD_PER_AREA = "yield_per_area"
    RATIO = "ratio"
    HEAT_RATE = "heat_rate"


class CurtailmentReason(StrEnum):
    """Operational or commercial cause of generation or production curtailment."""

    GRID_CONGESTION = "grid_congestion"
    NEGATIVE_PRICING = "negative_pricing"
    ECONOMIC_DISPATCH = "economic_dispatch"
    ENVIRONMENTAL_LIMIT = "environmental_limit"
    MAINTENANCE = "maintenance"
    FORCE_MAJEURE = "force_majeure"
    OPERATOR_DIRECTIVE = "operator_directive"
    CUSTOM = "custom"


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
class ProductionObservation:
    """Immutable production, consumption, curtailment, availability, forecast, or capacity observation."""

    production_id: str
    asset_id: str
    commodity: str
    value: Decimal
    unit: str
    category: ProductionCategory | str = ProductionCategory.PLANT_OUTPUT
    basis_kind: ProductionBasisKind | str = ProductionBasisKind.ACTUAL
    measurement_kind: ProductionMeasurementKind | str = ProductionMeasurementKind.VOLUME
    interval: ObservationWindow | None = None
    reference_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    forecast_issued_at: datetime | None = None
    location: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "production_id", _text(self.production_id, "production_id"))
        object.__setattr__(self, "asset_id", _text(self.asset_id, "asset_id"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "value", _non_negative_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "category", ProductionCategory(str(self.category).strip().lower()))
        bk = ProductionBasisKind(str(self.basis_kind).strip().lower())
        object.__setattr__(self, "basis_kind", bk)
        object.__setattr__(
            self, "measurement_kind", ProductionMeasurementKind(str(self.measurement_kind).strip().lower())
        )
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        object.__setattr__(self, "reference_date", _opt_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        f_ts = _opt_utc(self.forecast_issued_at, "forecast_issued_at")
        if bk is ProductionBasisKind.FORECAST and f_ts is None:
            raise ValueError("FORECAST production observation requires forecast_issued_at")
        object.__setattr__(self, "forecast_issued_at", f_ts)
        object.__setattr__(self, "location", _opt_text(self.location, "location"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_actual(self) -> bool:
        return self.basis_kind is ProductionBasisKind.ACTUAL

    @property
    def is_forecast(self) -> bool:
        return self.basis_kind is ProductionBasisKind.FORECAST

    @property
    def is_theoretical_capacity(self) -> bool:
        return self.basis_kind is ProductionBasisKind.THEORETICAL_CAPACITY


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductionShortfallObservation:
    """Explicit production shortfall ``max(0, target - actual)`` for parametric protection or supply contracts."""

    shortfall_id: str
    asset_id: str
    commodity: str
    target_value: Decimal
    actual_value: Decimal
    shortfall_value: Decimal
    unit: str
    target_basis: ProductionBasisKind
    reference_date: date | None = None
    interval: ObservationWindow | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "shortfall_id", _text(self.shortfall_id, "shortfall_id"))
        object.__setattr__(self, "asset_id", _text(self.asset_id, "asset_id"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "target_value", _non_negative_decimal(self.target_value, "target_value"))
        object.__setattr__(self, "actual_value", _non_negative_decimal(self.actual_value, "actual_value"))
        object.__setattr__(self, "shortfall_value", _non_negative_decimal(self.shortfall_value, "shortfall_value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "target_basis", ProductionBasisKind(str(self.target_basis).strip().lower()))
        object.__setattr__(self, "reference_date", _opt_date(self.reference_date, "reference_date"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class EfficiencyObservation:
    """Conversion or thermal efficiency observation (ratio in ``(0, 1]`` or percentage)."""

    efficiency_id: str
    asset_id: str
    efficiency_ratio: Decimal
    reference_date: date | None = None
    interval: ObservationWindow | None = None
    basis: str = "thermal_efficiency"
    source_reference: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "efficiency_id", _text(self.efficiency_id, "efficiency_id"))
        object.__setattr__(self, "asset_id", _text(self.asset_id, "asset_id"))
        er = _exact_decimal(self.efficiency_ratio, "efficiency_ratio")
        if er <= _ZERO:
            raise ValueError(f"efficiency_ratio must be strictly positive (got {er})")
        object.__setattr__(self, "efficiency_ratio", er)
        object.__setattr__(self, "reference_date", _opt_date(self.reference_date, "reference_date"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        object.__setattr__(self, "basis", _text(self.basis, "basis"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class HeatRateObservation:
    """Power-plant thermal heat rate observation (fuel energy per unit electrical output)."""

    heat_rate_id: str
    asset_id: str
    value: Decimal
    unit: str = "MWh_th/MWh_e"
    reference_date: date | None = None
    interval: ObservationWindow | None = None
    heating_basis: str = "lhv"
    source_reference: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "heat_rate_id", _text(self.heat_rate_id, "heat_rate_id"))
        object.__setattr__(self, "asset_id", _text(self.asset_id, "asset_id"))
        hr = _exact_decimal(self.value, "value")
        if hr <= _ZERO:
            raise ValueError(f"heat_rate value must be strictly positive (got {hr})")
        object.__setattr__(self, "value", hr)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "reference_date", _opt_date(self.reference_date, "reference_date"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        object.__setattr__(self, "heating_basis", _text(self.heating_basis, "heating_basis").lower())
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductionLossObservation:
    """Measured technical, flare, boil-off, shrinkage, or line loss during production/processing."""

    loss_id: str
    asset_id: str
    commodity: str
    value: Decimal
    unit: str
    loss_type: str = "technical_loss"
    reference_date: date | None = None
    interval: ObservationWindow | None = None
    source_reference: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "loss_id", _text(self.loss_id, "loss_id"))
        object.__setattr__(self, "asset_id", _text(self.asset_id, "asset_id"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "value", _non_negative_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "loss_type", _text(self.loss_type, "loss_type").lower())
        object.__setattr__(self, "reference_date", _opt_date(self.reference_date, "reference_date"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))
