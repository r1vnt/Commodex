"""Partial-period aggregation over currently available observations (Section 31.2)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from .arithmetic import aggregate_arithmetic_mean
from .types import (
    AggregationInput,
    AggregationMethodKind,
    AggregationResult,
    MissingObservationHandling,
)
from .weighted import aggregate_weighted_mean

__all__ = (
    "aggregate_partial_period",
)


def aggregate_partial_period(
    observations: Sequence[AggregationInput],
    *,
    expected_count: int,
    expected_weight: Decimal | int | str | None = None,
    method: AggregationMethodKind | str = AggregationMethodKind.ARITHMETIC_MEAN,
    as_of: date | datetime | None = None,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
) -> AggregationResult:
    """Compute a partial-period preliminary aggregate over currently realised observations with explicit coverage."""
    meth = method if isinstance(method, AggregationMethodKind) else AggregationMethodKind(str(method))
    if meth is AggregationMethodKind.ARITHMETIC_MEAN:
        return aggregate_arithmetic_mean(
            observations,
            as_of=as_of,
            missing_policy=MissingObservationHandling.EXCLUDE,
            target_unit=target_unit,
            allow_unit_conversion=allow_unit_conversion,
            expected_count=expected_count,
            expected_weight=expected_weight,
            methodology_reference="observables.aggregation.partial.arithmetic_mean",
        )
    if meth is AggregationMethodKind.WEIGHTED_MEAN:
        return aggregate_weighted_mean(
            observations,
            as_of=as_of,
            missing_policy=MissingObservationHandling.EXCLUDE,
            target_unit=target_unit,
            allow_unit_conversion=allow_unit_conversion,
            expected_count=expected_count,
            expected_weight=expected_weight,
            methodology_reference="observables.aggregation.partial.weighted_mean",
        )
    raise ValueError(f"Unsupported partial-period method: {meth.value!r}")
