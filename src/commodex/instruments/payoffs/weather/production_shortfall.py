"""Weather-linked production shortfall payoff (single- or dual-trigger weather + volume hedge) (Section 24.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseWeatherPayoff,
    apply_station_rules,
    apply_weather_cap_floor,
    extract_index_or_observations,
    resolve_weather_payload,
)
from .weather_digital import WeatherTriggerDirection

__all__ = ("WeatherProductionShortfallPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class WeatherProductionShortfallPayoff(BaseWeatherPayoff):
    """Weather-linked generation / agricultural production shortfall hedge.

    Computes ``payout_per_unit * max(Q_target - Q_actual, 0)``, optionally gated by a
    dual-trigger weather threshold (e.g. payout only activates when wind speed, solar
    irradiance, or rainfall also breaches ``weather_threshold``).
    """

    actual_production_key: str
    target_production: Decimal | None = None
    target_production_key: str | None = None
    payout_per_unit: Decimal | None = None  # Monetary compensation per unit of production shortfall (or price key)
    payout_per_unit_key: str | None = None
    # Optional dual-trigger weather condition
    weather_observations_key: str | None = None
    weather_threshold: Decimal | None = None
    weather_trigger_direction: WeatherTriggerDirection = WeatherTriggerDirection.BELOW

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "actual_production_key", _text(self.actual_production_key, "actual_production_key"))
        if self.target_production is not None:
            tp = _exact_decimal(self.target_production, "target_production")
            if tp < _ZERO:
                raise ValueError("target_production must be >= 0")
            object.__setattr__(self, "target_production", tp)
        if self.target_production_key is not None:
            object.__setattr__(self, "target_production_key", _text(self.target_production_key, "target_production_key"))
        if self.target_production is None and self.target_production_key is None:
            raise ValueError("WeatherProductionShortfallPayoff requires target_production or target_production_key")
        if self.payout_per_unit is not None:
            ppu = _exact_decimal(self.payout_per_unit, "payout_per_unit")
            if ppu < _ZERO:
                raise ValueError("payout_per_unit must be >= 0")
            object.__setattr__(self, "payout_per_unit", ppu)
        if self.payout_per_unit_key is not None:
            object.__setattr__(self, "payout_per_unit_key", _text(self.payout_per_unit_key, "payout_per_unit_key"))
        if self.payout_per_unit is None and self.payout_per_unit_key is None:
            object.__setattr__(self, "payout_per_unit", self.tick_size)
        if self.weather_observations_key is not None:
            object.__setattr__(
                self, "weather_observations_key", _text(self.weather_observations_key, "weather_observations_key")
            )
            if self.weather_threshold is None:
                raise ValueError("Dual-trigger weather_observations_key requires weather_threshold")
            object.__setattr__(self, "weather_threshold", _exact_decimal(self.weather_threshold, "weather_threshold"))
            td = (
                self.weather_trigger_direction
                if isinstance(self.weather_trigger_direction, WeatherTriggerDirection)
                else WeatherTriggerDirection(str(self.weather_trigger_direction))
            )
            if td is WeatherTriggerDirection.IN_RANGE:
                raise ValueError("Use ABOVE, AT_OR_ABOVE, BELOW, or AT_OR_BELOW for weather_trigger_direction")
            object.__setattr__(self, "weather_trigger_direction", td)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:actual_production",
                dependency_kind="production_observable",
                target_reference=self.actual_production_key,
            )
        ]
        if self.weather_observations_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:weather_trigger",
                    dependency_kind="weather_observable",
                    target_reference=self.weather_observations_key,
                )
            )
        if self.payout_per_unit_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:payout_rate",
                    dependency_kind="observable",
                    target_reference=self.payout_per_unit_key,
                )
            )
        return tuple(deps)

    def _weather_triggered(self, raw: Any) -> tuple[bool, Decimal]:
        scalar, obs_seq, dd_seq = extract_index_or_observations(raw)
        if scalar is not None:
            val = scalar
        elif dd_seq is not None:
            val = sum((d.degree_days for d in dd_seq), _ZERO)
        else:
            assert obs_seq is not None
            filtered = apply_station_rules(obs_seq, self.resolution_config)
            val = sum((o.value for o in filtered), _ZERO)
        assert self.weather_threshold is not None
        td = self.weather_trigger_direction
        if td is WeatherTriggerDirection.BELOW:
            return val < self.weather_threshold, val
        if td is WeatherTriggerDirection.AT_OR_BELOW:
            return val <= self.weather_threshold, val
        if td is WeatherTriggerDirection.ABOVE:
            return val > self.weather_threshold, val
        return val >= self.weather_threshold, val

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q_act, ok_a = resolve_linear_input(context, self.actual_production_key)
        q_tgt, ok_t = resolve_linear_input(
            context,
            self.target_production_key,
            static_value=None if self.target_production_key is not None else self.target_production,
            is_parameter=True,
        )
        rate, ok_r = resolve_linear_input(
            context,
            self.payout_per_unit_key,
            static_value=None if self.payout_per_unit_key is not None else self.payout_per_unit,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_a and q_act is not None) else [self.actual_production_key]),
            *([] if (ok_t and q_tgt is not None) else [self.target_production_key or "target_production"]),
            *([] if (ok_r and rate is not None) else [self.payout_per_unit_key or "payout_per_unit"]),
        ]

        weather_ok = True
        weather_diag = "dual_trigger=False"
        if self.weather_observations_key is not None:
            w_raw, ok_w = resolve_weather_payload(context, self.weather_observations_key)
            if not ok_w or w_raw is None:
                missing.append(self.weather_observations_key)
            else:
                weather_ok, w_val = self._weather_triggered(w_raw)
                weather_diag = f"dual_trigger={weather_ok}(weather={format(w_val.normalize(), 'f')})"

        if missing or q_act is None or q_tgt is None or rate is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        shortfall = max(q_tgt - q_act, _ZERO)
        gross = shortfall * rate if weather_ok else _ZERO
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
            quantity=shortfall * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"production_shortfall={format(shortfall.normalize(), 'f')}",
                weather_diag,
            ),
        )
