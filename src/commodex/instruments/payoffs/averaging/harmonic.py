"""Harmonic averaging for specialist contracts that expressly specify it (Section 9.3).

Requires strictly positive observation values; rejects zero or negative inputs.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from ...observables.aggregation.base import prepare_aggregation_inputs
from ...observables.aggregation.types import AggregationInput, MissingObservationHandling
from ...observables.fixings.fixing_series import FixingSeries
from ..primitives.types import DimensionalValue, PrimitiveDomainError
from .base import AverageEvaluationResult, AveragingMethod, coerce_aggregation_inputs

__all__ = ("compute_harmonic_average",)


def compute_harmonic_average(
    observations: FixingSeries | Sequence[AggregationInput | DimensionalValue | Decimal | int | str],
    *,
    weights: Sequence[Decimal | int | str] | None = None,
    unit: str = "1",
    currency: str | None = None,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    expected_count: int | None = None,
) -> AverageEvaluationResult:
    """Compute (optionally weighted) harmonic mean ``sum(w_i) / sum(w_i / S_i)`` over strictly positive values."""
    inputs = coerce_aggregation_inputs(observations, unit=unit, currency=currency, weights=weights)
    prepared = prepare_aggregation_inputs(
        inputs,
        as_of=as_of,
        missing_policy=missing_policy,
        expected_count=expected_count,
    )
    vals = prepared.aligned_values
    if not vals:
        raise PrimitiveDomainError("Harmonic average requires at least one eligible observation")
    wts = [inp.weight if inp.weight is not None else Decimal("1") for inp in prepared.included]
    for v in vals:
        if v <= Decimal("0"):
            raise PrimitiveDomainError(f"Harmonic average requires strictly positive values (got {v})")
    total_w = sum(wts, Decimal("0"))
    if total_w <= Decimal("0"):
        raise PrimitiveDomainError("Harmonic average total weight must be strictly positive")
    denom = sum((w / v for w, v in zip(wts, vals)), Decimal("0"))
    result_val = total_w / denom

    exp_n = expected_count if expected_count is not None else len(inputs)
    is_complete = len(vals) >= exp_n and exp_n > 0
    return AverageEvaluationResult(
        method=AveragingMethod.HARMONIC,
        is_complete=is_complete,
        value=result_val if is_complete else None,
        unit=prepared.unit,
        currency=prepared.currency,
        observation_count=len(vals),
        expected_count=exp_n,
        realised_weight=total_w,
        outstanding_weight=Decimal("0") if is_complete else Decimal(max(0, exp_n - len(vals))),
        total_weight=total_w,
        finality_statuses=tuple(inp.status.value for inp in prepared.included),
        all_final=all(inp.status.value == "final" for inp in prepared.included),
    )
