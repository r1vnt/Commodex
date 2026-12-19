"""Cumulative Average Temperature (CAT) payoff via observables/weather (Section 24.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.weather.cumulative_temperature import compute_cumulative_average_temperature
from ...observables.weather.enums import TemperatureUnit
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
    "compute_cat_index",
    "CATPayoff",
)


def compute_cat_index(
    raw_payload: Any,
    *,
    target_unit: TemperatureUnit,
    resolution_config: WeatherObservationResolutionConfig = WeatherObservationResolutionConfig(),
) -> Decimal:
    """Resolve CAT index strictly via ``observables.weather.cumulative_temperature``."""
    scalar, temp_obs, _ = extract_index_or_observations(raw_payload)
    if scalar is not None:
        return scalar
    if temp_obs is None:
        raise TypeError("CATPayoff requires daily temperature WeatherObservations or a scalar/index CAT value")
    filtered = apply_station_rules(temp_obs, resolution_config)
    cat_obs = compute_cumulative_average_temperature(
        filtered,
        observation_id="cat:eval",
        target_unit=target_unit,
        allow_forecasts=resolution_config.allow_forecasts,
    )
    return cat_obs.value


@dataclass(frozen=True, kw_only=True)
class CATPayoff(BaseWeatherPayoff):
    """Contractually defined Cumulative Average Temperature (CAT) swap/call/put payoff."""

    observations_key: str
    target_unit: TemperatureUnit
    strike: Decimal
    structure: WeatherPayoffStructure = WeatherPayoffStructure.CALL

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "observations_key", _text(self.observations_key, "observations_key"))
        tu = self.target_unit if isinstance(self.target_unit, TemperatureUnit) else TemperatureUnit(str(self.target_unit))
        object.__setattr__(self, "target_unit", tu)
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

        cat_val = compute_cat_index(
            raw,
            target_unit=self.target_unit,
            resolution_config=self.resolution_config,
        )
        gross = evaluate_weather_structure(cat_val, self.strike, self.tick_size, self.structure)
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
            quantity=cat_val,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                "index_type=cat",
                f"cat_index={format(cat_val.normalize(), 'f')}",
                f"temperature_unit={self.target_unit.value}",
            ),
        )
