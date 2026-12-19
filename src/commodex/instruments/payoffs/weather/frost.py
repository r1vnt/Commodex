"""Frost protection payoff counting frost occurrences via observables/weather/frost (Section 24.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.weather.enums import TemperatureUnit, WeatherVariable
from ...observables.weather.frost import count_frost_days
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

__all__ = ("FrostProtectionPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class FrostProtectionPayoff(BaseWeatherPayoff):
    """Frost protection payoff on frost-day counts (via ``count_frost_days``) or accumulated frost hours.

    Requires explicit contractual ``frost_threshold`` and ``threshold_unit`` (never hardcoded).
    """

    observations_key: str
    frost_threshold: Decimal
    threshold_unit: TemperatureUnit
    strike: Decimal  # Deductible frost-day count (or frost hours) K
    structure: WeatherPayoffStructure = WeatherPayoffStructure.CALL

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "observations_key", _text(self.observations_key, "observations_key"))
        object.__setattr__(self, "frost_threshold", _exact_decimal(self.frost_threshold, "frost_threshold"))
        tu = (
            self.threshold_unit
            if isinstance(self.threshold_unit, TemperatureUnit)
            else TemperatureUnit(str(self.threshold_unit))
        )
        object.__setattr__(self, "threshold_unit", tu)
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
                dependency_id=f"{self.payoff_id}:frost",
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
            frost_metric = scalar
        elif obs_seq is not None:
            filtered = apply_station_rules(obs_seq, self.resolution_config)
            if filtered and all(o.variable is WeatherVariable.FROST for o in filtered):
                frost_metric = sum((o.value for o in filtered), _ZERO)
            else:
                frost_metric = Decimal(
                    count_frost_days(
                        filtered,
                        frost_threshold=self.frost_threshold,
                        threshold_unit=self.threshold_unit,
                        allow_forecasts=self.resolution_config.allow_forecasts,
                    )
                )
        else:
            raise TypeError("FrostProtectionPayoff requires WeatherObservations or a scalar frost count")

        gross = evaluate_weather_structure(frost_metric, self.strike, self.tick_size, self.structure)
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
            quantity=frost_metric,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"frost_metric={format(frost_metric.normalize(), 'f')}",
                f"frost_threshold={format(self.frost_threshold.normalize(), 'f')}{self.threshold_unit.value}",
            ),
        )
