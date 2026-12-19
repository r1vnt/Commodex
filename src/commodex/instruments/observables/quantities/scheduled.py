"""Operationally scheduled quantity constructors (Section 16.1)."""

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

__all__ = ("create_scheduled_quantity",)


def create_scheduled_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    unit: str | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create an operationally scheduled :class:`QuantityObservation` (never assumed equal to metered)."""
    q = quantity if isinstance(quantity, Quantity) else Quantity(quantity, unit or "")
    kwargs.pop("quantity_stage", None)
    kwargs.setdefault("provenance_kind", QuantityProvenanceKind.EXTERNAL_OBSERVED)
    kwargs.setdefault("measurement_method", MeasurementMethod.NOMINATION_SCHEDULE)
    return QuantityObservation(quantity=q, quantity_stage=QuantityStage.SCHEDULED, **kwargs)
