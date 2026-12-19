"""Accumulated snowfall weather payoff via observables/weather/snowfall (Section 24.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.weather.snowfall import accumulate_snowfall
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseWeatherPayoff,
    WeatherPayoffStructure,
    apply_station_rules,
    apply_weather_cap_floor,
    evaluate_weather_structure,
    extract_index_or_observations,
    resolve_weather_payload,
)

__all__ = ("SnowfallPayoff",)


@dataclass(frozen=True, kw_only=True)
class SnowfallPayoff(BaseWeatherPayoff):
    """Accumulated snowfall call/put/swap payoff using ``observables.weather.snowfall.accumulate_snowfall``."""

    observations_key: str
    strike: Decimal
    target_unit: str = "cm"
    structure: WeatherPayoffStructure = WeatherPayoffStructure.CALL

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "observations_key", _text(self.observations_key, "observations_key"))
        object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        object.__setattr__(self, "target_unit", _text(self.target_unit, "target_unit"))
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
                dependency_id=f"{self.payoff_id}:snowfall",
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

        scalar, obs_seq, _ = extract_index_or_observations(raw)
        if scalar is not None:
            total_snow = scalar
        elif obs_seq is not None:
            filtered = apply_station_rules(obs_seq, self.resolution_config)
            total_snow = accumulate_snowfall(
                filtered,
                target_unit=self.target_unit,
                allow_forecasts=self.resolution_config.allow_forecasts,
            )
        else:
            raise TypeError("SnowfallPayoff requires snowfall WeatherObservations or a scalar value")

        gross = evaluate_weather_structure(total_snow, self.strike, self.tick_size, self.structure)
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
            quantity=total_snow,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"accumulated_snowfall={format(total_snow.normalize(), 'f')}{self.target_unit}",
                f"structure={self.structure.value}",
            ),
        )
