"""Observable-aware minimum and maximum extrema aggregators (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

from .base import build_aggregation_result, prepare_aggregation_inputs
from .types import (
    AggregationInput,
    AggregationMethodKind,
    AggregationResult,
    MissingObservationHandling,
)

__all__ = (
    "aggregate_minimum",
    "aggregate_maximum",
)


def aggregate_minimum(
    observations: Sequence[AggregationInput],
    *,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
    expected_count: int | None = None,
    methodology_reference: str = "observables.aggregation.minimum",
) -> AggregationResult:
    """Compute observable-aware minimum across eligible observations (lookback/quality)."""
    prepared = prepare_aggregation_inputs(
        observations,
        as_of=as_of,
        missing_policy=missing_policy,
        target_unit=target_unit,
        allow_unit_conversion=allow_unit_conversion,
        expected_count=expected_count,
    )
    min_idx = min(range(len(prepared.aligned_values)), key=lambda i: prepared.aligned_values[i])
    return build_aggregation_result(
        value=prepared.aligned_values[min_idx],
        prepared=prepared,
        method=AggregationMethodKind.MINIMUM,
        methodology_reference=methodology_reference,
        missing_policy=missing_policy,
        notes={"extremum_observation_id": prepared.included[min_idx].observation_id},
    )


def aggregate_maximum(
    observations: Sequence[AggregationInput],
    *,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
    expected_count: int | None = None,
    methodology_reference: str = "observables.aggregation.maximum",
) -> AggregationResult:
    """Compute observable-aware maximum across eligible observations (lookback/capacity)."""
    prepared = prepare_aggregation_inputs(
        observations,
        as_of=as_of,
        missing_policy=missing_policy,
        target_unit=target_unit,
        allow_unit_conversion=allow_unit_conversion,
        expected_count=expected_count,
    )
    max_idx = max(range(len(prepared.aligned_values)), key=lambda i: prepared.aligned_values[i])
    return build_aggregation_result(
        value=prepared.aligned_values[max_idx],
        prepared=prepared,
        method=AggregationMethodKind.MAXIMUM,
        methodology_reference=methodology_reference,
        missing_policy=missing_policy,
        notes={"extremum_observation_id": prepared.included[max_idx].observation_id},
    )
