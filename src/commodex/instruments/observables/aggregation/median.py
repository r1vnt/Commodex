"""Observable-aware median wrapper around Core Conventions median_price (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

from ....core.conventions.settlement.averaging import (
    MedianRule,
    median_price as core_median_price,
)
from .base import build_aggregation_result, prepare_aggregation_inputs
from .types import (
    AggregationInput,
    AggregationMethodKind,
    AggregationResult,
    MissingObservationHandling,
)

__all__ = (
    "MedianRule",
    "aggregate_median",
)


def aggregate_median(
    observations: Sequence[AggregationInput],
    *,
    rule: MedianRule | str = MedianRule.MIDPOINT,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
    expected_count: int | None = None,
    methodology_reference: str = "core.conventions.settlement.averaging.median_price",
) -> AggregationResult:
    """Compute contractually defined median delegating exact math to Core Conventions."""
    prepared = prepare_aggregation_inputs(
        observations,
        as_of=as_of,
        missing_policy=missing_policy,
        target_unit=target_unit,
        allow_unit_conversion=allow_unit_conversion,
        expected_count=expected_count,
    )
    med_rule = rule if isinstance(rule, MedianRule) else MedianRule(str(rule))
    val = core_median_price(prepared.aligned_values, rule=med_rule)
    return build_aggregation_result(
        value=val,
        prepared=prepared,
        method=AggregationMethodKind.MEDIAN,
        methodology_reference=methodology_reference,
        core_convention_used="median_price",
        missing_policy=missing_policy,
        notes={"median_rule": med_rule.value},
    )
