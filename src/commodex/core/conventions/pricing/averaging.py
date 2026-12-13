"""Period-averaging pricing conventions bridging pricing windows and settlement averaging."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from ..settlement.averaging import (
    AveragingConvention,
    AveragingMethod,
    AveragingObservation,
    AveragingResult,
    CustomAggregator,
    GeometricDomainPolicy,
    MedianRule,
    TrimRule,
    calculate_settlement_average,
)
from .pricing_windows import PricingWindowRule

__all__ = [
    "AveragingConvention",
    "AveragingMethod",
    "AveragingObservation",
    "AveragingResult",
    "CustomAggregator",
    "GeometricDomainPolicy",
    "MedianRule",
    "PricingAveragingRule",
    "TrimRule",
    "evaluate_average_price",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


@dataclass(frozen=True, slots=True)
class PricingAveragingRule:
    """Contractual rule for averaging benchmark observations over a pricing window."""

    benchmark_id: str
    averaging: AveragingConvention
    window_rule: PricingWindowRule | None = None
    min_observations: int = 1

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        if not isinstance(self.averaging, AveragingConvention):
            raise TypeError("averaging must be an AveragingConvention")
        if self.window_rule is not None and not isinstance(self.window_rule, PricingWindowRule):
            raise TypeError("window_rule must be a PricingWindowRule")
        if (
            isinstance(self.min_observations, bool)
            or not isinstance(self.min_observations, int)
            or self.min_observations < 1
        ):
            raise ValueError("min_observations must be an integer >= 1")


def evaluate_average_price(
    rule: PricingAveragingRule,
    observations: Iterable[AveragingObservation],
    *,
    custom_aggregator: CustomAggregator | None = None,
    parameters: Mapping[str, object] | None = None,
) -> AveragingResult:
    """Evaluate a period-averaged contractual price enforcing minimum observation counts."""
    if not isinstance(rule, PricingAveragingRule):
        raise TypeError("rule must be a PricingAveragingRule")
    result = calculate_settlement_average(
        rule.averaging,
        observations,
        custom_aggregator=custom_aggregator,
        parameters=parameters,
    )
    if result.observation_count < rule.min_observations:
        raise ValueError(
            f"Averaging resolved {result.observation_count} observations, fewer than "
            f"min_observations={rule.min_observations}"
        )
    return result
