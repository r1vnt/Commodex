"""Validation for weather observations, degree-day inputs, forecast separation, and bounds (Section 24)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from .forecasts import WeatherForecastObservation, compute_forecast_horizon_hours
from .quality_flags import assess_weather_quality_flags
from .stations import WeatherStationRegistry
from .temperature import convert_absolute_temperature
from .types import DegreeDayObservation, WeatherObservation

__all__ = (
    "WeatherValidationIssue",
    "WeatherValidationResult",
    "ensure_no_unpermitted_forecast_mixing",
    "validate_weather_observation",
    "validate_temperature_bounds",
    "validate_forecast_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class WeatherValidationIssue:
    """Structured diagnostic emitted during weather observable validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class WeatherValidationResult:
    """Immutable validation report for weather observables."""

    is_valid: bool
    issues: tuple[WeatherValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def ensure_no_unpermitted_forecast_mixing(
    observations: Sequence[WeatherObservation | DegreeDayObservation | WeatherForecastObservation],
    *,
    allow_forecasts: bool = False,
) -> None:
    """Raise ``ValueError`` if forecast values are mixed with realised observations unless ``allow_forecasts=True``."""
    if allow_forecasts:
        return
    has_forecast = any(isinstance(o, WeatherForecastObservation) or o.is_forecast for o in observations)
    if has_forecast:
        raise ValueError(
            "Forecast observations cannot be used or mixed in contractual settlement calculations "
            "unless expressly permitted (allow_forecasts=True)"
        )


def validate_weather_observation(
    obs: WeatherObservation,
    *,
    station_registry: WeatherStationRegistry | None = None,
    require_settlement_grade: bool = False,
    allow_substituted: bool = True,
) -> WeatherValidationResult:
    """Validate station registration, quality flags, and settlement-grade suitability of a weather observation."""
    if not isinstance(obs, WeatherObservation):
        raise TypeError("obs must be a WeatherObservation")
    issues: list[WeatherValidationIssue] = []

    if station_registry is not None and not station_registry.contains(obs.station_reference):
        issues.append(
            WeatherValidationIssue(
                code="UNKNOWN_WEATHER_STATION",
                message=f"Station reference {obs.station_reference!r} is not registered",
                field_path="station_reference",
            )
        )

    qa = assess_weather_quality_flags(obs, allow_substituted=allow_substituted)
    if require_settlement_grade and not qa.is_settlement_grade:
        issues.append(
            WeatherValidationIssue(
                code="NOT_SETTLEMENT_GRADE",
                message=(
                    f"Observation {obs.observation_id!r} is not settlement-grade "
                    f"(is_forecast={obs.is_forecast}, blocking_flags={[f.value for f in qa.blocking_flags]})"
                ),
                field_path="quality_flags",
            )
        )
    elif qa.warning_flags:
        issues.append(
            WeatherValidationIssue(
                code="WEATHER_QUALITY_WARNING",
                message=f"Observation carries warning flags: {[f.value for f in qa.warning_flags]}",
                severity="warning",
                field_path="quality_flags",
            )
        )

    return WeatherValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_temperature_bounds(
    *,
    min_temp: WeatherObservation | None = None,
    mean_temp: WeatherObservation | None = None,
    max_temp: WeatherObservation | None = None,
) -> WeatherValidationResult:
    """Validate physical ordering ``T_min <= T_mean <= T_max`` across aligned daily temperature observations."""
    issues: list[WeatherValidationIssue] = []
    t_min = convert_absolute_temperature(min_temp.value, min_temp.unit, "C") if min_temp is not None else None
    t_mean = convert_absolute_temperature(mean_temp.value, mean_temp.unit, "C") if mean_temp is not None else None
    t_max = convert_absolute_temperature(max_temp.value, max_temp.unit, "C") if max_temp is not None else None

    if t_min is not None and t_max is not None and t_min > t_max:
        issues.append(
            WeatherValidationIssue(
                code="MIN_EXCEEDS_MAX_TEMPERATURE",
                message=f"Minimum temperature ({t_min} C) exceeds maximum temperature ({t_max} C)",
                field_path="min_temp",
            )
        )
    if t_min is not None and t_mean is not None and t_mean < t_min:
        issues.append(
            WeatherValidationIssue(
                code="MEAN_BELOW_MIN_TEMPERATURE",
                message=f"Mean temperature ({t_mean} C) is below minimum temperature ({t_min} C)",
                field_path="mean_temp",
            )
        )
    if t_max is not None and t_mean is not None and t_mean > t_max:
        issues.append(
            WeatherValidationIssue(
                code="MEAN_ABOVE_MAX_TEMPERATURE",
                message=f"Mean temperature ({t_mean} C) exceeds maximum temperature ({t_max} C)",
                field_path="mean_temp",
            )
        )

    return WeatherValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_forecast_observation(
    forecast: WeatherForecastObservation,
    *,
    horizon_tolerance_hours: Decimal = Decimal("1e-6"),
) -> WeatherValidationResult:
    """Validate temporal consistency of a :class:`WeatherForecastObservation` (horizon vs target - issued)."""
    if not isinstance(forecast, WeatherForecastObservation):
        raise TypeError("forecast must be a WeatherForecastObservation")
    issues: list[WeatherValidationIssue] = []

    expected_horizon = compute_forecast_horizon_hours(forecast.issued_at, forecast.target_time)
    if abs(forecast.horizon_hours - expected_horizon) > horizon_tolerance_hours:
        issues.append(
            WeatherValidationIssue(
                code="FORECAST_HORIZON_MISMATCH",
                message=(
                    f"Declared horizon_hours ({forecast.horizon_hours}) differs from "
                    f"target_time - issued_at ({expected_horizon})"
                ),
                field_path="horizon_hours",
            )
        )

    return WeatherValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
