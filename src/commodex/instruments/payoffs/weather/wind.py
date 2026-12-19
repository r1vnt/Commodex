"""Wind protection payoff (wind speed or wind production reference) via observables/weather (Section 24.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...observables.weather.enums import WindSpeedUnit
from ...observables.weather.wind_speed import convert_wind_speed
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

__all__ = (
    "WindAggregationMode",
    "WindProtectionPayoff",
)

_ZERO = Decimal("0")


class WindAggregationMode(StrEnum):
    """Contractual aggregation over wind-speed or wind-production observations."""

    MEAN = "mean"  # Average wind speed (e.g. m/s) or average capacity factor
    SUM = "sum"  # Cumulative wind generation (MWh) or wind index points


@dataclass(frozen=True, kw_only=True)
class WindProtectionPayoff(BaseWeatherPayoff):
    """Wind protection swap/call/put referencing wind speed (converted via observables/weather) or production."""

    observations_key: str
    strike: Decimal
    structure: WeatherPayoffStructure = WeatherPayoffStructure.PUT  # Typical low-wind resource protection
    aggregation_mode: WindAggregationMode = WindAggregationMode.MEAN
    target_wind_unit: WindSpeedUnit | None = None  # When set, converts WeatherObservations via convert_wind_speed

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "observations_key", _text(self.observations_key, "observations_key"))
        object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        st = (
            self.structure
            if isinstance(self.structure, WeatherPayoffStructure)
            else WeatherPayoffStructure(str(self.structure))
        )
        object.__setattr__(self, "structure", st)
        am = (
            self.aggregation_mode
            if isinstance(self.aggregation_mode, WindAggregationMode)
            else WindAggregationMode(str(self.aggregation_mode))
        )
        object.__setattr__(self, "aggregation_mode", am)
        if self.target_wind_unit is not None:
            wu = (
                self.target_wind_unit
                if isinstance(self.target_wind_unit, WindSpeedUnit)
                else WindSpeedUnit(str(self.target_wind_unit))
            )
            object.__setattr__(self, "target_wind_unit", wu)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.observations_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:wind",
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
            wind_index = scalar
        elif obs_seq is not None:
            filtered = apply_station_rules(obs_seq, self.resolution_config)
            if not filtered:
                raise ValueError("Wind observations sequence cannot be empty")
            vals: list[Decimal] = []
            for o in filtered:
                if self.target_wind_unit is not None:
                    vals.append(convert_wind_speed(o.value, o.unit, self.target_wind_unit))
                else:
                    vals.append(o.value)
            total = sum(vals, _ZERO)
            wind_index = total / Decimal(len(vals)) if self.aggregation_mode is WindAggregationMode.MEAN else total
        else:
            raise TypeError("WindProtectionPayoff requires WeatherObservations or a scalar wind/production reference")

        gross = evaluate_weather_structure(wind_index, self.strike, self.tick_size, self.structure)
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
            quantity=wind_index,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"wind_index={format(wind_index.normalize(), 'f')}",
                f"aggregation_mode={self.aggregation_mode.value}",
            ),
        )
