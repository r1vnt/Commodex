"""Immutable core data models and validation helpers for weather observables (Section 24.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow
from .enums import (
    TemperatureMethodology,
    TemperatureUnit,
    WeatherQualityFlag,
    WeatherVariable,
)

__all__ = (
    "WeatherObservation",
    "DegreeDayObservation",
)

_ZERO = Decimal("0")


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


def _positive_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec <= _ZERO:
        raise ValueError(f"{name} must be strictly positive (got {dec})")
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


def _opt_date(value: date | None, name: str) -> date | None:
    if value is None:
        return None
    return _req_date(value, name)


def _opt_latitude(value: Decimal | int | str | None) -> Decimal | None:
    if value is None:
        return None
    lat = _exact_decimal(value, "latitude")
    if lat < Decimal("-90") or lat > Decimal("90"):
        raise ValueError(f"latitude must be in [-90, 90] (got {lat})")
    return lat


def _opt_longitude(value: Decimal | int | str | None) -> Decimal | None:
    if value is None:
        return None
    lon = _exact_decimal(value, "longitude")
    if lon < Decimal("-180") or lon > Decimal("180"):
        raise ValueError(f"longitude must be in [-180, 180] (got {lon})")
    return lon


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


def _coerce_quality_flags(flags: tuple[WeatherQualityFlag | str, ...]) -> tuple[WeatherQualityFlag, ...]:
    return tuple(
        f if isinstance(f, WeatherQualityFlag) else WeatherQualityFlag(str(f))
        for f in flags
    )


def _coerce_temp_unit(unit: TemperatureUnit | str) -> TemperatureUnit:
    if isinstance(unit, TemperatureUnit):
        return unit
    s = str(unit).strip().replace("°", "").upper()
    if s in ("C", "CELSIUS", "DEGC"):
        return TemperatureUnit.CELSIUS
    if s in ("F", "FAHRENHEIT", "DEGF"):
        return TemperatureUnit.FAHRENHEIT
    if s in ("K", "KELVIN"):
        return TemperatureUnit.KELVIN
    raise ValueError(f"Unsupported temperature unit: {unit!r}")


@dataclass(frozen=True, slots=True, kw_only=True)
class WeatherObservation:
    """Immutable realised weather observation record (Section 24.2).

    Station coordinates (latitude/longitude/elevation) are optional because they should
    generally be resolved from a reusable :class:`WeatherStationDefinition` via ``station_reference``.
    """

    observation_id: str
    station_reference: str
    variable: WeatherVariable | str
    value: Decimal
    unit: str
    observation_interval: ObservationWindow | None = None
    observation_timestamp: datetime | None = None
    observation_date: date | None = None
    latitude: Decimal | None = None
    longitude: Decimal | None = None
    elevation: Decimal | None = None
    measurement_method: str | None = None
    quality_flags: tuple[WeatherQualityFlag, ...] = ()
    source_reference: str | None = None
    revision: int = 0
    is_forecast: bool = False
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "station_reference", _text(self.station_reference, "station_reference"))
        object.__setattr__(
            self,
            "variable",
            self.variable if isinstance(self.variable, WeatherVariable) else WeatherVariable(str(self.variable)),
        )
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if self.observation_interval is not None and not isinstance(self.observation_interval, ObservationWindow):
            raise TypeError("observation_interval must be an ObservationWindow or None")
        object.__setattr__(self, "observation_timestamp", _opt_utc(self.observation_timestamp, "observation_timestamp"))
        object.__setattr__(self, "observation_date", _opt_date(self.observation_date, "observation_date"))
        object.__setattr__(self, "latitude", _opt_latitude(self.latitude))
        object.__setattr__(self, "longitude", _opt_longitude(self.longitude))
        if self.elevation is not None:
            object.__setattr__(self, "elevation", _exact_decimal(self.elevation, "elevation"))
        object.__setattr__(self, "measurement_method", _opt_text(self.measurement_method, "measurement_method"))
        object.__setattr__(self, "quality_flags", _coerce_quality_flags(self.quality_flags))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 0:
            raise ValueError("revision must be a non-negative integer")
        if not isinstance(self.is_forecast, bool):
            raise TypeError("is_forecast must be a bool")
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class DegreeDayObservation:
    """Immutable daily degree-day observation (HDD, CDD, or GDD) preserving contractual parameters (Section 24.3)."""

    observation_id: str
    station_reference: str
    variable: WeatherVariable
    observation_date: date
    degree_days: Decimal
    temperature_unit: TemperatureUnit
    base_temperature: Decimal
    reference_temperature: Decimal
    methodology: TemperatureMethodology | str
    upper_cap_temperature: Decimal | None = None
    is_forecast: bool = False
    source_observation_id: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.CALCULATED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "station_reference", _text(self.station_reference, "station_reference"))
        var = self.variable if isinstance(self.variable, WeatherVariable) else WeatherVariable(str(self.variable))
        if var not in (
            WeatherVariable.HEATING_DEGREE_DAYS,
            WeatherVariable.COOLING_DEGREE_DAYS,
            WeatherVariable.GROWING_DEGREE_DAYS,
        ):
            raise ValueError(f"DegreeDayObservation variable must be HDD, CDD, or GDD (got {var.value!r})")
        object.__setattr__(self, "variable", var)
        object.__setattr__(self, "observation_date", _req_date(self.observation_date, "observation_date"))
        object.__setattr__(self, "degree_days", _non_negative_decimal(self.degree_days, "degree_days"))
        object.__setattr__(self, "temperature_unit", _coerce_temp_unit(self.temperature_unit))
        object.__setattr__(self, "base_temperature", _exact_decimal(self.base_temperature, "base_temperature"))
        object.__setattr__(self, "reference_temperature", _exact_decimal(self.reference_temperature, "reference_temperature"))
        object.__setattr__(
            self,
            "methodology",
            self.methodology
            if isinstance(self.methodology, TemperatureMethodology)
            else TemperatureMethodology(str(self.methodology)),
        )
        if self.upper_cap_temperature is not None:
            cap = _exact_decimal(self.upper_cap_temperature, "upper_cap_temperature")
            if cap < self.base_temperature:
                raise ValueError("upper_cap_temperature cannot be less than base_temperature")
            object.__setattr__(self, "upper_cap_temperature", cap)
        if not isinstance(self.is_forecast, bool):
            raise TypeError("is_forecast must be a bool")
        object.__setattr__(self, "source_observation_id", _opt_text(self.source_observation_id, "source_observation_id"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))
