"""Observable-aware arithmetic mean wrapper around Core Conventions averaging (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from ....core.conventions.settlement.averaging import arithmetic_mean as core_arithmetic_mean
from .base import build_aggregation_result, prepare_aggregation_inputs
from .types import (
    AggregationInput,
    AggregationMethodKind,
    AggregationResult,
    MissingObservationHandling,
)

__all__ = (
    "aggregate_arithmetic_mean",
)


def aggregate_arithmetic_mean(
    observations: Sequence[AggregationInput],
    *,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
    expected_count: int | None = None,
    expected_weight: Decimal | int | str | None = None,
    methodology_reference: str = "core.conventions.settlement.averaging.arithmetic_mean",
) -> AggregationResult:
    """Compute observable-aware arithmetic mean delegating exact math to Core Conventions."""
    prepared = prepare_aggregation_inputs(
        observations,
        as_of=as_of,
        missing_policy=missing_policy,
        target_unit=target_unit,
        allow_unit_conversion=allow_unit_conversion,
        expected_count=expected_count,
        expected_weight=expected_weight,
    )
    val = core_arithmetic_mean(prepared.aligned_values)
    return build_aggregation_result(
        value=val,
        prepared=prepared,
        method=AggregationMethodKind.ARITHMETIC_MEAN,
        methodology_reference=methodology_reference,
        core_convention_used="arithmetic_mean",
        missing_policy=missing_policy,
    )
