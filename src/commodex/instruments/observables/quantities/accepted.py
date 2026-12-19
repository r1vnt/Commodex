"""Contractually accepted quantity constructors (Section 16.1)."""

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

__all__ = ("create_accepted_quantity",)


def create_accepted_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    unit: str | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create a contractually recognised/accepted :class:`QuantityObservation`."""
    q = quantity if isinstance(quantity, Quantity) else Quantity(quantity, unit or "")
    kwargs.pop("quantity_stage", None)
    kwargs.setdefault("provenance_kind", QuantityProvenanceKind.EXTERNAL_OBSERVED)
    kwargs.setdefault("measurement_method", MeasurementMethod.INSPECTION_CERTIFICATE)
    return QuantityObservation(quantity=q, quantity_stage=QuantityStage.ACCEPTED, **kwargs)
