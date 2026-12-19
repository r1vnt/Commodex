"""Realised volatility ``sqrt(RV)`` delegating to realised variance with explicit decimal/percentage scale (Section 17.3)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from ...observables.returns import PricePoint
from ..variance.base import (
    VarianceMethodology,
    VarianceQuotationBasis,
    convert_volatility_to_quote_basis,
)
from ..variance.realised_variance import compute_realised_variance

__all__ = (
    "RealisedVolatilityResult",
    "compute_realised_volatility",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RealisedVolatilityResult:
    """Immutable realised-volatility calculation result ``sigma = sqrt(RV)``."""

    is_complete: bool
    is_partial: bool
    annualised_volatility: Decimal | None  # Raw decimal scale (e.g. 0.20)
    quoted_volatility: Decimal | None  # Converted into quote_basis (e.g. 0.20 or 20.0)
    quote_basis: VarianceQuotationBasis
    annualised_variance: Decimal | None
    sample_count: int
    excluded_count: int = 0
    diagnostics: tuple[str, ...] = ()


def compute_realised_volatility(
    observable_id: str,
    points: Sequence[PricePoint],
    methodology: VarianceMethodology | None = None,
    *,
    quote_basis: VarianceQuotationBasis = VarianceQuotationBasis.VOLATILITY_UNIT,
    overnight_flags: Sequence[bool] | None = None,
) -> RealisedVolatilityResult:
    """Compute annualised realised volatility ``sqrt(RV)`` under explicit volatility quotation scale."""
    qb = (
        quote_basis
        if isinstance(quote_basis, VarianceQuotationBasis)
        else VarianceQuotationBasis(str(quote_basis))
    )
    if not qb.is_volatility:
        raise ValueError(
            f"compute_realised_volatility requires VOLATILITY_UNIT or VOLATILITY_POINT (got {qb.value!r})"
        )

    rv_res = compute_realised_variance(
        observable_id,
        points,
        methodology,
        overnight_flags=overnight_flags,
    )
    if not rv_res.is_complete or rv_res.annualised_variance is None:
        return RealisedVolatilityResult(
            is_complete=False,
            is_partial=rv_res.is_partial,
            annualised_volatility=None,
            quoted_volatility=None,
            quote_basis=qb,
            annualised_variance=None,
            sample_count=rv_res.sample_count,
            excluded_count=rv_res.excluded_count,
            diagnostics=rv_res.diagnostics,
        )

    vol = rv_res.annualised_variance.sqrt()
    quoted = convert_volatility_to_quote_basis(vol, qb)
    return RealisedVolatilityResult(
        is_complete=True,
        is_partial=False,
        annualised_volatility=vol,
        quoted_volatility=quoted,
        quote_basis=qb,
        annualised_variance=rv_res.annualised_variance,
        sample_count=rv_res.sample_count,
        excluded_count=rv_res.excluded_count,
        diagnostics=(f"quote_basis={qb.value}", *rv_res.diagnostics),
    )
