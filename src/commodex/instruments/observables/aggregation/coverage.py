"""Coverage calculations for observable aggregations (Section 31.2 & 31.3)."""

from __future__ import annotations

from decimal import Decimal

from .types import AggregationCoverage, _non_negative_decimal

__all__ = (
    "compute_aggregation_coverage",
)

_ZERO = Decimal("0")


def compute_aggregation_coverage(
    *,
    expected_count: int,
    included_count: int,
    excluded_count: int,
    expected_weight: Decimal,
    included_weight: Decimal,
) -> AggregationCoverage:
    """Compute exact count and weight coverage ratios for an aggregation."""
    exp_w = _non_negative_decimal(expected_weight, "expected_weight")
    inc_w = _non_negative_decimal(included_weight, "included_weight")
    count_ratio = Decimal(included_count) / Decimal(expected_count) if expected_count > 0 else _ZERO
    weight_ratio = inc_w / exp_w if exp_w > _ZERO else _ZERO
    is_complete = expected_count > 0 and included_count == expected_count and inc_w == exp_w
    return AggregationCoverage(
        expected_count=expected_count,
        included_count=included_count,
        excluded_count=excluded_count,
        expected_weight=exp_w,
        included_weight=inc_w,
        count_coverage_ratio=count_ratio,
        weight_coverage_ratio=weight_ratio,
        is_complete=is_complete,
    )
