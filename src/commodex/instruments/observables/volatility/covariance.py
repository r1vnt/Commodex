"""Covariance observation constructors and exact pairwise ``rho * sigma_a * sigma_b`` helper (Section 14)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin
from .enums import VolatilityModelConvention
from .quotation_conventions import ensure_compatible_volatility_conventions
from .types import CorrelationObservation, CovarianceObservation, VolatilityObservation

__all__ = (
    "CovarianceObservation",
    "create_covariance_observation",
    "covariance_from_correlation_and_vols",
)


def create_covariance_observation(
    covariance_id: str,
    *,
    observable_a: str,
    observable_b: str,
    reference_date: date,
    value: Decimal | int | str,
    **kwargs: Any,
) -> CovarianceObservation:
    """Create an externally supplied :class:`CovarianceObservation`."""
    return CovarianceObservation(
        covariance_id=covariance_id,
        observable_a=observable_a,
        observable_b=observable_b,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        **kwargs,
    )


def covariance_from_correlation_and_vols(
    correlation: CorrelationObservation,
    vol_a: VolatilityObservation,
    vol_b: VolatilityObservation,
    *,
    covariance_id: str,
) -> CovarianceObservation:
    """Compute exact pairwise covariance ``rho * sigma_a * sigma_b`` across compatible volatility conventions."""
    if not isinstance(correlation, CorrelationObservation):
        raise TypeError("correlation must be a CorrelationObservation")
    ensure_compatible_volatility_conventions(vol_a, vol_b, require_same_scale=False)

    obs_pair = {vol_a.underlying_reference, vol_b.underlying_reference}
    corr_pair = {correlation.observable_a, correlation.observable_b}
    if obs_pair != corr_pair:
        raise ValueError(
            f"Volatility underlyings {sorted(obs_pair)} do not match correlation pair {sorted(corr_pair)}"
        )
    if len({correlation.reference_date, vol_a.reference_date, vol_b.reference_date}) != 1:
        raise ValueError("Correlation and both volatilities must share the same reference_date")

    sa = vol_a.value if vol_a.model_convention is VolatilityModelConvention.NORMAL else vol_a.as_decimal_relative_volatility
    sb = vol_b.value if vol_b.model_convention is VolatilityModelConvention.NORMAL else vol_b.as_decimal_relative_volatility
    cov_value = correlation.value * sa * sb

    return CovarianceObservation(
        covariance_id=covariance_id,
        observable_a=vol_a.underlying_reference,
        observable_b=vol_b.underlying_reference,
        reference_date=correlation.reference_date,
        value=cov_value,
        model_convention=vol_a.model_convention,
        annualisation_basis=vol_a.annualisation_basis,
        return_basis=correlation.return_basis,
        window_days=correlation.window_days,
        currency_a=vol_a.currency,
        currency_b=vol_b.currency,
        provider_id=correlation.provider_id,
        origin=ObservationOrigin.CALCULATED,
    )
