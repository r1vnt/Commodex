"""Actual physically metered quantity constructors (Section 16.1)."""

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

__all__ = ("create_metered_quantity",)


def create_metered_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    unit: str | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create an externally observed physically metered :class:`QuantityObservation`."""
    q = quantity if isinstance(quantity, Quantity) else Quantity(quantity, unit or "")
    kwargs.pop("quantity_stage", None)
    kwargs.pop("provenance_kind", None)
    kwargs.setdefault("measurement_method", MeasurementMethod.FISCAL_METER)
    return QuantityObservation(
        quantity=q,
        quantity_stage=QuantityStage.METERED,
        provenance_kind=QuantityProvenanceKind.EXTERNAL_OBSERVED,
        **kwargs,
    )
