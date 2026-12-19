"""Externally supplied weather forecast observations with full forecast time dimensions (Section 24.4).

Actual numerical weather prediction and forecast modelling remain external.
Forecast values must never be mixed with realised observations in contractual settlement
unless expressly permitted.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.durations import elapsed_hours
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow
from .enums import ForecastType, WeatherVariable
from .types import (
    WeatherObservation,
    _exact_decimal,
    _freeze_meta,
    _non_negative_decimal,
    _opt_date,
    _opt_text,
    _req_utc,
)

__all__ = (
    "WeatherForecastObservation",
    "create_weather_forecast",
    "compute_forecast_horizon_hours",
    "compute_ensemble_mean",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class WeatherForecastObservation:
    """Immutable externally supplied weather forecast with all Section 24.4 time & model dimensions."""

    forecast_id: str
    station_reference: str
    variable: WeatherVariable | str
    value: Decimal
    unit: str
    issued_at: datetime
    available_at: datetime
    target_time: datetime
    horizon_hours: Decimal
    model_reference: str
    forecast_type: ForecastType | str = ForecastType.DETERMINISTIC
    ensemble_member: str | None = None
    forecast_revision: int = 0
    target_interval: ObservationWindow | None = None
    target_date: date | None = None
    source_reference: str | None = None
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "forecast_id", _text(self.forecast_id, "forecast_id"))
        object.__setattr__(self, "station_reference", _text(self.station_reference, "station_reference"))
        object.__setattr__(
            self,
            "variable",
            self.variable if isinstance(self.variable, WeatherVariable) else WeatherVariable(str(self.variable)),
        )
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        issued = _req_utc(self.issued_at, "issued_at")
        available = _req_utc(self.available_at, "available_at")
        target = _req_utc(self.target_time, "target_time")
        if available < issued:
            raise ValueError("available_at cannot precede issued_at")
        if target < issued:
            raise ValueError("target_time cannot precede issued_at")
        object.__setattr__(self, "issued_at", issued)
        object.__setattr__(self, "available_at", available)
        object.__setattr__(self, "target_time", target)
        object.__setattr__(self, "horizon_hours", _non_negative_decimal(self.horizon_hours, "horizon_hours"))
        object.__setattr__(self, "model_reference", _text(self.model_reference, "model_reference"))
        object.__setattr__(
            self,
            "forecast_type",
            self.forecast_type if isinstance(self.forecast_type, ForecastType) else ForecastType(str(self.forecast_type)),
        )
        object.__setattr__(self, "ensemble_member", _opt_text(self.ensemble_member, "ensemble_member"))
        if isinstance(self.forecast_revision, bool) or not isinstance(self.forecast_revision, int) or self.forecast_revision < 0:
            raise ValueError("forecast_revision must be a non-negative integer")
        if self.target_interval is not None and not isinstance(self.target_interval, ObservationWindow):
            raise TypeError("target_interval must be an ObservationWindow or None")
        object.__setattr__(self, "target_date", _opt_date(self.target_date, "target_date"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_forecast(self) -> bool:
        """Always True for forecast observations."""
        return True

    def to_weather_observation(self) -> WeatherObservation:
        """Project to a :class:`WeatherObservation` explicitly tagged ``is_forecast=True``."""
        return WeatherObservation(
            observation_id=self.forecast_id,
            station_reference=self.station_reference,
            variable=self.variable,
            value=self.value,
            unit=self.unit,
            observation_interval=self.target_interval,
            observation_timestamp=self.target_time,
            observation_date=self.target_date or self.target_time.date(),
            source_reference=self.source_reference,
            revision=self.forecast_revision,
            is_forecast=True,
            origin=ObservationOrigin.CALCULATED,
            status=self.status,
            published_at=self.available_at,
            metadata={
                "model_reference": self.model_reference,
                "ensemble_member": self.ensemble_member,
                "issued_at": self.issued_at.isoformat(),
                "horizon_hours": str(self.horizon_hours),
            },
        )


def compute_forecast_horizon_hours(issued_at: datetime, target_time: datetime) -> Decimal:
    """Compute exact forecast lead time in hours ``target_time - issued_at``."""
    issued = _req_utc(issued_at, "issued_at")
    target = _req_utc(target_time, "target_time")
    if target < issued:
        raise ValueError("target_time cannot precede issued_at")
    return elapsed_hours(issued, target, as_decimal=True)


def create_weather_forecast(
    forecast_id: str,
    *,
    station_reference: str,
    variable: WeatherVariable | str,
    value: Decimal | int | str,
    unit: str,
    issued_at: datetime,
    available_at: datetime,
    target_time: datetime,
    model_reference: str,
    horizon_hours: Decimal | int | str | None = None,
    **kwargs: Any,
) -> WeatherForecastObservation:
    """Create an immutable :class:`WeatherForecastObservation` (auto-computing horizon if omitted)."""
    horizon = (
        compute_forecast_horizon_hours(issued_at, target_time)
        if horizon_hours is None
        else _non_negative_decimal(horizon_hours, "horizon_hours")
    )
    return WeatherForecastObservation(
        forecast_id=forecast_id,
        station_reference=station_reference,
        variable=variable,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        issued_at=issued_at,
        available_at=available_at,
        target_time=target_time,
        horizon_hours=horizon,
        model_reference=model_reference,
        **kwargs,
    )


def compute_ensemble_mean(
    members: Sequence[WeatherForecastObservation],
    *,
    forecast_id: str,
) -> WeatherForecastObservation:
    """Compute arithmetic ensemble mean across compatible ensemble member forecasts."""
    if not members:
        raise ValueError("members cannot be empty")
    first = members[0]
    for m in members[1:]:
        if m.station_reference != first.station_reference:
            raise ValueError("All ensemble members must share station_reference")
        if m.variable is not first.variable:
            raise ValueError("All ensemble members must share variable")
        if m.unit != first.unit:
            raise ValueError("All ensemble members must share unit")
        if m.target_time != first.target_time:
            raise ValueError("All ensemble members must share target_time")
        if m.issued_at != first.issued_at:
            raise ValueError("All ensemble members must share issued_at")

    mean_val = sum((m.value for m in members), _ZERO) / Decimal(len(members))
    return WeatherForecastObservation(
        forecast_id=forecast_id,
        station_reference=first.station_reference,
        variable=first.variable,
        value=mean_val,
        unit=first.unit,
        issued_at=first.issued_at,
        available_at=max(m.available_at for m in members),
        target_time=first.target_time,
        horizon_hours=first.horizon_hours,
        model_reference=first.model_reference,
        forecast_type=ForecastType.ENSEMBLE_MEAN,
        ensemble_member="ensemble_mean",
        forecast_revision=first.forecast_revision,
        target_interval=first.target_interval,
        target_date=first.target_date,
        metadata={"member_count": len(members)},
    )
