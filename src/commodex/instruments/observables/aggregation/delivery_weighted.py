"""Observable-aware delivery-hour-weighted average wrapper around Core Conventions (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from ....core.conventions.settlement.averaging import (
    delivery_hour_weighted_mean as core_delivery_weighted_mean,
)
from .base import build_aggregation_result, prepare_aggregation_inputs
from .types import (
    AggregationInput,
    AggregationMethodKind,
    AggregationResult,
    MissingObservationHandling,
)

__all__ = (
    "aggregate_delivery_hour_weighted_mean",
)


def aggregate_delivery_hour_weighted_mean(
    observations: Sequence[AggregationInput],
    *,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
    expected_count: int | None = None,
    expected_weight: Decimal | int | str | None = None,
    methodology_reference: str = "core.conventions.settlement.averaging.delivery_hour_weighted_mean",
) -> AggregationResult:
    """Compute delivery-hour-weighted power average delegating exact math to Core Conventions."""
    prepared = prepare_aggregation_inputs(
        observations,
        weight_extractor=lambda o: o.delivery_hours,
        as_of=as_of,
        missing_policy=missing_policy,
        target_unit=target_unit,
        allow_unit_conversion=allow_unit_conversion,
        expected_count=expected_count,
        expected_weight=expected_weight,
    )
    val = core_delivery_weighted_mean(prepared.aligned_values, prepared.included_weights)
    return build_aggregation_result(
        value=val,
        prepared=prepared,
        method=AggregationMethodKind.DELIVERY_HOUR_WEIGHTED_MEAN,
        methodology_reference=methodology_reference,
        core_convention_used="delivery_hour_weighted_mean",
        missing_policy=missing_policy,
    )
