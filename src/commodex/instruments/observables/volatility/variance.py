"""Variance observation constructors and exact vol <-> variance conversions (Section 14)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin
from .enums import VolatilityModelConvention, VolatilityQuoteScale
from .types import VarianceObservation, VolatilityObservation

__all__ = (
    "VarianceObservation",
    "create_variance_observation",
    "variance_from_volatility",
    "volatility_from_variance",
)


def create_variance_observation(
    variance_id: str,
    *,
    underlying_reference: str,
    reference_date: date,
    value: Decimal | int | str,
    **kwargs: Any,
) -> VarianceObservation:
    """Create a non-negative :class:`VarianceObservation`."""
    return VarianceObservation(
        variance_id=variance_id,
        underlying_reference=underlying_reference,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        **kwargs,
    )


def variance_from_volatility(
    obs: VolatilityObservation,
    *,
    variance_id: str,
) -> VarianceObservation:
    """Compute exact variance ``sigma^2`` preserving model convention, annualisation, and units."""
    if not isinstance(obs, VolatilityObservation):
        raise TypeError("obs must be a VolatilityObservation")
    sigma = (
        obs.value
        if obs.model_convention is VolatilityModelConvention.NORMAL
        else obs.as_decimal_relative_volatility
    )
    return VarianceObservation(
        variance_id=variance_id,
        underlying_reference=obs.underlying_reference,
        reference_date=obs.reference_date,
        value=sigma * sigma,
        volatility_type=obs.volatility_type,
        model_convention=obs.model_convention,
        annualisation_basis=obs.annualisation_basis,
        expiry=obs.expiry,
        currency=obs.currency,
        price_unit=obs.price_unit,
        provider_id=obs.provider_id,
        origin=ObservationOrigin.CALCULATED,
        status=obs.status,
    )


def volatility_from_variance(
    var_obs: VarianceObservation,
    *,
    volatility_id: str,
) -> VolatilityObservation:
    """Compute exact volatility ``sqrt(variance)`` preserving dimensional convention."""
    if not isinstance(var_obs, VarianceObservation):
        raise TypeError("var_obs must be a VarianceObservation")
    if var_obs.model_convention is VolatilityModelConvention.SHIFTED_LOGNORMAL:
        raise ValueError("Cannot recover shifted-lognormal volatility from variance without shift parameter")
    scale = (
        VolatilityQuoteScale.PRICE_UNIT_VOLATILITY
        if var_obs.model_convention is VolatilityModelConvention.NORMAL
        else VolatilityQuoteScale.DECIMAL
    )
    return VolatilityObservation(
        volatility_id=volatility_id,
        underlying_reference=var_obs.underlying_reference,
        reference_date=var_obs.reference_date,
        value=var_obs.value.sqrt(),
        volatility_type=var_obs.volatility_type,
        model_convention=var_obs.model_convention,
        quote_scale=scale,
        annualisation_basis=var_obs.annualisation_basis,
        expiry=var_obs.expiry,
        currency=var_obs.currency,
        price_unit=var_obs.price_unit,
        provider_id=var_obs.provider_id,
        origin=ObservationOrigin.CALCULATED,
        status=var_obs.status,
    )
