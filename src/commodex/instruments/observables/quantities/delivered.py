"""Physically delivered quantity constructors (Section 16.1)."""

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

__all__ = ("create_delivered_quantity",)


def create_delivered_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    unit: str | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create a physically transferred/delivered :class:`QuantityObservation`."""
    q = quantity if isinstance(quantity, Quantity) else Quantity(quantity, unit or "")
    kwargs.pop("quantity_stage", None)
    kwargs.setdefault("provenance_kind", QuantityProvenanceKind.EXTERNAL_OBSERVED)
    kwargs.setdefault("measurement_method", MeasurementMethod.CUSTODY_TRANSFER_METER)
    return QuantityObservation(quantity=q, quantity_stage=QuantityStage.DELIVERED, **kwargs)
