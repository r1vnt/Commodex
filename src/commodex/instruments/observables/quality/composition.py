"""Chemical, gas, LNG, metal, and fertiliser composition observations (Section 18.1)."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from .types import CompositionObservation

__all__ = (
    "CompositionObservation",
    "create_composition_observation",
    "normalise_composition",
)


def create_composition_observation(
    composition_id: str,
    *,
    components: Mapping[str, Decimal | int | str],
    unit: str = "mol%",
    **kwargs: Any,
) -> CompositionObservation:
    """Create a multi-component :class:`CompositionObservation` without silently renormalising raw lab totals."""
    return CompositionObservation(
        composition_id=composition_id,
        components=components,  # type: ignore[arg-type]
        unit=unit,
        **kwargs,
    )


def normalise_composition(
    obs: CompositionObservation,
    *,
    target_total: Decimal = Decimal("100"),
) -> CompositionObservation:
    """Explicitly renormalise a :class:`CompositionObservation` so components sum to ``target_total``."""
    if not isinstance(obs, CompositionObservation):
        raise TypeError("obs must be a CompositionObservation")
    if isinstance(target_total, (bool, float)) or target_total <= Decimal("0"):
        raise ValueError("target_total must be a positive Decimal")
    raw_total = obs.total_concentration
    if raw_total <= Decimal("0"):
        raise ValueError("Cannot normalise a composition with zero total concentration")
    scaled = {k: (v / raw_total) * target_total for k, v in obs.components.items()}
    return CompositionObservation(
        composition_id=f"{obs.composition_id}.NORMALISED",
        components=scaled,
        unit=obs.unit,
        measurement_basis=obs.measurement_basis,
        sample_reference=obs.sample_reference,
        laboratory_reference=obs.laboratory_reference,
        reported_at=obs.reported_at,
        commodity_sector=obs.commodity_sector,
        censored_components=obs.censored_components,
        metadata={**dict(obs.metadata), "unnormalised_total": str(raw_total), "target_total": str(target_total)},
    )
