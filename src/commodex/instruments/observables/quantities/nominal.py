"""Contracted and nominal quantity constructors originating from instrument terms (Section 16.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.types import Quantity
from .types import (
    MeasurementMethod,
    QuantityObservation,
    QuantityProvenanceKind,
    QuantityStage,
)

__all__ = (
    "create_contracted_quantity",
    "create_nominal_quantity",
)


def _as_qty(quantity: Quantity | Decimal | int | str, unit: str | None) -> Quantity:
    if isinstance(quantity, Quantity):
        return quantity
    if unit is None:
        raise ValueError("unit is required when quantity is passed as a numeric scalar")
    return Quantity(quantity, unit)


def create_contracted_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    unit: str | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create a stated contractual quantity originating from instrument terms."""
    kwargs.pop("quantity_stage", None)
    kwargs.pop("provenance_kind", None)
    kwargs.setdefault("measurement_method", MeasurementMethod.CONTRACTUAL_TERM)
    return QuantityObservation(
        quantity=_as_qty(quantity, unit),
        quantity_stage=QuantityStage.CONTRACTED,
        provenance_kind=QuantityProvenanceKind.CONTRACTUAL_TERM,
        **kwargs,
    )


def create_nominal_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    unit: str | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create a nominal / reference contractual quantity."""
    kwargs.pop("quantity_stage", None)
    kwargs.pop("provenance_kind", None)
    kwargs.setdefault("measurement_method", MeasurementMethod.CONTRACTUAL_TERM)
    return QuantityObservation(
        quantity=_as_qty(quantity, unit),
        quantity_stage=QuantityStage.NOMINAL,
        provenance_kind=QuantityProvenanceKind.CONTRACTUAL_TERM,
        **kwargs,
    )
