"""Production technical, flare, boil-off, shrinkage, and line-loss observations (Section 19)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .types import ProductionLossObservation, ProductionObservation

__all__ = (
    "ProductionLossObservation",
    "create_production_loss",
    "compute_loss_fraction",
)


def create_production_loss(
    loss_id: str,
    *,
    asset_id: str,
    commodity: str,
    value: Decimal | int | str,
    unit: str,
    loss_type: str = "technical_loss",
    **kwargs: Any,
) -> ProductionLossObservation:
    """Create an immutable :class:`ProductionLossObservation`."""
    return ProductionLossObservation(
        loss_id=loss_id,
        asset_id=asset_id,
        commodity=commodity,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        loss_type=loss_type,
        **kwargs,
    )


def compute_loss_fraction(
    loss: ProductionLossObservation,
    gross_production: ProductionObservation,
) -> Decimal:
    """Compute exact loss fraction ``loss / gross_production`` aligned in Core Units."""
    if not isinstance(loss, ProductionLossObservation):
        raise TypeError("loss must be a ProductionLossObservation")
    if not isinstance(gross_production, ProductionObservation):
        raise TypeError("gross_production must be a ProductionObservation")
    if gross_production.value <= Decimal("0"):
        raise ValueError("gross_production value must be strictly positive")
    if loss.unit.strip().lower() == gross_production.unit.strip().lower():
        loss_val = loss.value
    else:
        q = convert_units(Quantity(loss.value, loss.unit), gross_production.unit)
        loss_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))
    return loss_val / gross_production.value
