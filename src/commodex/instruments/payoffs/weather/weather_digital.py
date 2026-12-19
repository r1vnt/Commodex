"""Weather digital / parametric threshold-triggered payment payoff (Section 24.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...observables.weather.types import WeatherObservation
from ...observables.weather.weather_indices import WeatherIndexObservation
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseWeatherPayoff,
    apply_station_rules,
    extract_index_or_observations,
    resolve_weather_payload,
)

__all__ = (
    "WeatherTriggerDirection",
    "WeatherDigitalPayoff",
)

_ZERO = Decimal("0")


class WeatherTriggerDirection(StrEnum):
    """Explicit threshold comparison rule for parametric weather digitals."""

    ABOVE = "above"  # I > threshold
    AT_OR_ABOVE = "at_or_above"  # I >= threshold
    BELOW = "below"  # I < threshold
    AT_OR_BELOW = "at_or_below"  # I <= threshold
    IN_RANGE = "in_range"  # lower <= I <= upper


@dataclass(frozen=True, kw_only=True)
class WeatherDigitalPayoff(BaseWeatherPayoff):
    """Parametric weather digital paying ``payout_amount`` when a weather index breaches threshold(s)."""

    observations_key: str
    payout_amount: Decimal
    trigger_direction: WeatherTriggerDirection = WeatherTriggerDirection.ABOVE
    threshold: Decimal | None = None
    lower_threshold: Decimal | None = None
    upper_threshold: Decimal | None = None
    include_lower: bool = True
    include_upper: bool = True
    index_extractor_mode: str = "sum"  # "sum", "mean", "min", "max" when given WeatherObservation sequence

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "observations_key", _text(self.observations_key, "observations_key"))
        pa = _exact_decimal(self.payout_amount, "payout_amount")
        if pa < _ZERO:
            raise ValueError("payout_amount must be >= 0")
        object.__setattr__(self, "payout_amount", pa)
        td = (
            self.trigger_direction
            if isinstance(self.trigger_direction, WeatherTriggerDirection)
            else WeatherTriggerDirection(str(self.trigger_direction))
        )
        object.__setattr__(self, "trigger_direction", td)
        if td is WeatherTriggerDirection.IN_RANGE:
            if self.lower_threshold is None or self.upper_threshold is None:
                raise ValueError("IN_RANGE WeatherDigitalPayoff requires lower_threshold and upper_threshold")
            lo = _exact_decimal(self.lower_threshold, "lower_threshold")
            hi = _exact_decimal(self.upper_threshold, "upper_threshold")
            if lo > hi:
                raise ValueError(f"lower_threshold ({lo}) cannot exceed upper_threshold ({hi})")
            object.__setattr__(self, "lower_threshold", lo)
            object.__setattr__(self, "upper_threshold", hi)
        else:
            if self.threshold is None:
                raise ValueError(f"{td.value!r} WeatherDigitalPayoff requires threshold")
            object.__setattr__(self, "threshold", _exact_decimal(self.threshold, "threshold"))
        if self.index_extractor_mode not in ("sum", "mean", "min", "max"):
            raise ValueError("index_extractor_mode must be 'sum', 'mean', 'min', or 'max'")

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.observations_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:weather_trigger",
                dependency_kind="weather_observable",
                target_reference=self.observations_key,
            ),
        )

    def _extract_value(self, raw: Any) -> Decimal:
        if isinstance(raw, WeatherIndexObservation):
            return raw.value
        scalar, obs_seq, dd_seq = extract_index_or_observations(raw)
        if scalar is not None:
            return scalar
        if dd_seq is not None:
            vals = [d.degree_days for d in dd_seq]
        else:
            assert obs_seq is not None
            filtered = apply_station_rules(obs_seq, self.resolution_config)
            vals = [o.value for o in filtered]
        if not vals:
            raise ValueError("Weather observation sequence cannot be empty")
        if self.index_extractor_mode == "sum":
            return sum(vals, _ZERO)
        if self.index_extractor_mode == "mean":
            return sum(vals, _ZERO) / Decimal(len(vals))
        if self.index_extractor_mode == "min":
            return min(vals)
        return max(vals)

    def _is_triggered(self, val: Decimal) -> bool:
        td = self.trigger_direction
        if td is WeatherTriggerDirection.ABOVE:
            assert self.threshold is not None
            return val > self.threshold
        if td is WeatherTriggerDirection.AT_OR_ABOVE:
            assert self.threshold is not None
            return val >= self.threshold
        if td is WeatherTriggerDirection.BELOW:
            assert self.threshold is not None
            return val < self.threshold
        if td is WeatherTriggerDirection.AT_OR_BELOW:
            assert self.threshold is not None
            return val <= self.threshold
        assert self.lower_threshold is not None and self.upper_threshold is not None
        lo_ok = val >= self.lower_threshold if self.include_lower else val > self.lower_threshold
        hi_ok = val <= self.upper_threshold if self.include_upper else val < self.upper_threshold
        return lo_ok and hi_ok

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

        idx_val = self._extract_value(raw)
        triggered = self._is_triggered(idx_val)
        gross = self.payout_amount if triggered else _ZERO
        signed = apply_rounding(
            gross * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=idx_val,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"triggered={triggered}",
                f"observed_index={format(idx_val.normalize(), 'f')}",
                f"trigger_direction={self.trigger_direction.value}",
            ),
        )
