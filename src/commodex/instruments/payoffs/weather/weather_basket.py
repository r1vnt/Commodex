"""Multi-station weighted weather basket payoff via observables/weather/spatial_aggregation (Section 24.2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.weather.enums import SpatialAggregationMethod, TemperatureMethodology, TemperatureUnit
from ...observables.weather.spatial_aggregation import StationWeight, aggregate_stations
from ...observables.weather.types import WeatherObservation
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseWeatherPayoff,
    WeatherObservationResolutionConfig,
    WeatherPayoffStructure,
    apply_weather_cap_floor,
    evaluate_weather_structure,
    resolve_weather_payload,
)
from .cat import compute_cat_index
from .cdd import compute_cdd_index
from .growing_degree_days import compute_gdd_index
from .hdd import compute_hdd_index
from .temperature_swap import TemperatureIndexKind

__all__ = ("WeatherBasketPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class WeatherBasketPayoff(BaseWeatherPayoff):
    """Multi-station weather basket aggregating stations via ``observables.weather.aggregate_stations``.

    Supports two evaluation modes:
    - Single-snapshot / pre-indexed multi-station basket (``index_kind=None``): aggregates each
      station's observation directly via ``aggregate_stations``.
    - Multi-day temperature basket (``index_kind`` in ``{HDD, CDD, CAT, GDD}``): spatially aggregates
      each observation date across the weighted stations first, then computes the contractual degree-day
      or CAT index over the resulting regional series.
    """

    observations_key: str
    region_reference: str
    station_weights: tuple[StationWeight, ...]
    strike: Decimal
    structure: WeatherPayoffStructure = WeatherPayoffStructure.CALL
    aggregation_method: SpatialAggregationMethod = SpatialAggregationMethod.POPULATION_WEIGHTED
    normalise_weights: bool = True
    target_unit: str | None = None
    # Optional temperature-index calculation over spatially aggregated daily series
    index_kind: TemperatureIndexKind | None = None
    temperature_unit: TemperatureUnit | None = None
    base_temperature: Decimal | None = None
    methodology: TemperatureMethodology | None = None
    upper_cap_temperature: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "observations_key", _text(self.observations_key, "observations_key"))
        object.__setattr__(self, "region_reference", _text(self.region_reference, "region_reference"))
        sws = tuple(self.station_weights)
        if not sws:
            raise ValueError("WeatherBasketPayoff requires at least one StationWeight")
        for sw in sws:
            if not isinstance(sw, StationWeight):
                raise TypeError("station_weights must contain StationWeight instances")
        object.__setattr__(self, "station_weights", sws)
        object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        st = (
            self.structure
            if isinstance(self.structure, WeatherPayoffStructure)
            else WeatherPayoffStructure(str(self.structure))
        )
        object.__setattr__(self, "structure", st)
        am = (
            self.aggregation_method
            if isinstance(self.aggregation_method, SpatialAggregationMethod)
            else SpatialAggregationMethod(str(self.aggregation_method))
        )
        object.__setattr__(self, "aggregation_method", am)
        if self.target_unit is not None:
            object.__setattr__(self, "target_unit", _text(self.target_unit, "target_unit"))
        if self.index_kind is not None:
            ik = (
                self.index_kind
                if isinstance(self.index_kind, TemperatureIndexKind)
                else TemperatureIndexKind(str(self.index_kind))
            )
            object.__setattr__(self, "index_kind", ik)
            if self.temperature_unit is None:
                raise ValueError("WeatherBasketPayoff with index_kind requires temperature_unit")
            tu = (
                self.temperature_unit
                if isinstance(self.temperature_unit, TemperatureUnit)
                else TemperatureUnit(str(self.temperature_unit))
            )
            object.__setattr__(self, "temperature_unit", tu)
            if self.base_temperature is not None:
                object.__setattr__(self, "base_temperature", _exact_decimal(self.base_temperature, "base_temperature"))
            if self.methodology is not None:
                m = (
                    self.methodology
                    if isinstance(self.methodology, TemperatureMethodology)
                    else TemperatureMethodology(str(self.methodology))
                )
                object.__setattr__(self, "methodology", m)
            if self.upper_cap_temperature is not None:
                object.__setattr__(
                    self, "upper_cap_temperature", _exact_decimal(self.upper_cap_temperature, "upper_cap_temperature")
                )
            if ik in (TemperatureIndexKind.HDD, TemperatureIndexKind.CDD, TemperatureIndexKind.GDD):
                if self.base_temperature is None or self.methodology is None:
                    raise ValueError(
                        f"WeatherBasketPayoff with index_kind={ik.value!r} requires explicit base_temperature and methodology"
                    )

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.observations_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:station_basket",
                dependency_kind="weather_observable",
                target_reference=self.observations_key,
            ),
        )

    def _aggregate_basket_index(self, observations: Sequence[WeatherObservation]) -> Decimal:
        if not observations:
            raise ValueError("Multi-station basket observations cannot be empty")
        if self.index_kind is None:
            res = aggregate_stations(
                observations,
                observation_id=f"{self.payoff_id}:agg",
                region_reference=self.region_reference,
                weights=self.station_weights,
                method=self.aggregation_method,
                normalise_weights=self.normalise_weights,
                target_unit=self.target_unit,
                allow_forecasts=self.resolution_config.allow_forecasts,
            )
            return res.aggregated_observation.value

        # Group observations by observation_date and aggregate across stations each day
        by_date: dict[Any, list[WeatherObservation]] = {}
        for obs in observations:
            if obs.observation_date is None:
                raise ValueError("Multi-day temperature basket observations must specify observation_date")
            by_date.setdefault(obs.observation_date, []).append(obs)

        assert self.temperature_unit is not None
        regional_daily: list[WeatherObservation] = []
        for obs_date in sorted(by_date):
            res = aggregate_stations(
                by_date[obs_date],
                observation_id=f"{self.payoff_id}:agg:{obs_date.isoformat()}",
                region_reference=self.region_reference,
                weights=self.station_weights,
                method=self.aggregation_method,
                normalise_weights=self.normalise_weights,
                target_unit=self.temperature_unit.value,
                allow_forecasts=self.resolution_config.allow_forecasts,
            )
            regional_daily.append(res.aggregated_observation)

        regional_cfg = WeatherObservationResolutionConfig(
            allow_forecasts=self.resolution_config.allow_forecasts,
            require_settlement_grade=False,
        )
        if self.index_kind is TemperatureIndexKind.CAT:
            return compute_cat_index(regional_daily, target_unit=self.temperature_unit, resolution_config=regional_cfg)
        assert self.base_temperature is not None and self.methodology is not None
        if self.index_kind is TemperatureIndexKind.HDD:
            return compute_hdd_index(
                regional_daily,
                base_temperature=self.base_temperature,
                base_unit=self.temperature_unit,
                methodology=self.methodology,
                resolution_config=regional_cfg,
            )
        if self.index_kind is TemperatureIndexKind.CDD:
            return compute_cdd_index(
                regional_daily,
                base_temperature=self.base_temperature,
                base_unit=self.temperature_unit,
                methodology=self.methodology,
                resolution_config=regional_cfg,
            )
        return compute_gdd_index(
            regional_daily,
            base_temperature=self.base_temperature,
            base_unit=self.temperature_unit,
            methodology=self.methodology,
            upper_cap_temperature=self.upper_cap_temperature,
            resolution_config=regional_cfg,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        raw, ok = resolve_weather_payload(context, self.observations_key)
        if not ok or raw is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.observations_key,),
            )

        if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
            raise TypeError("WeatherBasketPayoff requires a sequence of WeatherObservation across weighted stations")
        basket_index = self._aggregate_basket_index(raw)
        gross = evaluate_weather_structure(basket_index, self.strike, self.tick_size, self.structure)
        bounded = apply_weather_cap_floor(gross, cap_amount=self.cap_amount, floor_amount=self.floor_amount)
        signed = apply_rounding(
            bounded * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=basket_index,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"region_reference={self.region_reference}",
                f"station_count={len(self.station_weights)}",
                f"basket_index={format(basket_index.normalize(), 'f')}",
            ),
        )
