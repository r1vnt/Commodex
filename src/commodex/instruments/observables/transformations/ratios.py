"""Ratio transformation (intercommodity price ratios, heat-rate ratios) (Section 32.1)."""

from __future__ import annotations

from decimal import Decimal

from ..enums import ObservationOrigin
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
)
from .unit_conversion import convert_observation_unit

__all__ = (
    "compute_observation_ratio",
)

_ZERO = Decimal("0")


def compute_observation_ratio(
    numerator: TransformableObservation,
    denominator: TransformableObservation,
    *,
    output_id: str | None = None,
    align_units: bool = False,
    output_unit: str | None = None,
) -> TransformableObservation:
    """Compute ``numerator / denominator`` enforcing non-zero denominator and recording unit/currency assumptions."""
    if not isinstance(numerator, TransformableObservation) or not isinstance(denominator, TransformableObservation):
        raise TypeError("numerator and denominator must be TransformableObservation instances")
    if numerator.currency != denominator.currency:
        raise ValueError(
            f"Currency mismatch in ratio transformation: {numerator.currency!r} vs {denominator.currency!r}"
        )

    den_aligned = denominator
    if align_units and numerator.unit != denominator.unit:
        den_aligned = convert_observation_unit(denominator, target_unit=numerator.unit)

    if den_aligned.value == _ZERO:
        raise ValueError(f"Cannot compute ratio with zero denominator on {denominator.observation_id!r}")

    unit_label = output_unit or ("ratio" if numerator.unit == den_aligned.unit else f"({numerator.unit})/({den_aligned.unit})")
    prov = TransformationProvenance(
        transformation_kind=TransformationKind.RATIO,
        source_observation_ids=(numerator.observation_id, denominator.observation_id),
        source_observations=(numerator, denominator),
        assumptions={
            "operation": "numerator / denominator",
            "numerator_unit": numerator.unit,
            "denominator_unit": denominator.unit,
            "align_units": align_units,
        },
        core_engine_used="core.units.conversions.convert" if den_aligned is not denominator else None,
        prior_steps=tuple(p for p in (numerator.provenance, denominator.provenance) if p is not None),
    )
    return TransformableObservation(
        observation_id=output_id or f"{numerator.observation_id}__over__{denominator.observation_id}",
        value=numerator.value / den_aligned.value,
        unit=unit_label,
        currency=None,
        timestamp=numerator.timestamp or denominator.timestamp,
        observation_date=numerator.observation_date or denominator.observation_date,
        is_rate=False,
        is_additive=False,
        origin=ObservationOrigin.CALCULATED,
        status=numerator.status,
        provenance=prov,
    )
