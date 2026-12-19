"""Delivery-hour-weighted averaging delegating to observables.aggregation.delivery_weighted (Section 9.3)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from ...observables.aggregation.delivery_weighted import aggregate_delivery_hour_weighted_mean
from ...observables.aggregation.types import AggregationInput, MissingObservationHandling
from .base import AverageEvaluationResult, AveragingMethod

__all__ = ("compute_delivery_weighted_average",)


def compute_delivery_weighted_average(
    observations: Sequence[AggregationInput],
    *,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    expected_count: int | None = None,
) -> AverageEvaluationResult:
    """Compute delivery-hour-weighted average for power & gas via ``observables.aggregation``."""
    agg = aggregate_delivery_hour_weighted_mean(
        observations,
        as_of=as_of,
        missing_policy=missing_policy,
        expected_count=expected_count,
    )
    exp_n = expected_count if expected_count is not None else len(observations)
    is_complete = agg.coverage.included_count >= exp_n and exp_n > 0
    return AverageEvaluationResult(
        method=AveragingMethod.DELIVERY_WEIGHTED,
        is_complete=is_complete,
        value=agg.value if is_complete else None,
        unit=agg.unit,
        currency=agg.currency,
        observation_count=agg.coverage.included_count,
        expected_count=exp_n,
        realised_weight=agg.coverage.included_weight,
        outstanding_weight=Decimal("0") if is_complete else max(Decimal("0"), agg.coverage.expected_weight - agg.coverage.included_weight),
        total_weight=agg.coverage.expected_weight,
        finality_statuses=(agg.status.value,),
        all_final=agg.is_final,
        aggregation_result=agg,
    )
