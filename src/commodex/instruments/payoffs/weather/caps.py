"""Weather payout caps — limiting maximum contractual weather settlement exposure (Section 24)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseWeatherPayoff, apply_weather_cap_floor

__all__ = (
    "WeatherCapSpec",
    "apply_weather_cap",
    "WeatherCappedPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class WeatherCapSpec:
    """Explicit contractual weather payout cap specification."""

    cap_amount: Decimal
    cap_index_level: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "cap_amount", _exact_decimal(self.cap_amount, "cap_amount"))
        if self.cap_index_level is not None:
            object.__setattr__(self, "cap_index_level", _exact_decimal(self.cap_index_level, "cap_index_level"))


def apply_weather_cap(amount: Decimal, cap_amount: Decimal) -> Decimal:
    """Apply an upper payout limit ``min(amount, cap_amount)``."""
    return apply_weather_cap_floor(amount, cap_amount=cap_amount)


@dataclass(frozen=True, kw_only=True)
class WeatherCappedPayoff(BaseWeatherPayoff):
    """Wraps an underlying weather payoff with an explicit contractual monetary payout cap."""

    underlying_payoff: BaseWeatherPayoff
    cap_spec: WeatherCapSpec

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.underlying_payoff, BaseWeatherPayoff):
            raise TypeError("underlying_payoff must be a BaseWeatherPayoff")
        if not isinstance(self.cap_spec, WeatherCapSpec):
            raise TypeError("cap_spec must be a WeatherCapSpec")
        if self.underlying_payoff.currency != self.currency:
            raise ValueError("WeatherCappedPayoff currency must match underlying_payoff currency")

    def get_underlying_references(self) -> tuple[str, ...]:
        return self.underlying_payoff.get_underlying_references()

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return self.underlying_payoff.get_dependencies()

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        inner = self.underlying_payoff.evaluate(context)
        if inner.status is not EvaluationStatus.COMPLETE or inner.value is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=inner.status,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=inner.unresolved_requirements,
                component_results=(inner,),
            )
        capped = apply_weather_cap_floor(
            inner.value,
            cap_amount=self.cap_spec.cap_amount,
            floor_amount=self.floor_amount,
        )
        signed = apply_rounding(
            capped * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=inner.quantity,
            currency=self.currency,
            unit=self.currency,
            component_results=(inner,),
            diagnostics=(
                f"uncapped_value={format(inner.value.normalize(), 'f')}",
                f"cap_amount={format(self.cap_spec.cap_amount.normalize(), 'f')}",
            ),
        )
