"""Weather payout floors — establishing minimum contractual weather settlement outcomes (Section 24)."""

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
    "WeatherFloorSpec",
    "apply_weather_floor",
    "WeatherFlooredPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class WeatherFloorSpec:
    """Explicit contractual weather payout floor specification."""

    floor_amount: Decimal
    floor_index_level: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "floor_amount", _exact_decimal(self.floor_amount, "floor_amount"))
        if self.floor_index_level is not None:
            object.__setattr__(self, "floor_index_level", _exact_decimal(self.floor_index_level, "floor_index_level"))


def apply_weather_floor(amount: Decimal, floor_amount: Decimal) -> Decimal:
    """Apply a lower payout limit ``max(amount, floor_amount)``."""
    return apply_weather_cap_floor(amount, floor_amount=floor_amount)


@dataclass(frozen=True, kw_only=True)
class WeatherFlooredPayoff(BaseWeatherPayoff):
    """Wraps an underlying weather payoff with an explicit contractual monetary payout floor."""

    underlying_payoff: BaseWeatherPayoff
    floor_spec: WeatherFloorSpec

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.underlying_payoff, BaseWeatherPayoff):
            raise TypeError("underlying_payoff must be a BaseWeatherPayoff")
        if not isinstance(self.floor_spec, WeatherFloorSpec):
            raise TypeError("floor_spec must be a WeatherFloorSpec")
        if self.underlying_payoff.currency != self.currency:
            raise ValueError("WeatherFlooredPayoff currency must match underlying_payoff currency")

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
        floored = apply_weather_cap_floor(
            inner.value,
            cap_amount=self.cap_amount,
            floor_amount=self.floor_spec.floor_amount,
        )
        signed = apply_rounding(
            floored * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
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
                f"unfloored_value={format(inner.value.normalize(), 'f')}",
                f"floor_amount={format(self.floor_spec.floor_amount.normalize(), 'f')}",
            ),
        )
