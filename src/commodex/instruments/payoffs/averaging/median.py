"""Median averaging delegating directly to observables.aggregation.median (Section 9.3)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from ...observables.aggregation.median import MedianRule, aggregate_median
from ...observables.aggregation.types import AggregationInput, MissingObservationHandling
from ...observables.fixings.fixing_series import FixingSeries
from ..primitives.types import DimensionalValue
from .base import AverageEvaluationResult, AveragingMethod, coerce_aggregation_inputs

__all__ = (
    "MedianRule",
    "compute_median_average",
)


def compute_median_average(
    observations: FixingSeries | Sequence[AggregationInput | DimensionalValue | Decimal | int | str],
    *,
    median_rule: MedianRule = MedianRule.MIDPOINT,
    unit: str = "1",
    currency: str | None = None,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    expected_count: int | None = None,
) -> AverageEvaluationResult:
    """Compute contractual median assessment via ``observables.aggregation.aggregate_median``."""
    inputs = coerce_aggregation_inputs(observations, unit=unit, currency=currency)
    agg = aggregate_median(
        inputs,
        rule=median_rule,
        as_of=as_of,
        missing_policy=missing_policy,
        expected_count=expected_count,
    )
    exp_n = expected_count if expected_count is not None else len(inputs)
    is_complete = agg.coverage.included_count >= exp_n and exp_n > 0
    return AverageEvaluationResult(
        method=AveragingMethod.MEDIAN,
        is_complete=is_complete,
        value=agg.value if is_complete else None,
        unit=agg.unit,
        currency=agg.currency,
        observation_count=agg.coverage.included_count,
        expected_count=exp_n,
        realised_weight=Decimal(agg.coverage.included_count),
        outstanding_weight=Decimal(max(0, exp_n - agg.coverage.included_count)),
        total_weight=Decimal(exp_n),
        finality_statuses=(agg.status.value,),
        all_final=agg.is_final,
        aggregation_result=agg,
    )
