"""Enumerations for weather observables, degree-day conventions, and forecasts (Section 24)."""

from __future__ import annotations

from enum import StrEnum

__all__ = (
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
)


class WeatherVariable(StrEnum):
    """Supported meteorological and derived weather observable variables (Section 24.1)."""

    TEMPERATURE = "temperature"
    MINIMUM_TEMPERATURE = "minimum_temperature"
    MAXIMUM_TEMPERATURE = "maximum_temperature"
    MEAN_TEMPERATURE = "mean_temperature"
    PRECIPITATION = "precipitation"
    RAINFALL = "rainfall"
    SNOWFALL = "snowfall"
    WIND_SPEED = "wind_speed"
    WIND_DIRECTION = "wind_direction"
    SOLAR_IRRADIANCE = "solar_irradiance"
    HUMIDITY = "humidity"
    ATMOSPHERIC_PRESSURE = "atmospheric_pressure"
    FROST = "frost"
    DROUGHT = "drought"
    SOIL_MOISTURE = "soil_moisture"
    HEATING_DEGREE_DAYS = "heating_degree_days"
    COOLING_DEGREE_DAYS = "cooling_degree_days"
    GROWING_DEGREE_DAYS = "growing_degree_days"
    CUMULATIVE_TEMPERATURE = "cumulative_temperature"
    WEATHER_INDEX = "weather_index"
    CUSTOM = "custom"


class TemperatureUnit(StrEnum):
    """Supported absolute temperature scales (distinguished from temperature differences during conversion)."""

    CELSIUS = "C"
    FAHRENHEIT = "F"
    KELVIN = "K"


class TemperatureMethodology(StrEnum):
    """Contractual methodology used to compute a daily reference temperature."""

    MIN_MAX_AVERAGE = "min_max_average"  # (T_min + T_max) / 2
    HOURLY_ARITHMETIC_MEAN = "hourly_arithmetic_mean"
    WEIGHTED_INTERVAL_MEAN = "weighted_interval_mean"
    EXACT_STATION_REPORTED = "exact_station_reported"
    CUSTOM = "custom"


class PrecipitationKind(StrEnum):
    """Classification of physical precipitation."""

    TOTAL = "total"
    RAINFALL = "rainfall"
    SNOWFALL = "snowfall"
    SLEET_OR_HAIL = "sleet_or_hail"
    LIQUID_EQUIVALENT = "liquid_equivalent"


class WindSpeedUnit(StrEnum):
    """Supported wind speed measurement units."""

    METRES_PER_SECOND = "m/s"
    KILOMETRES_PER_HOUR = "km/h"
    KNOTS = "kt"
    MILES_PER_HOUR = "mph"


class PressureUnit(StrEnum):
    """Supported atmospheric pressure measurement units."""

    HECTOPASCAL = "hPa"
    MILLIBAR = "mbar"
    PASCAL = "Pa"
    KILOPASCAL = "kPa"
    INCHES_MERCURY = "inHg"


class WeatherQualityFlag(StrEnum):
    """Meteorological data quality and verification flags."""

    VERIFIED = "verified"
    PRELIMINARY = "preliminary"
    SUSPECT = "suspect"
    ESTIMATED = "estimated"
    INTERPOLATED = "interpolated"
    SUBSTITUTED_STATION = "substituted_station"
    SENSOR_FAULT = "sensor_fault"
    MISSING = "missing"
    TRACE = "trace"
    OUT_OF_RANGE = "out_of_range"
    CORRECTED = "corrected"


class ForecastType(StrEnum):
    """Classification of externally supplied weather forecast records."""

    DETERMINISTIC = "deterministic"
    ENSEMBLE_MEMBER = "ensemble_member"
    ENSEMBLE_MEAN = "ensemble_mean"
    ENSEMBLE_MEDIAN = "ensemble_median"
    ENSEMBLE_QUANTILE = "ensemble_quantile"
    CLIMATOLOGY_NORMAL = "climatology_normal"
    SEASONAL_OUTLOOK = "seasonal_outlook"


class DroughtIndexKind(StrEnum):
    """Standard externally supplied drought index conventions."""

    SPI = "spi"  # Standardized Precipitation Index
    SPEI = "spei"  # Standardized Precipitation-Evapotranspiration Index
    PDSI = "pdsi"  # Palmer Drought Severity Index
    SOIL_WATER_DEFICIT = "soil_water_deficit"
    CUSTOM = "custom"


class SpatialAggregationMethod(StrEnum):
    """Weighting methodology for aggregating observations across multiple weather stations."""

    ARITHMETIC_MEAN = "arithmetic_mean"
    POPULATION_WEIGHTED = "population_weighted"
    CAPACITY_WEIGHTED = "capacity_weighted"
    DEMAND_WEIGHTED = "demand_weighted"
    ACREAGE_WEIGHTED = "acreage_weighted"
    INVERSE_DISTANCE_WEIGHTED = "inverse_distance_weighted"
    CUSTOM_WEIGHTED = "custom_weighted"


class StationSubstitutionReason(StrEnum):
    """Reason for substituting a backup weather station for a primary contractual station."""

    PRIMARY_MISSING = "primary_missing"
    PRIMARY_SENSOR_FAULT = "primary_sensor_fault"
    PRIMARY_DECOMMISSIONED = "primary_decommissioned"
    QUALITY_FLAG_REJECTED = "quality_flag_rejected"
    CONTRACTUAL_FALLBACK = "contractual_fallback"


class WeatherIndexKind(StrEnum):
    """Contractual weather index types for weather derivatives and energy contracts."""

    CUMULATIVE_HDD = "cumulative_hdd"
    CUMULATIVE_CDD = "cumulative_cdd"
    CUMULATIVE_GDD = "cumulative_gdd"
    CUMULATIVE_AVERAGE_TEMPERATURE = "cumulative_average_temperature"
    CUMULATIVE_PRECIPITATION = "cumulative_precipitation"
    CUMULATIVE_RAINFALL = "cumulative_rainfall"
    CUMULATIVE_SNOWFALL = "cumulative_snowfall"
    FROST_DAYS = "frost_days"
    AVERAGE_WIND_SPEED = "average_wind_speed"
    CUMULATIVE_SOLAR_IRRADIANCE = "cumulative_solar_irradiance"
    CUSTOM = "custom"
