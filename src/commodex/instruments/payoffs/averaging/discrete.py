"""Discrete averaging evaluation dispatching to all 10 averaging methodologies via observables/fixings (Section 9)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ...observables.aggregation.types import AggregationInput, MissingObservationHandling
from ...observables.fixings.fixing_series import FixingSeries
from ..primitives.types import DimensionalValue
from .arithmetic import compute_arithmetic_average
from .base import AverageEvaluationResult, AveragingMethod
from .delivery_weighted import compute_delivery_weighted_average
from .geometric import compute_geometric_average
from .harmonic import compute_harmonic_average
from .median import compute_median_average
from .partial_fixing import decompose_partial_average
from .quantity_weighted import compute_quantity_weighted_average
from .time_weighted import compute_time_weighted_average
from .trimmed import TrimmedRule, compute_trimmed_average
from .volume_weighted import compute_volume_weighted_average
from .weighted import compute_weighted_average

__all__ = (
    "DiscreteAveragingSpec",
    "evaluate_discrete_average",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DiscreteAveragingSpec:
    """Configuration for evaluating a discrete fixing-schedule average."""

    method: AveragingMethod = AveragingMethod.ARITHMETIC
    unit: str = "1"
    currency: str | None = None
    expected_count: int | None = None
    revision_policy: str = "latest_available"
    require_all_final: bool = False
    trim_rule: TrimmedRule | None = None


def evaluate_discrete_average(
    source: FixingSeries | Sequence[AggregationInput | DimensionalValue | Decimal | int | str],
    *,
    spec: DiscreteAveragingSpec | None = None,
    method: AveragingMethod | None = None,
    weights: Sequence[Decimal | int | str] | None = None,
    as_of: date | datetime | None = None,
) -> AverageEvaluationResult:
    """Evaluate a discrete averaging schedule respecting partial fixing completeness (Section 9.4)."""
    cfg = spec or DiscreteAveragingSpec()
    eff_method = method if method is not None else cfg.method

    # When given a FixingSeries, strictly honour Section 9.4 partial completeness!
    if isinstance(source, FixingSeries):
        decomp = decompose_partial_average(
            source,
            revision_policy=cfg.revision_policy,
            require_all_final=cfg.require_all_final,
        )
        if not decomp.is_complete:
            # NEVER mistake realised-only average for the final contractual average!
            return AverageEvaluationResult(
                method=eff_method,
                is_complete=False,
                value=None,
                unit=cfg.unit,
                currency=cfg.currency,
                observation_count=decomp.realised.accepted_count,
                expected_count=len(source.entries),
                realised_weight=decomp.realised_weight,
                outstanding_weight=decomp.outstanding_weight,
                total_weight=decomp.expected_aggregate_denominator,
                revision_policy=decomp.revision_policy,
                finality_statuses=tuple(f.status or f.classification for f in decomp.fixing_finality),
                all_final=decomp.all_final,
                unresolved_ids=decomp.outstanding_requirements,
            )

    if eff_method is AveragingMethod.ARITHMETIC:
        res = compute_arithmetic_average(
            source, unit=cfg.unit, currency=cfg.currency, as_of=as_of, expected_count=cfg.expected_count
        )
    elif eff_method is AveragingMethod.GEOMETRIC:
        res = compute_geometric_average(
            source, unit=cfg.unit, currency=cfg.currency, as_of=as_of, expected_count=cfg.expected_count
        )
    elif eff_method is AveragingMethod.WEIGHTED:
        res = compute_weighted_average(
            source, weights=weights, unit=cfg.unit, currency=cfg.currency, as_of=as_of, expected_count=cfg.expected_count
        )
    elif eff_method is AveragingMethod.VOLUME_WEIGHTED:
        res = compute_volume_weighted_average(source, as_of=as_of, expected_count=cfg.expected_count)  # type: ignore[arg-type]
    elif eff_method is AveragingMethod.QUANTITY_WEIGHTED:
        res = compute_quantity_weighted_average(source, as_of=as_of, expected_count=cfg.expected_count)  # type: ignore[arg-type]
    elif eff_method is AveragingMethod.TIME_WEIGHTED:
        res = compute_time_weighted_average(source, as_of=as_of, expected_count=cfg.expected_count)  # type: ignore[arg-type]
    elif eff_method is AveragingMethod.DELIVERY_WEIGHTED:
        res = compute_delivery_weighted_average(source, as_of=as_of, expected_count=cfg.expected_count)  # type: ignore[arg-type]
    elif eff_method is AveragingMethod.HARMONIC:
        res = compute_harmonic_average(
            source, weights=weights, unit=cfg.unit, currency=cfg.currency, as_of=as_of, expected_count=cfg.expected_count
        )
    elif eff_method is AveragingMethod.MEDIAN:
        res = compute_median_average(
            source, unit=cfg.unit, currency=cfg.currency, as_of=as_of, expected_count=cfg.expected_count
        )
    elif eff_method is AveragingMethod.TRIMMED:
        res = compute_trimmed_average(
            source, rule=cfg.trim_rule, unit=cfg.unit, currency=cfg.currency, as_of=as_of, expected_count=cfg.expected_count
        )
    else:
        raise ValueError(f"Unsupported averaging method {eff_method!r}")

    if isinstance(source, FixingSeries):
        return AverageEvaluationResult(
            method=res.method,
            is_complete=res.is_complete,
            value=res.value,
            unit=res.unit,
            currency=res.currency,
            observation_count=res.observation_count,
            expected_count=len(source.entries),
            realised_weight=source.total_weight,
            outstanding_weight=Decimal("0"),
            total_weight=source.total_weight,
            revision_policy=cfg.revision_policy,
            finality_statuses=res.finality_statuses,
            all_final=res.all_final,
            aggregation_result=res.aggregation_result,
        )
    return res
