"""Weighted averaging ``A_w = sum(w_i * S_i) / sum(w_i)`` delegating to observables.aggregation (Section 9.2)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from ...observables.aggregation.types import AggregationInput, MissingObservationHandling
from ...observables.aggregation.weighted import aggregate_weighted_mean
from ...observables.fixings.fixing_series import FixingSeries
from ..primitives.types import DimensionalValue
from .base import AverageEvaluationResult, AveragingMethod, coerce_aggregation_inputs

__all__ = ("compute_weighted_average",)


def compute_weighted_average(
    observations: FixingSeries | Sequence[AggregationInput | DimensionalValue | Decimal | int | str],
    *,
    weights: Sequence[Decimal | int | str] | None = None,
    unit: str = "1",
    currency: str | None = None,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    expected_count: int | None = None,
    expected_weight: Decimal | None = None,
) -> AverageEvaluationResult:
    """Compute weighted average ``A_w = sum(w_i * S_i) / sum(w_i)`` via ``observables.aggregation``."""
    inputs = coerce_aggregation_inputs(observations, unit=unit, currency=currency, weights=weights)
    agg = aggregate_weighted_mean(
        inputs,
        as_of=as_of,
        missing_policy=missing_policy,
        expected_count=expected_count,
        expected_weight=expected_weight,
    )
    realised_w = agg.coverage.included_weight
    total_w = expected_weight if expected_weight is not None else realised_w
    exp_n = expected_count if expected_count is not None else len(inputs)
    is_complete = realised_w >= total_w and agg.coverage.included_count >= exp_n and total_w > Decimal("0")
    return AverageEvaluationResult(
        method=AveragingMethod.WEIGHTED,
        is_complete=is_complete,
        value=agg.value if is_complete else None,
        unit=agg.unit,
        currency=agg.currency,
        observation_count=agg.coverage.included_count,
        expected_count=exp_n,
        realised_weight=realised_w,
        outstanding_weight=max(Decimal("0"), total_w - realised_w),
        total_weight=total_w,
        finality_statuses=(agg.status.value,),
        all_final=agg.is_final,
        aggregation_result=agg,
    )
