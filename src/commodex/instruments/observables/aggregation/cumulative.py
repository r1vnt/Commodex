"""Observable-aware cumulative sum series aggregator (weather indices, production) (Section 31.1)."""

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
    "aggregate_cumulative_sum",
)

_ZERO = Decimal("0")


def aggregate_cumulative_sum(
    observations: Sequence[AggregationInput],
    *,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
    methodology_reference: str = "observables.aggregation.cumulative_sum",
) -> tuple[AggregationResult, ...]:
    """Compute progressive cumulative-sum :class:`AggregationResult` trajectory across additive observations."""
    seq = tuple(observations)
    if not seq:
        raise ValueError("observations cannot be empty")
    results: list[AggregationResult] = []
    for idx in range(1, len(seq) + 1):
        prefix = seq[:idx]
        prepared = prepare_aggregation_inputs(
            prefix,
            as_of=as_of,
            missing_policy=missing_policy,
            target_unit=target_unit,
            allow_unit_conversion=allow_unit_conversion,
            expected_count=idx,
            require_additive=True,
        )
        total = sum(prepared.aligned_values, _ZERO)
        results.append(
            build_aggregation_result(
                value=total,
                prepared=prepared,
                method=AggregationMethodKind.CUMULATIVE_SUM,
                methodology_reference=methodology_reference,
                missing_policy=missing_policy,
                notes={"step_index": idx},
            )
        )
    return tuple(results)
