"""Difference transformation (calendar spreads, location differentials, price changes) (Section 32.1)."""

from __future__ import annotations

from ..enums import ObservationOrigin
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
)
from .unit_conversion import convert_observation_unit

__all__ = (
    "compute_observation_difference",
)


def compute_observation_difference(
    first: TransformableObservation,
    second: TransformableObservation,
    *,
    output_id: str | None = None,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
) -> TransformableObservation:
    """Compute ``first - second`` enforcing compatible currencies and optional Core Units alignment."""
    if not isinstance(first, TransformableObservation) or not isinstance(second, TransformableObservation):
        raise TypeError("first and second must be TransformableObservation instances")
    if first.currency != second.currency:
        raise ValueError(
            f"Currency mismatch in difference transformation: {first.currency!r} vs {second.currency!r}"
        )

    unit = target_unit or first.unit
    f_aligned = first if first.unit == unit else (
        convert_observation_unit(first, target_unit=unit) if allow_unit_conversion else None
    )
    s_aligned = second if second.unit == unit else (
        convert_observation_unit(second, target_unit=unit) if allow_unit_conversion else None
    )
    if f_aligned is None or s_aligned is None:
        raise ValueError(f"Unit mismatch in difference transformation: {first.unit!r} vs {second.unit!r}")

    prov = TransformationProvenance(
        transformation_kind=TransformationKind.DIFFERENCE,
        source_observation_ids=(first.observation_id, second.observation_id),
        source_observations=(first, second),
        assumptions={
            "operation": "first - second",
            "target_unit": unit,
            "allow_unit_conversion": allow_unit_conversion,
        },
        core_engine_used="core.units.conversions.convert" if (f_aligned is not first or s_aligned is not second) else None,
        prior_steps=tuple(p for p in (first.provenance, second.provenance) if p is not None),
    )
    return TransformableObservation(
        observation_id=output_id or f"{first.observation_id}__minus__{second.observation_id}",
        value=f_aligned.value - s_aligned.value,
        unit=unit,
        currency=first.currency,
        timestamp=first.timestamp or second.timestamp,
        observation_date=first.observation_date or second.observation_date,
        interval=first.interval or second.interval,
        is_rate=first.is_rate,
        is_additive=first.is_additive,
        origin=ObservationOrigin.CALCULATED,
        status=first.status,
        provenance=prov,
    )
