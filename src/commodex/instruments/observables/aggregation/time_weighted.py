"""Observable-aware time-weighted average (TWAP) wrapper around Core Conventions (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from ....core.conventions.settlement.averaging import time_weighted_mean as core_twap
from .base import build_aggregation_result, prepare_aggregation_inputs
from .types import (
    AggregationInput,
    AggregationMethodKind,
    AggregationResult,
    MissingObservationHandling,
)

__all__ = (
    "aggregate_time_weighted_mean",
)


def aggregate_time_weighted_mean(
    observations: Sequence[AggregationInput],
    *,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
    expected_count: int | None = None,
    expected_weight: Decimal | int | str | None = None,
    methodology_reference: str = "core.conventions.settlement.averaging.time_weighted_mean",
) -> AggregationResult:
    """Compute time-weighted average delegating exact math to Core Conventions."""
    prepared = prepare_aggregation_inputs(
        observations,
        weight_extractor=lambda o: o.duration_hours,
        as_of=as_of,
        missing_policy=missing_policy,
        target_unit=target_unit,
        allow_unit_conversion=allow_unit_conversion,
        expected_count=expected_count,
        expected_weight=expected_weight,
    )
    val = core_twap(prepared.aligned_values, prepared.included_weights)
    return build_aggregation_result(
        value=val,
        prepared=prepared,
        method=AggregationMethodKind.TIME_WEIGHTED_MEAN,
        methodology_reference=methodology_reference,
        core_convention_used="time_weighted_mean",
        missing_policy=missing_policy,
    )
