"""Continuous-time averaging approximation ``(1/T) * integral S(t) dt`` via time-weighted rules (Section 9.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from ...observables.aggregation.types import AggregationInput
from ..primitives.types import PrimitiveDomainError, _exact_decimal
from .base import AverageEvaluationResult, AveragingMethod
from .time_weighted import compute_time_weighted_average

__all__ = (
    "ContinuousIntegrationRule",
    "ContinuousSamplePoint",
    "evaluate_continuous_average",
)


class ContinuousIntegrationRule(StrEnum):
    """Numerical quadrature rule for continuous-time average approximation over timestamped samples."""

    TRAPEZOIDAL = "trapezoidal"
    LEFT_STEP = "left_step"
    RIGHT_STEP = "right_step"


@dataclass(frozen=True, slots=True)
class ContinuousSamplePoint:
    """Timestamped observation point for continuous-time averaging."""

    timestamp: datetime
    value: Decimal

    def __post_init__(self) -> None:
        if not isinstance(self.timestamp, datetime) or self.timestamp.tzinfo is None:
            raise ValueError("ContinuousSamplePoint.timestamp must be a timezone-aware datetime")
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))


def evaluate_continuous_average(
    points: Sequence[ContinuousSamplePoint],
    *,
    rule: ContinuousIntegrationRule = ContinuousIntegrationRule.TRAPEZOIDAL,
    unit: str = "1",
    currency: str | None = None,
) -> AverageEvaluationResult:
    """Approximate continuous average ``(1/T) * int S(t) dt`` via ``observables.aggregation.time_weighted``."""
    if len(points) < 2:
        raise PrimitiveDomainError("Continuous averaging requires at least 2 timestamped sample points")
    ordered = sorted(points, key=lambda p: p.timestamp)

    inputs: list[AggregationInput] = []
    for idx in range(len(ordered) - 1):
        p0, p1 = ordered[idx], ordered[idx + 1]
        dt_seconds = Decimal(str((p1.timestamp - p0.timestamp).total_seconds()))
        if dt_seconds <= Decimal("0"):
            raise PrimitiveDomainError("Continuous averaging requires strictly increasing timestamps")
        dt_hours = dt_seconds / Decimal("3600")
        if rule is ContinuousIntegrationRule.TRAPEZOIDAL:
            seg_val = (p0.value + p1.value) / Decimal("2")
        elif rule is ContinuousIntegrationRule.LEFT_STEP:
            seg_val = p0.value
        else:
            seg_val = p1.value
        inputs.append(
            AggregationInput(
                observation_id=f"seg-{idx + 1}",
                value=seg_val,
                unit=unit,
                currency=currency,
                duration_hours=dt_hours,
                timestamp=p1.timestamp,
            )
        )

    res = compute_time_weighted_average(inputs)
    return AverageEvaluationResult(
        method=AveragingMethod.TIME_WEIGHTED,
        is_complete=res.is_complete,
        value=res.value,
        unit=res.unit,
        currency=res.currency,
        observation_count=len(ordered),
        expected_count=len(ordered),
        realised_weight=res.realised_weight,
        outstanding_weight=Decimal("0"),
        total_weight=res.total_weight,
        finality_statuses=res.finality_statuses,
        all_final=res.all_final,
        aggregation_result=res.aggregation_result,
    )
