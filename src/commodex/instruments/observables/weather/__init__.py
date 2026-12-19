"""Weather observables package (Section 24).

First-class weather observable family supporting reusable station metadata,
strict affine vs difference temperature conversions (Celsius/Fahrenheit/Kelvin),
contractual degree-day calculations (HDD/CDD/GDD/CAT), multi-dimensional external
forecasts, station substitution, spatial aggregation, and settlement guards.
"""

from __future__ import annotations

from .atmospheric_pressure import (
    convert_atmospheric_pressure,
    create_atmospheric_pressure_observation,
)
from .base import (
    BaseWeatherObservable,
    WeatherObservationRegistry,
    WeatherProviderProtocol,
)
from .cooling_degree_days import (
    compute_cumulative_cdd,
    compute_daily_cdd,
    convert_cdd_unit,
)
from .cumulative_temperature import compute_cumulative_average_temperature
from .drought import create_drought_observation
from .enums import (
    DroughtIndexKind,
    ForecastType,
    PrecipitationKind,
    PressureUnit,
    SpatialAggregationMethod,
    StationSubstitutionReason,
    TemperatureMethodology,
    TemperatureUnit,
    WeatherIndexKind,
    WeatherQualityFlag,
    WeatherVariable,
    WindSpeedUnit,
)
from .forecasts import (
    WeatherForecastObservation,
    compute_ensemble_mean,
    compute_forecast_horizon_hours,
    create_weather_forecast,
)
from .frost import count_frost_days, create_frost_observation, is_frost_day
from .growing_degree_days import (
    compute_cumulative_gdd,
    compute_daily_gdd,
    convert_gdd_unit,
)
from .heating_degree_days import (
    compute_cumulative_hdd,
    compute_daily_hdd,
    convert_hdd_unit,
)
from .humidity import create_humidity_observation
from .maximum_temperature import (
    compute_daily_maximum_temperature,
    create_maximum_temperature,
)
from .mean_temperature import (
    compute_hourly_mean_temperature,
    compute_min_max_mean_temperature,
    create_mean_temperature,
)
from .minimum_temperature import (
    compute_daily_minimum_temperature,
    create_minimum_temperature,
)
from .precipitation import accumulate_precipitation, create_precipitation_observation
from .quality_flags import (
    BLOCKING_QUALITY_FLAGS,
    WARNING_QUALITY_FLAGS,
    QualityFlagAssessment,
    assess_weather_quality_flags,
    is_settlement_grade,
)
from .rainfall import accumulate_rainfall, create_rainfall_observation
from .snowfall import accumulate_snowfall, create_snowfall_observation
from .soil_moisture import create_soil_moisture_observation
from .solar_irradiance import IrradianceComponent, create_solar_irradiance_observation
from .spatial_aggregation import (
    SpatialAggregationResult,
    StationWeight,
    aggregate_stations,
)
from .station_substitution import (
    StationSubstitutionRecord,
    StationSubstitutionRule,
    apply_station_substitution,
)
from .stations import WeatherStationDefinition, WeatherStationRegistry
from .temperature import (
    convert_absolute_temperature,
    convert_temperature_difference,
    create_temperature_observation,
)
from .types import DegreeDayObservation, WeatherObservation
from .validation import (
    WeatherValidationIssue,
    WeatherValidationResult,
    ensure_no_unpermitted_forecast_mixing,
    validate_forecast_observation,
    validate_temperature_bounds,
    validate_weather_observation,
)
from .weather_indices import (
    WeatherIndexObservation,
    compute_degree_day_index,
    compute_weather_index,
    create_weather_index_observation,
)
from .wind_direction import compass_sector, create_wind_direction_observation
from .wind_speed import convert_wind_speed, create_wind_speed_observation

__all__ = (
    # enums
    "WeatherVariable",
    "TemperatureUnit",
    "TemperatureMethodology",
    "PrecipitationKind",
    "WindSpeedUnit",
    "PressureUnit",
    "WeatherQualityFlag",
    "ForecastType",
    "DroughtIndexKind",
    "SpatialAggregationMethod",
    "StationSubstitutionReason",
    "WeatherIndexKind",
    # core types, base, stations, quality
    "WeatherObservation",
    "DegreeDayObservation",
    "BaseWeatherObservable",
    "WeatherProviderProtocol",
    "WeatherObservationRegistry",
    "WeatherStationDefinition",
    "WeatherStationRegistry",
    "BLOCKING_QUALITY_FLAGS",
    "WARNING_QUALITY_FLAGS",
    "QualityFlagAssessment",
    "assess_weather_quality_flags",
    "is_settlement_grade",
    # temperature & meteorological variables
    "convert_absolute_temperature",
    "convert_temperature_difference",
    "create_temperature_observation",
    "create_minimum_temperature",
    "compute_daily_minimum_temperature",
    "create_maximum_temperature",
    "compute_daily_maximum_temperature",
    "create_mean_temperature",
    "compute_min_max_mean_temperature",
    "compute_hourly_mean_temperature",
    "create_precipitation_observation",
    "accumulate_precipitation",
    "create_rainfall_observation",
    "accumulate_rainfall",
    "create_snowfall_observation",
    "accumulate_snowfall",
    "create_wind_speed_observation",
    "convert_wind_speed",
    "create_wind_direction_observation",
    "compass_sector",
    "IrradianceComponent",
    "create_solar_irradiance_observation",
    "create_humidity_observation",
    "create_atmospheric_pressure_observation",
    "convert_atmospheric_pressure",
    "create_frost_observation",
    "is_frost_day",
    "count_frost_days",
    "create_drought_observation",
    "create_soil_moisture_observation",
    # degree days, CAT, weather indices
    "compute_daily_hdd",
    "compute_cumulative_hdd",
    "convert_hdd_unit",
    "compute_daily_cdd",
    "compute_cumulative_cdd",
    "convert_cdd_unit",
    "compute_daily_gdd",
    "compute_cumulative_gdd",
    "convert_gdd_unit",
    "compute_cumulative_average_temperature",
    "WeatherIndexObservation",
    "create_weather_index_observation",
    "compute_degree_day_index",
    "compute_weather_index",
    # forecasts, substitution, spatial aggregation
    "WeatherForecastObservation",
    "create_weather_forecast",
    "compute_forecast_horizon_hours",
    "compute_ensemble_mean",
    "StationSubstitutionRule",
    "StationSubstitutionRecord",
    "apply_station_substitution",
    "StationWeight",
    "SpatialAggregationResult",
    "aggregate_stations",
    # validation
    "WeatherValidationIssue",
    "WeatherValidationResult",
    "ensure_no_unpermitted_forecast_mixing",
    "validate_weather_observation",
    "validate_temperature_bounds",
    "validate_forecast_observation",
)
