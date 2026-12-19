"""Spatial multi-station weather aggregation (population-, capacity-, or demand-weighted) (Section 24.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin
from .enums import SpatialAggregationMethod, WeatherVariable
from .temperature import convert_absolute_temperature
from .types import WeatherObservation, _positive_decimal

__all__ = (
    "StationWeight",
    "SpatialAggregationResult",
    "aggregate_stations",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")
_TEMP_VARS = frozenset(
    {
        WeatherVariable.TEMPERATURE,
        WeatherVariable.MINIMUM_TEMPERATURE,
        WeatherVariable.MAXIMUM_TEMPERATURE,
        WeatherVariable.MEAN_TEMPERATURE,
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class StationWeight:
    """Explicit positive station weight for spatial aggregation."""

    station_id: str
    weight: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "station_id", _text(self.station_id, "station_id"))
        object.__setattr__(self, "weight", _positive_decimal(self.weight, "weight"))


@dataclass(frozen=True, slots=True, kw_only=True)
class SpatialAggregationResult:
    """Result of spatially aggregating weather observations across multiple stations."""

    aggregated_observation: WeatherObservation
    method: SpatialAggregationMethod
    weights_used: tuple[StationWeight, ...]
    weight_sum: Decimal


def aggregate_stations(
    observations: Sequence[WeatherObservation],
    *,
    observation_id: str,
    region_reference: str,
    weights: Sequence[StationWeight] | None = None,
    method: SpatialAggregationMethod | str = SpatialAggregationMethod.ARITHMETIC_MEAN,
    normalise_weights: bool = True,
    target_unit: str | None = None,
    allow_forecasts: bool = False,
) -> SpatialAggregationResult:
    """Aggregate observations across weather stations using explicit weights, blocking unpermitted forecast mixing."""
    if not observations:
        raise ValueError("observations cannot be empty")
    if not allow_forecasts and any(o.is_forecast for o in observations):
        raise ValueError("Cannot mix forecast observations in spatial aggregation without allow_forecasts=True")

    agg_method = method if isinstance(method, SpatialAggregationMethod) else SpatialAggregationMethod(str(method))
    first = observations[0]
    var = first.variable
    unit = target_unit or first.unit

    for obs in observations[1:]:
        if obs.variable is not var:
            raise ValueError(f"Variable mismatch in spatial aggregation: {var.value!r} vs {obs.variable.value!r}")

    obs_by_station = {o.station_reference: o for o in observations}
    if len(obs_by_station) != len(observations):
        raise ValueError("Duplicate station_reference entries in spatial aggregation input")

    if weights is None:
        eq_w = _ONE / Decimal(len(observations))
        used_weights = tuple(StationWeight(station_id=o.station_reference, weight=eq_w) for o in observations)
    else:
        used_weights = tuple(weights)
        if not used_weights:
            raise ValueError("weights cannot be empty when explicitly supplied")
        for sw in used_weights:
            if sw.station_id not in obs_by_station:
                raise ValueError(f"Missing observation for weighted station {sw.station_id!r}")

    weight_sum = sum((sw.weight for sw in used_weights), _ZERO)
    if not normalise_weights and weight_sum != _ONE:
        raise ValueError(f"Station weights must sum to 1 when normalise_weights=False (got {weight_sum})")

    weighted_total = _ZERO
    for sw in used_weights:
        obs = obs_by_station[sw.station_id]
        if obs.unit == unit:
            val = obs.value
        elif var in _TEMP_VARS:
            val = convert_absolute_temperature(obs.value, obs.unit, unit)
        else:
            raise ValueError(f"Unit mismatch on station {sw.station_id!r}: {obs.unit!r} vs {unit!r}")
        weighted_total += val * sw.weight

    agg_val = weighted_total / weight_sum if normalise_weights else weighted_total
    agg_obs = WeatherObservation(
        observation_id=observation_id,
        station_reference=region_reference,
        variable=var,
        value=agg_val,
        unit=unit,
        observation_date=first.observation_date,
        observation_timestamp=first.observation_timestamp,
        is_forecast=any(o.is_forecast for o in observations),
        origin=ObservationOrigin.CALCULATED,
        metadata={
            "aggregation_method": agg_method.value,
            "station_count": len(used_weights),
        },
    )
    return SpatialAggregationResult(
        aggregated_observation=agg_obs,
        method=agg_method,
        weights_used=used_weights,
        weight_sum=weight_sum,
    )
