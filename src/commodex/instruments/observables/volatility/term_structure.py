"""Supplied volatility term-structure point collections (Section 14.2 — no surface calibration or fitting)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

from .quotation_conventions import ensure_compatible_volatility_conventions
from .types import (
    VolatilityObservation,
    VolatilityTermStructureObservation,
    VolatilityTermStructurePoint,
)

__all__ = (
    "VolatilityTermStructurePoint",
    "VolatilityTermStructureObservation",
    "create_volatility_term_structure",
    "term_structure_from_observations",
)


def create_volatility_term_structure(
    term_structure_id: str,
    *,
    underlying_reference: str,
    reference_date: date,
    points: Sequence[VolatilityTermStructurePoint],
    **kwargs: Any,
) -> VolatilityTermStructureObservation:
    """Create a :class:`VolatilityTermStructureObservation` from externally supplied expiry points."""
    return VolatilityTermStructureObservation(
        term_structure_id=term_structure_id,
        underlying_reference=underlying_reference,
        reference_date=reference_date,
        points=tuple(points),
        **kwargs,
    )


def term_structure_from_observations(
    observations: Sequence[VolatilityObservation],
    *,
    term_structure_id: str,
) -> VolatilityTermStructureObservation:
    """Assemble homogeneous :class:`VolatilityObservation` expiry points without interpolating or fitting."""
    items = tuple(observations)
    if not items:
        raise ValueError("observations cannot be empty")
    first = items[0]
    pts: list[VolatilityTermStructurePoint] = []
    for obs in items:
        ensure_compatible_volatility_conventions(first, obs)
        if obs.underlying_reference != first.underlying_reference:
            raise ValueError("All observations in a term structure must share underlying_reference")
        if obs.reference_date != first.reference_date:
            raise ValueError("All observations in a term structure must share reference_date")
        if obs.expiry is None:
            raise ValueError("All observations in a term structure must specify expiry")
        pts.append(
            VolatilityTermStructurePoint(
                expiry=obs.expiry,
                value=obs.value,
                underlying_maturity=obs.underlying_maturity,
            )
        )
    return VolatilityTermStructureObservation(
        term_structure_id=term_structure_id,
        underlying_reference=first.underlying_reference,
        reference_date=first.reference_date,
        points=tuple(pts),
        volatility_type=first.volatility_type,
        model_convention=first.model_convention,
        quote_coordinate=first.quote_coordinate,
        quote_scale=first.quote_scale,
        annualisation_basis=first.annualisation_basis,
        currency=first.currency,
        price_unit=first.price_unit,
        shift=first.shift,
        provider_id=first.provider_id,
    )
