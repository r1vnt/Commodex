"""Volatility annualisation delegating to Core Conventions day_count.annualisation (Section 14.1)."""

from __future__ import annotations

from decimal import Decimal

from ....core.conventions.day_count.annualisation import (
    AnnualisationBasis,
    annualisation_factor,
    annualise_volatility,
    square_root_of_time_factor,
)

__all__ = (
    "AnnualisationBasis",
    "annualisation_factor",
    "square_root_of_time_factor",
    "annualise_volatility",
    "deannualise_volatility",
)


def deannualise_volatility(
    annualised_volatility: Decimal | int | str,
    basis: AnnualisationBasis | str | int | Decimal,
    *,
    eligible_periods: int | None = None,
) -> Decimal:
    """Convert an annualised volatility into a single-period volatility under square-root-of-time scaling."""
    if isinstance(annualised_volatility, (bool, float)):
        raise TypeError("annualised_volatility must be Decimal, int, or decimal string")
    sigma = annualised_volatility if isinstance(annualised_volatility, Decimal) else Decimal(str(annualised_volatility))
    if not sigma.is_finite() or sigma < 0:
        raise ValueError("annualised_volatility must be finite and non-negative")
    n = annualisation_factor(basis, eligible_periods=eligible_periods)
    return sigma / n.sqrt()
