"""Realised covariance calculation engine over paired aligned return series (Section 17.1 & 17.5)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from ...observables.returns import PricePoint
from ...observables.volatility.annualisation import annualisation_factor
from ..variance.base import EstimatorKind, compute_returns_from_methodology
from .realised_correlation import CorrelationMethodology, align_paired_price_series

__all__ = (
    "RealisedCovarianceResult",
    "compute_realised_covariance",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RealisedCovarianceResult:
    """Immutable realised-covariance calculation result."""

    is_complete: bool
    is_partial: bool
    period_covariance: Decimal | None = None
    annualised_covariance: Decimal | None = None
    paired_sample_count: int = 0
    unmatched_count: int = 0
    annualisation_factor: Decimal = Decimal("252")
    diagnostics: tuple[str, ...] = ()


def compute_realised_covariance(
    id_1: str,
    series_1: Sequence[PricePoint],
    id_2: str,
    series_2: Sequence[PricePoint],
    methodology: CorrelationMethodology | None = None,
) -> RealisedCovarianceResult:
    """Compute period and annualised realised covariance ``Cov(r_1, r_2)`` under ``methodology``."""
    meth = methodology if methodology is not None else CorrelationMethodology()
    ann_factor = annualisation_factor(meth.annualisation_basis, eligible_periods=meth.eligible_periods)
    a1, a2, unmatched = align_paired_price_series(
        id_1, series_1, id_2, series_2, alignment_method=meth.alignment_method
    )
    vm = meth.to_variance_methodology()
    s1 = compute_returns_from_methodology(id_1, a1, vm)
    s2 = compute_returns_from_methodology(id_2, a2, vm)
    n = min(len(s1.returns), len(s2.returns))

    if (meth.expected_paired_observations is not None and n < meth.expected_paired_observations) or (
        n < meth.min_paired_observations
    ):
        return RealisedCovarianceResult(
            is_complete=False,
            is_partial=(n > 0),
            paired_sample_count=n,
            unmatched_count=unmatched,
            annualisation_factor=ann_factor,
            diagnostics=(f"paired_sample_count={n}",),
        )

    r1 = [r.value for r in s1.returns[:n]]
    r2 = [r.value for r in s2.returns[:n]]

    if meth.estimator_kind is EstimatorKind.ZERO_MEAN:
        sxy = sum((x * y for x, y in zip(r1, r2)), Decimal("0"))
        period_cov = sxy / Decimal(n)
    elif meth.estimator_kind is EstimatorKind.POPULATION_MEAN_ADJUSTED:
        m1 = sum(r1, Decimal("0")) / Decimal(n)
        m2 = sum(r2, Decimal("0")) / Decimal(n)
        sxy = sum(((x - m1) * (y - m2) for x, y in zip(r1, r2)), Decimal("0"))
        period_cov = sxy / Decimal(n)
    else:
        if n < 2:
            raise ValueError("SAMPLE_MEAN_ADJUSTED covariance requires at least 2 paired return observations")
        m1 = sum(r1, Decimal("0")) / Decimal(n)
        m2 = sum(r2, Decimal("0")) / Decimal(n)
        sxy = sum(((x - m1) * (y - m2) for x, y in zip(r1, r2)), Decimal("0"))
        period_cov = sxy / Decimal(n - 1)

    return RealisedCovarianceResult(
        is_complete=True,
        is_partial=False,
        period_covariance=period_cov,
        annualised_covariance=ann_factor * period_cov,
        paired_sample_count=n,
        unmatched_count=unmatched,
        annualisation_factor=ann_factor,
        diagnostics=(
            f"estimator={meth.estimator_kind.value}",
            f"paired_sample_count={n}",
            f"annualisation_factor={format(ann_factor.normalize(), 'f')}",
        ),
    )
