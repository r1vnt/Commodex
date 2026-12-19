"""Arithmetic averaging ``A = (1/n) * sum(S_i)`` delegating directly to observables.aggregation (Section 9.2)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from ...observables.aggregation.arithmetic import aggregate_arithmetic_mean
from ...observables.aggregation.types import AggregationInput, MissingObservationHandling
from ...observables.fixings.fixing_series import FixingSeries
from ..primitives.types import DimensionalValue
from .base import AverageEvaluationResult, AveragingMethod, coerce_aggregation_inputs

__all__ = ("compute_arithmetic_average",)


def compute_arithmetic_average(
    observations: FixingSeries | Sequence[AggregationInput | DimensionalValue | Decimal | int | str],
    *,
    unit: str = "1",
    currency: str | None = None,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    expected_count: int | None = None,
) -> AverageEvaluationResult:
    """Compute arithmetic average ``A = (1/n) * sum(S_i)`` via ``observables.aggregation.aggregate_arithmetic_mean``."""
    inputs = coerce_aggregation_inputs(observations, unit=unit, currency=currency)
    agg = aggregate_arithmetic_mean(
        inputs,
        as_of=as_of,
        missing_policy=missing_policy,
        expected_count=expected_count,
    )
    exp_n = expected_count if expected_count is not None else len(inputs)
    is_complete = agg.coverage.included_count >= exp_n and exp_n > 0
    return AverageEvaluationResult(
        method=AveragingMethod.ARITHMETIC,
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
