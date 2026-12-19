"""Observable-aware general weighted average wrapper ``A = sum(w_i * x_i) / sum(w_i)`` (Section 31.1)."""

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
    "aggregate_weighted_mean",
)

_ZERO = Decimal("0")


def aggregate_weighted_mean(
    observations: Sequence[AggregationInput],
    *,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
    expected_count: int | None = None,
    expected_weight: Decimal | int | str | None = None,
    methodology_reference: str = "observables.aggregation.weighted_mean",
) -> AggregationResult:
    """Compute exact weighted average ``sum(w_i * x_i) / sum(w_i)`` enforcing non-zero denominator."""
    prepared = prepare_aggregation_inputs(
        observations,
        weight_extractor=lambda o: o.weight,
        as_of=as_of,
        missing_policy=missing_policy,
        target_unit=target_unit,
        allow_unit_conversion=allow_unit_conversion,
        expected_count=expected_count,
        expected_weight=expected_weight,
    )
    if prepared.included_weight <= _ZERO:
        raise ValueError("Total included weight must be strictly positive (non-zero denominator required)")
    num = sum(
        (v * w for v, w in zip(prepared.aligned_values, prepared.included_weights)),
        _ZERO,
    )
    val = num / prepared.included_weight
    return build_aggregation_result(
        value=val,
        prepared=prepared,
        method=AggregationMethodKind.WEIGHTED_MEAN,
        methodology_reference=methodology_reference,
        core_convention_used="general_weighted_ratio",
        missing_policy=missing_policy,
    )
