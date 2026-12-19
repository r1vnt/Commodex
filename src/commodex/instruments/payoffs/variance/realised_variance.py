"""Realised variance calculation engine using Observables returns and annualisation (Section 17.2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from ...observables.returns import PricePoint
from ...observables.volatility.annualisation import annualisation_factor
from .base import (
    EstimatorKind,
    VarianceMethodology,
    compute_returns_from_methodology,
)

__all__ = (
    "RealisedVarianceResult",
    "compute_realised_variance",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RealisedVarianceResult:
    """Immutable realised-variance calculation result with sample-count and completeness tracking."""

    is_complete: bool
    is_partial: bool
    period_variance: Decimal | None
    annualised_variance: Decimal | None
    sample_count: int
    excluded_count: int = 0
    annualisation_factor: Decimal = Decimal("252")
    diagnostics: tuple[str, ...] = ()


def compute_realised_variance(
    observable_id: str,
    points: Sequence[PricePoint],
    methodology: VarianceMethodology | None = None,
    *,
    overnight_flags: Sequence[bool] | None = None,
) -> RealisedVarianceResult:
    """Compute period and annualised realised variance ``RV = (A / denom) * sum(w_i * r_i^2)``."""
    meth = methodology if methodology is not None else VarianceMethodology()
    ann_factor = annualisation_factor(meth.annualisation_basis, eligible_periods=meth.eligible_periods)
    sample = compute_returns_from_methodology(
        observable_id,
        points,
        meth,
        overnight_flags=overnight_flags,
    )
    n = len(sample.returns)

    if meth.expected_sample_count is not None and n < meth.expected_sample_count:
        return RealisedVarianceResult(
            is_complete=False,
            is_partial=(n > 0),
            period_variance=None,
            annualised_variance=None,
            sample_count=n,
            excluded_count=sample.excluded_count,
            annualisation_factor=ann_factor,
            diagnostics=(
                f"sample_count={n}",
                f"expected_sample_count={meth.expected_sample_count}",
            ),
        )

    if n < meth.min_sample_count:
        return RealisedVarianceResult(
            is_complete=False,
            is_partial=(n > 0),
            period_variance=None,
            annualised_variance=None,
            sample_count=n,
            excluded_count=sample.excluded_count,
            annualisation_factor=ann_factor,
            diagnostics=(
                f"sample_count={n}",
                f"min_sample_count={meth.min_sample_count}",
            ),
        )

    rs = [r.value for r in sample.returns]
    ws = list(sample.weights)
    w_sum = sum(ws, Decimal("0"))
    if w_sum <= Decimal("0"):
        raise ValueError("Total weight of return observations must be > 0")

    if meth.estimator_kind is EstimatorKind.ZERO_MEAN:
        ss = sum((w * r * r for w, r in zip(ws, rs)), Decimal("0"))
        period_var = ss / w_sum
    elif meth.estimator_kind is EstimatorKind.POPULATION_MEAN_ADJUSTED:
        mean_r = sum((w * r for w, r in zip(ws, rs)), Decimal("0")) / w_sum
        ss = sum((w * (r - mean_r) * (r - mean_r) for w, r in zip(ws, rs)), Decimal("0"))
        period_var = ss / w_sum
    else:
        # SAMPLE_MEAN_ADJUSTED
        if n < 2:
            raise ValueError("SAMPLE_MEAN_ADJUSTED variance requires at least 2 return observations")
        mean_r = sum((w * r for w, r in zip(ws, rs)), Decimal("0")) / w_sum
        ss = sum((w * (r - mean_r) * (r - mean_r) for w, r in zip(ws, rs)), Decimal("0"))
        denom = w_sum - Decimal("1")
        if denom <= Decimal("0"):
            raise ValueError("Effective sample denominator (sum(w) - 1) must be > 0")
        period_var = ss / denom

    ann_var = ann_factor * period_var
    return RealisedVarianceResult(
        is_complete=True,
        is_partial=False,
        period_variance=period_var,
        annualised_variance=ann_var,
        sample_count=n,
        excluded_count=sample.excluded_count,
        annualisation_factor=ann_factor,
        diagnostics=(
            f"estimator={meth.estimator_kind.value}",
            f"return_type={meth.return_type.value}",
            f"sample_count={n}",
            f"annualisation_factor={format(ann_factor.normalize(), 'f')}",
        ),
    )
