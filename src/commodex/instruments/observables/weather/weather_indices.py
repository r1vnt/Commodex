"""Contractual weather index observations and aggregators (Section 24.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .cooling_degree_days import compute_cumulative_cdd
from .enums import TemperatureUnit, WeatherIndexKind
from .growing_degree_days import compute_cumulative_gdd
from .heating_degree_days import compute_cumulative_hdd
from .precipitation import accumulate_precipitation
from .temperature import convert_absolute_temperature
from .types import (
    DegreeDayObservation,
    WeatherObservation,
    _coerce_temp_unit,
    _exact_decimal,
    _freeze_meta,
    _opt_text,
    _opt_utc,
    _req_date,
)

__all__ = (
    "WeatherIndexObservation",
    "create_weather_index_observation",
    "compute_degree_day_index",
    "compute_weather_index",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class WeatherIndexObservation:
    """Immutable contractual weather index observation spanning a defined accumulation period."""

    index_id: str
    station_reference: str
    index_kind: WeatherIndexKind | str
    value: Decimal
    unit: str
    period_start: date
    period_end: date
    observation_count: int = 0
    contains_forecasts: bool = False
    methodology_reference: str | None = None
    source_reference: str | None = None
    published_at: datetime | None = None
    origin: ObservationOrigin | str = ObservationOrigin.CALCULATED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "index_id", _text(self.index_id, "index_id"))
        object.__setattr__(self, "station_reference", _text(self.station_reference, "station_reference"))
        object.__setattr__(
            self,
            "index_kind",
            self.index_kind if isinstance(self.index_kind, WeatherIndexKind) else WeatherIndexKind(str(self.index_kind)),
        )
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        p_start = _req_date(self.period_start, "period_start")
        p_end = _req_date(self.period_end, "period_end")
        if p_end < p_start:
            raise ValueError("period_end cannot precede period_start")
        object.__setattr__(self, "period_start", p_start)
        object.__setattr__(self, "period_end", p_end)
        if isinstance(self.observation_count, bool) or not isinstance(self.observation_count, int) or self.observation_count < 0:
            raise ValueError("observation_count must be a non-negative integer")
        if not isinstance(self.contains_forecasts, bool):
            raise TypeError("contains_forecasts must be a bool")
        object.__setattr__(self, "methodology_reference", _opt_text(self.methodology_reference, "methodology_reference"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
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


def create_weather_index_observation(
    index_id: str,
    *,
    station_reference: str,
    index_kind: WeatherIndexKind | str,
    value: Decimal | int | str,
    unit: str,
    period_start: date,
    period_end: date,
    **kwargs: Any,
) -> WeatherIndexObservation:
    """Create an immutable :class:`WeatherIndexObservation`."""
    return WeatherIndexObservation(
        index_id=index_id,
        station_reference=station_reference,
        index_kind=index_kind,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        period_start=period_start,
        period_end=period_end,
        **kwargs,
    )


def compute_degree_day_index(
    daily_degree_days: Sequence[DegreeDayObservation],
    *,
    index_id: str,
    index_kind: WeatherIndexKind,
    period_start: date,
    period_end: date,
    target_unit: TemperatureUnit | str | None = None,
    allow_forecasts: bool = False,
) -> WeatherIndexObservation:
    """Aggregate daily HDD/CDD/GDD observations into a contractual :class:`WeatherIndexObservation`."""
    if not daily_degree_days:
        raise ValueError("daily_degree_days cannot be empty")
    unit = _coerce_temp_unit(target_unit if target_unit is not None else daily_degree_days[0].temperature_unit)
    if index_kind is WeatherIndexKind.CUMULATIVE_HDD:
        val = compute_cumulative_hdd(daily_degree_days, target_unit=unit, allow_forecasts=allow_forecasts)
        unit_label = f"HDD({unit.value})"
    elif index_kind is WeatherIndexKind.CUMULATIVE_CDD:
        val = compute_cumulative_cdd(daily_degree_days, target_unit=unit, allow_forecasts=allow_forecasts)
        unit_label = f"CDD({unit.value})"
    elif index_kind is WeatherIndexKind.CUMULATIVE_GDD:
        val = compute_cumulative_gdd(daily_degree_days, target_unit=unit, allow_forecasts=allow_forecasts)
        unit_label = f"GDD({unit.value})"
    else:
        raise ValueError(f"Unsupported degree-day index kind: {index_kind.value!r}")

    return WeatherIndexObservation(
        index_id=index_id,
        station_reference=daily_degree_days[0].station_reference,
        index_kind=index_kind,
        value=val,
        unit=unit_label,
        period_start=period_start,
        period_end=period_end,
        observation_count=len(daily_degree_days),
        contains_forecasts=any(d.is_forecast for d in daily_degree_days),
        origin=ObservationOrigin.CALCULATED,
    )


def compute_weather_index(
    observations: Sequence[WeatherObservation],
    *,
    index_id: str,
    index_kind: WeatherIndexKind,
    period_start: date,
    period_end: date,
    target_unit: str | None = None,
    allow_forecasts: bool = False,
) -> WeatherIndexObservation:
    """Aggregate realised weather observations into a contractual :class:`WeatherIndexObservation`."""
    if not observations:
        raise ValueError("observations cannot be empty")
    if not allow_forecasts and any(o.is_forecast for o in observations):
        raise ValueError("Cannot mix forecast observations in weather index calculation without allow_forecasts=True")

    station = observations[0].station_reference
    has_fc = any(o.is_forecast for o in observations)

    if index_kind is WeatherIndexKind.CUMULATIVE_AVERAGE_TEMPERATURE:
        t_unit = _coerce_temp_unit(target_unit if target_unit is not None else observations[0].unit)
        val = sum((convert_absolute_temperature(o.value, o.unit, t_unit) for o in observations), _ZERO)
        unit_out = f"CAT({t_unit.value})"
    elif index_kind in (
        WeatherIndexKind.CUMULATIVE_PRECIPITATION,
        WeatherIndexKind.CUMULATIVE_RAINFALL,
        WeatherIndexKind.CUMULATIVE_SNOWFALL,
    ):
        unit_out = target_unit or observations[0].unit
        val = accumulate_precipitation(observations, target_unit=unit_out, allow_forecasts=allow_forecasts)
    elif index_kind is WeatherIndexKind.AVERAGE_WIND_SPEED:
        unit_out = target_unit or observations[0].unit
        val = sum((o.value for o in observations), _ZERO) / Decimal(len(observations))
    elif index_kind is WeatherIndexKind.CUMULATIVE_SOLAR_IRRADIANCE:
        unit_out = target_unit or observations[0].unit
        val = sum((o.value for o in observations), _ZERO)
    else:
        raise ValueError(f"Unsupported weather index kind for WeatherObservation sequence: {index_kind.value!r}")

    return WeatherIndexObservation(
        index_id=index_id,
        station_reference=station,
        index_kind=index_kind,
        value=val,
        unit=unit_out,
        period_start=period_start,
        period_end=period_end,
        observation_count=len(observations),
        contains_forecasts=has_fc,
        origin=ObservationOrigin.CALCULATED,
    )
