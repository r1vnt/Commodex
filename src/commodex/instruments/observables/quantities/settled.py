"""Settled (invoiced / final settlement) quantity constructors (Section 16.1)."""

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

__all__ = ("create_settled_quantity",)


def create_settled_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    unit: str | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create a settled :class:`QuantityObservation` used in commercial/financial settlement."""
    q = quantity if isinstance(quantity, Quantity) else Quantity(quantity, unit or "")
    kwargs.pop("quantity_stage", None)
    kwargs.setdefault("provenance_kind", QuantityProvenanceKind.EXTERNAL_OBSERVED)
    kwargs.setdefault("measurement_method", MeasurementMethod.ALLOCATION_STATEMENT)
    return QuantityObservation(quantity=q, quantity_stage=QuantityStage.SETTLED, **kwargs)
