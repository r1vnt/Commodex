"""Audited physical quantity measurement corrections (Section 16)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ..enums import ObservationStatus
from .types import QuantityCorrectionRecord, QuantityObservation

__all__ = (
    "QuantityCorrectionRecord",
    "apply_quantity_correction",
)


def apply_quantity_correction(
    original: QuantityObservation,
    *,
    corrected_quantity: Quantity | Decimal | int | str,
    revised_at: datetime | None = None,
    reason: str = "",
    source_reference: str | None = None,
) -> QuantityCorrectionRecord:
    """Create a corrected :class:`QuantityObservation` preserving the original measurement and exact delta."""
    if not isinstance(original, QuantityObservation):
        raise TypeError("original must be a QuantityObservation")
    new_qty = (
        corrected_quantity
        if isinstance(corrected_quantity, Quantity)
        else Quantity(corrected_quantity, original.unit)
    )
    new_unit = f"{new_qty.units:~}" or str(new_qty.units)
    aligned_new = (
        new_qty
        if new_unit.lower() == original.unit.lower()
        else convert_units(new_qty, original.unit)
    )
    aligned_val = aligned_new.magnitude if isinstance(aligned_new.magnitude, Decimal) else Decimal(str(aligned_new.magnitude))
    corrected_obs = QuantityObservation(
        quantity=new_qty,
        quantity_stage=original.quantity_stage,
        provenance_kind=original.provenance_kind,
        measurement_basis=original.measurement_basis,
        measurement_method=original.measurement_method,
        measurement_interval=original.measurement_interval,
        reference_conditions=original.reference_conditions,
        measurement_uncertainty=original.measurement_uncertainty,
        source_reference=source_reference or original.source_reference,
        observable_id=original.observable_id,
        commodity=original.commodity,
        location=original.location,
        reference_date=original.reference_date,
        observed_at=original.observed_at,
        published_at=revised_at or original.published_at,
        origin=original.origin,
        status=ObservationStatus.CORRECTED,
        metadata={
            **dict(original.metadata),
            "prior_value": str(original.value),
            "prior_unit": original.unit,
            "correction_reason": reason,
        },
    )
    return QuantityCorrectionRecord(
        original_observation=original,
        corrected_observation=corrected_obs,
        delta=aligned_val - original.value,
        unit=original.unit,
        revised_at=revised_at,
        reason=reason,
        source_reference=source_reference or original.source_reference,
    )
