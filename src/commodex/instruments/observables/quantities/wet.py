"""Wet / as-received quantity observations and dry-to-wet moisture conversion (Section 16)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from .types import MeasurementBasis, QuantityObservation, QuantityReferenceConditions

__all__ = (
    "create_wet_quantity",
    "dry_to_wet_quantity",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


def create_wet_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    unit: str | None = None,
    moisture_fraction: Decimal | None = None,
    reference_conditions: QuantityReferenceConditions | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create a wet-basis :class:`QuantityObservation` (e.g. wet metric tonnes)."""
    q = quantity if isinstance(quantity, Quantity) else Quantity(quantity, unit or "")
    kwargs.pop("measurement_basis", None)
    if reference_conditions is None and moisture_fraction is not None:
        reference_conditions = QuantityReferenceConditions(moisture_fraction=moisture_fraction)
    return QuantityObservation(
        quantity=q,
        measurement_basis=MeasurementBasis.WET,
        reference_conditions=reference_conditions,
        **kwargs,
    )


def dry_to_wet_quantity(
    dry_obs: QuantityObservation,
    *,
    moisture_fraction: Decimal,
) -> QuantityObservation:
    """Convert a dry-basis quantity into wet mass via ``Q_wet = Q_dry / (1 - moisture_fraction)``."""
    if not isinstance(dry_obs, QuantityObservation):
        raise TypeError("dry_obs must be a QuantityObservation")
    if dry_obs.measurement_basis is not MeasurementBasis.DRY:
        raise ValueError(f"Expected DRY measurement_basis (got {dry_obs.measurement_basis.value!r})")
    if isinstance(moisture_fraction, (bool, float)) or moisture_fraction < _ZERO or moisture_fraction >= _ONE:
        raise ValueError("moisture_fraction must satisfy 0 <= moisture_fraction < 1")

    wet_val = dry_obs.value / (_ONE - moisture_fraction)
    return QuantityObservation(
        quantity=Quantity(wet_val, dry_obs.unit),
        quantity_stage=dry_obs.quantity_stage,
        provenance_kind=dry_obs.provenance_kind,
        measurement_basis=MeasurementBasis.WET,
        measurement_method=dry_obs.measurement_method,
        measurement_interval=dry_obs.measurement_interval,
        reference_conditions=QuantityReferenceConditions(moisture_fraction=moisture_fraction),
        measurement_uncertainty=dry_obs.measurement_uncertainty,
        source_reference=dry_obs.source_reference,
        observable_id=dry_obs.observable_id,
        commodity=dry_obs.commodity,
        location=dry_obs.location,
        reference_date=dry_obs.reference_date,
        observed_at=dry_obs.observed_at,
        published_at=dry_obs.published_at,
        origin=ObservationOrigin.CALCULATED,
        status=dry_obs.status,
        metadata={
            **dict(dry_obs.metadata),
            "dry_value": str(dry_obs.value),
            "moisture_fraction": str(moisture_fraction),
        },
    )
