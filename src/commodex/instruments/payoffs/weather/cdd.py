"""Cooling Degree Days (CDD) payoff ``CDD = sum_t max(T_t - T_base, 0)`` via observables/weather (Section 24.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.weather.cooling_degree_days import compute_cumulative_cdd, compute_daily_cdd
from ...observables.weather.enums import TemperatureMethodology, TemperatureUnit
from ...observables.weather.types import DegreeDayObservation
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseWeatherPayoff,
    WeatherObservationResolutionConfig,
    WeatherPayoffStructure,
    apply_station_rules,
    apply_weather_cap_floor,
    evaluate_weather_structure,
    extract_index_or_observations,
    resolve_weather_payload,
)

__all__ = (
    "compute_cdd_index",
    "CDDPayoff",
)


def compute_cdd_index(
    raw_payload: Any,
    *,
    base_temperature: Decimal,
    base_unit: TemperatureUnit,
    methodology: TemperatureMethodology,
    resolution_config: WeatherObservationResolutionConfig = WeatherObservationResolutionConfig(),
) -> Decimal:
    """Resolve cumulative CDD strictly via ``observables.weather.cooling_degree_days`` with no hardcoded defaults."""
    scalar, temp_obs, dd_obs = extract_index_or_observations(raw_payload)
    if scalar is not None:
        return scalar
    if dd_obs is not None:
        return compute_cumulative_cdd(
            dd_obs,
            target_unit=base_unit,
            allow_forecasts=resolution_config.allow_forecasts,
        )
    assert temp_obs is not None
    filtered = apply_station_rules(temp_obs, resolution_config)
    daily_cdds: list[DegreeDayObservation] = [
        compute_daily_cdd(
            obs,
            observation_id=f"{obs.observation_id}:cdd",
            base_temperature=base_temperature,
            base_unit=base_unit,
            methodology=methodology,
            allow_forecasts=resolution_config.allow_forecasts,
        )
        for obs in filtered
    ]
    return compute_cumulative_cdd(
        daily_cdds,
        target_unit=base_unit,
        allow_forecasts=resolution_config.allow_forecasts,
    )


@dataclass(frozen=True, kw_only=True)
class CDDPayoff(BaseWeatherPayoff):
    """Cooling Degree Days payoff: CDD call ``M * max(CDD - K, 0)``, put, or swap."""

    observations_key: str
    base_temperature: Decimal
    base_unit: TemperatureUnit
    methodology: TemperatureMethodology
    strike: Decimal
    structure: WeatherPayoffStructure = WeatherPayoffStructure.CALL

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "observations_key", _text(self.observations_key, "observations_key"))
        object.__setattr__(self, "base_temperature", _exact_decimal(self.base_temperature, "base_temperature"))
        bu = self.base_unit if isinstance(self.base_unit, TemperatureUnit) else TemperatureUnit(str(self.base_unit))
        object.__setattr__(self, "base_unit", bu)
        meth = (
            self.methodology
            if isinstance(self.methodology, TemperatureMethodology)
            else TemperatureMethodology(str(self.methodology))
        )
        object.__setattr__(self, "methodology", meth)
        object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        st = (
            self.structure
            if isinstance(self.structure, WeatherPayoffStructure)
            else WeatherPayoffStructure(str(self.structure))
        )
        object.__setattr__(self, "structure", st)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.observations_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:weather_obs",
                dependency_kind="weather_observable",
                target_reference=self.observations_key,
            ),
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

        cdd_val = compute_cdd_index(
            raw,
            base_temperature=self.base_temperature,
            base_unit=self.base_unit,
            methodology=self.methodology,
            resolution_config=self.resolution_config,
        )
        gross = evaluate_weather_structure(cdd_val, self.strike, self.tick_size, self.structure)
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
            quantity=cdd_val,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                "index_type=cdd",
                f"cdd_index={format(cdd_val.normalize(), 'f')}",
                f"base_temperature={format(self.base_temperature.normalize(), 'f')}{self.base_unit.value}",
                f"methodology={self.methodology.value}",
                f"structure={self.structure.value}",
            ),
        )
