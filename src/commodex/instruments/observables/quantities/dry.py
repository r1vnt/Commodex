"""Dry-basis quantity observations and wet-to-dry moisture conversion (Section 16)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from .types import MeasurementBasis, QuantityObservation, QuantityReferenceConditions

__all__ = (
    "create_dry_quantity",
    "wet_to_dry_quantity",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


def create_dry_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    unit: str | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create a dry-basis :class:`QuantityObservation` (e.g. dry metric tonnes for concentrates/ore/coal)."""
    q = quantity if isinstance(quantity, Quantity) else Quantity(quantity, unit or "")
    kwargs.pop("measurement_basis", None)
    return QuantityObservation(quantity=q, measurement_basis=MeasurementBasis.DRY, **kwargs)


def wet_to_dry_quantity(
    wet_obs: QuantityObservation,
    *,
    moisture_fraction: Decimal | None = None,
) -> QuantityObservation:
    """Convert a wet/as-received quantity into dry mass via ``Q_dry = Q_wet * (1 - moisture_fraction)``."""
    if not isinstance(wet_obs, QuantityObservation):
        raise TypeError("wet_obs must be a QuantityObservation")
    if wet_obs.measurement_basis not in {MeasurementBasis.WET, MeasurementBasis.AS_RECEIVED}:
        raise ValueError(f"Expected WET or AS_RECEIVED basis (got {wet_obs.measurement_basis.value!r})")

    mf = moisture_fraction
    if mf is None and wet_obs.reference_conditions is not None:
        mf = wet_obs.reference_conditions.moisture_fraction
    if mf is None:
        raise ValueError("Explicit moisture_fraction is required for wet-to-dry conversion")
    if isinstance(mf, (bool, float)) or mf < _ZERO or mf >= _ONE:
        raise ValueError("moisture_fraction must satisfy 0 <= moisture_fraction < 1")

    dry_val = wet_obs.value * (_ONE - mf)
    ref_cond = wet_obs.reference_conditions or QuantityReferenceConditions(moisture_fraction=mf)
    return QuantityObservation(
        quantity=Quantity(dry_val, wet_obs.unit),
        quantity_stage=wet_obs.quantity_stage,
        provenance_kind=wet_obs.provenance_kind,
        measurement_basis=MeasurementBasis.DRY,
        measurement_method=wet_obs.measurement_method,
        measurement_interval=wet_obs.measurement_interval,
        reference_conditions=ref_cond,
        measurement_uncertainty=wet_obs.measurement_uncertainty,
        source_reference=wet_obs.source_reference,
        observable_id=wet_obs.observable_id,
        commodity=wet_obs.commodity,
        location=wet_obs.location,
        reference_date=wet_obs.reference_date,
        observed_at=wet_obs.observed_at,
        published_at=wet_obs.published_at,
        origin=ObservationOrigin.CALCULATED,
        status=wet_obs.status,
        metadata={
            **dict(wet_obs.metadata),
            "wet_value": str(wet_obs.value),
            "moisture_fraction": str(mf),
        },
    )
