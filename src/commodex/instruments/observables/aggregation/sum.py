"""Observable-aware additive summation aggregator (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from .base import build_aggregation_result, prepare_aggregation_inputs
from .types import (
    AggregationInput,
    AggregationMethodKind,
    AggregationResult,
    MissingObservationHandling,
)

__all__ = (
    "aggregate_sum",
)

_ZERO = Decimal("0")


def aggregate_sum(
    observations: Sequence[AggregationInput],
    *,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
    expected_count: int | None = None,
    methodology_reference: str = "observables.aggregation.sum",
) -> AggregationResult:
    """Sum additive observations (rejecting ``is_additive=False``) with full coverage and lineage."""
    prepared = prepare_aggregation_inputs(
        observations,
        as_of=as_of,
        missing_policy=missing_policy,
        target_unit=target_unit,
        allow_unit_conversion=allow_unit_conversion,
        expected_count=expected_count,
        require_additive=True,
    )
    total = sum(prepared.aligned_values, _ZERO)
    return build_aggregation_result(
        value=total,
        prepared=prepared,
        method=AggregationMethodKind.SUM,
        methodology_reference=methodology_reference,
        missing_policy=missing_policy,
    )
