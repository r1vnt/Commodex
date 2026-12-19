"""Composite multi-stage aggregation combining child AggregationResults (Section 31)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from ..enums import ObservationStatus
from .coverage import compute_aggregation_coverage
from .types import (
    AggregationMethodKind,
    AggregationProvenance,
    AggregationResult,
    _non_negative_decimal,
)

__all__ = (
    "compose_aggregation_results",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


def compose_aggregation_results(
    results: Sequence[AggregationResult],
    *,
    weights: Sequence[Decimal | int | str] | None = None,
    methodology_reference: str = "observables.aggregation.composite",
) -> AggregationResult:
    """Combine multiple compatible :class:`AggregationResult` objects via weighted average preserving full lineage."""
    seq = tuple(results)
    if not seq:
        raise ValueError("results cannot be empty")
    for r in seq:
        if not isinstance(r, AggregationResult):
            raise TypeError("All elements must be AggregationResult instances")

    unit = seq[0].unit
    currency = seq[0].currency
    for r in seq[1:]:
        if r.unit != unit:
            raise ValueError(f"Unit mismatch in composite aggregation: {unit!r} vs {r.unit!r}")
        if r.currency != currency:
            raise ValueError(f"Currency mismatch in composite aggregation: {currency!r} vs {r.currency!r}")

    if weights is None:
        eff_weights = tuple(r.included_weight if r.included_weight > _ZERO else _ONE for r in seq)
    else:
        if len(weights) != len(seq):
            raise ValueError("weights length must match results length")
        eff_weights = tuple(_non_negative_decimal(w, "weight") for w in weights)

    w_total = sum(eff_weights, _ZERO)
    if w_total <= _ZERO:
        raise ValueError("Total composite weight must be strictly positive")

    val = sum((r.value * w for r, w in zip(seq, eff_weights)), _ZERO) / w_total
    inc_obs = tuple(obs_id for r in seq for obs_id in r.included_observations)
    exc_obs = tuple(e for r in seq for e in r.excluded_observations)
    exp_cnt = sum(r.coverage.expected_count for r in seq)
    inc_cnt = sum(r.coverage.included_count for r in seq)
    exp_w = sum((r.expected_weight for r in seq), _ZERO)
    inc_w = sum((r.included_weight for r in seq), _ZERO)

    merged_versions: dict[str, int] = {}
    for r in seq:
        merged_versions.update(r.provenance.observation_versions)

    if any(r.status in (ObservationStatus.PRELIMINARY, ObservationStatus.PROVISIONAL) for r in seq) or not all(
        r.coverage.is_complete for r in seq
    ):
        status = ObservationStatus.PRELIMINARY
    elif any(r.status is ObservationStatus.CORRECTED for r in seq):
        status = ObservationStatus.CORRECTED
    else:
        status = ObservationStatus.FINAL

    cov = compute_aggregation_coverage(
        expected_count=exp_cnt,
        included_count=inc_cnt,
        excluded_count=len(exc_obs),
        expected_weight=exp_w,
        included_weight=inc_w,
    )
    prov = AggregationProvenance(
        method=AggregationMethodKind.COMPOSITE,
        observation_versions=merged_versions,
        notes={"component_count": len(seq)},
    )
    return AggregationResult(
        value=val,
        unit=unit,
        currency=currency,
        included_observations=inc_obs,
        excluded_observations=exc_obs,
        expected_weight=exp_w,
        included_weight=inc_w,
        coverage=cov,
        methodology_reference=methodology_reference,
        status=status,
        provenance=prov,
    )
