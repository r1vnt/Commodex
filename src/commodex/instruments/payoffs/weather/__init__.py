"""Weather payoffs — HDD, CDD, CAT, GDD, rainfall, snowfall, wind, solar, frost, drought, baskets, caps/floors (Section 24)."""

from .base import (
    BaseWeatherPayoff,
    WeatherObservationResolutionConfig,
    WeatherPayoffStructure,
    apply_station_rules,
    apply_weather_cap_floor,
    evaluate_weather_structure,
    resolve_weather_payload,
)
from .caps import WeatherCappedPayoff, WeatherCapSpec, apply_weather_cap
from .cat import CATPayoff, compute_cat_index
from .cdd import CDDPayoff, compute_cdd_index
from .drought import DroughtProtectionPayoff
from .floors import WeatherFlooredPayoff, WeatherFloorSpec, apply_weather_floor
from .frost import FrostProtectionPayoff
from .growing_degree_days import GDDPayoff, compute_gdd_index
from .hdd import HDDPayoff, compute_hdd_index
from .production_shortfall import WeatherProductionShortfallPayoff
from .rainfall import RainfallPayoff
from .snowfall import SnowfallPayoff
from .solar import SolarAggregationMode, SolarProtectionPayoff
from .temperature_option import TemperatureOptionPayoff
from .temperature_swap import TemperatureIndexKind, TemperatureSwapPayoff
from .validation import (
    WeatherPayoffValidationIssue,
    WeatherPayoffValidationReport,
    validate_weather_payoff,
)
from .weather_basket import WeatherBasketPayoff
from .weather_digital import WeatherDigitalPayoff, WeatherTriggerDirection
from .wind import WindAggregationMode, WindProtectionPayoff

__all__ = (
    "WeatherPayoffStructure",
    "WeatherObservationResolutionConfig",
    "resolve_weather_payload",
    "apply_station_rules",
    "evaluate_weather_structure",
    "apply_weather_cap_floor",
    "BaseWeatherPayoff",
    "compute_hdd_index",
    "HDDPayoff",
    "compute_cdd_index",
    "CDDPayoff",
    "compute_cat_index",
    "CATPayoff",
    "compute_gdd_index",
    "GDDPayoff",
    "RainfallPayoff",
    "SnowfallPayoff",
    "WindAggregationMode",
    "WindProtectionPayoff",
    "SolarAggregationMode",
    "SolarProtectionPayoff",
    "FrostProtectionPayoff",
    "DroughtProtectionPayoff",
    "TemperatureIndexKind",
    "TemperatureSwapPayoff",
    "TemperatureOptionPayoff",
    "WeatherTriggerDirection",
    "WeatherDigitalPayoff",
    "WeatherBasketPayoff",
    "WeatherProductionShortfallPayoff",
    "WeatherCapSpec",
    "apply_weather_cap",
    "WeatherCappedPayoff",
    "WeatherFloorSpec",
    "apply_weather_floor",
    "WeatherFlooredPayoff",
    "WeatherPayoffValidationIssue",
    "WeatherPayoffValidationReport",
    "validate_weather_payoff",
)
