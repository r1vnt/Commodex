"""Solar irradiance / solar generation protection payoff via observables/weather (Section 24.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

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
    "SolarAggregationMode",
    "SolarProtectionPayoff",
)

_ZERO = Decimal("0")


class SolarAggregationMode(StrEnum):
    """Aggregation mode over solar irradiance or solar generation observations."""

    SUM = "sum"  # Cumulative insolation (kWh/m2) or solar generation (MWh)
    MEAN = "mean"  # Mean irradiance (W/m2)


@dataclass(frozen=True, kw_only=True)
class SolarProtectionPayoff(BaseWeatherPayoff):
    """Solar irradiance or generation protection swap/call/put payoff."""

    observations_key: str
    strike: Decimal
    structure: WeatherPayoffStructure = WeatherPayoffStructure.PUT  # Low-irradiance / cloud-cover protection
    aggregation_mode: SolarAggregationMode = SolarAggregationMode.SUM
    expected_unit: str | None = None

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
            if isinstance(self.aggregation_mode, SolarAggregationMode)
            else SolarAggregationMode(str(self.aggregation_mode))
        )
        object.__setattr__(self, "aggregation_mode", am)
        if self.expected_unit is not None:
            object.__setattr__(self, "expected_unit", _text(self.expected_unit, "expected_unit"))

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.observations_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:solar",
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
            solar_index = scalar
        elif obs_seq is not None:
            filtered = apply_station_rules(obs_seq, self.resolution_config)
            if not filtered:
                raise ValueError("Solar observations sequence cannot be empty")
            if self.expected_unit is not None:
                for o in filtered:
                    if o.unit != self.expected_unit:
                        raise ValueError(
                            f"Solar observation unit mismatch on {o.observation_id!r}: {o.unit!r} != {self.expected_unit!r}"
                        )
            total = sum((o.value for o in filtered), _ZERO)
            solar_index = total / Decimal(len(filtered)) if self.aggregation_mode is SolarAggregationMode.MEAN else total
        else:
            raise TypeError("SolarProtectionPayoff requires WeatherObservations or a scalar irradiance/generation reference")

        gross = evaluate_weather_structure(solar_index, self.strike, self.tick_size, self.structure)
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
            quantity=solar_index,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"solar_index={format(solar_index.normalize(), 'f')}",
                f"aggregation_mode={self.aggregation_mode.value}",
            ),
        )
