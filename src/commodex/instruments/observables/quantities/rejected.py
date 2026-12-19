"""Contractually rejected quantity constructors (Section 16.1)."""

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

__all__ = ("create_rejected_quantity",)


def create_rejected_quantity(
    quantity: Quantity | Decimal | int | str,
    *,
    unit: str | None = None,
    rejection_reason: str | None = None,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> QuantityObservation:
    """Create a rejected :class:`QuantityObservation` with optional rejection reason."""
    q = quantity if isinstance(quantity, Quantity) else Quantity(quantity, unit or "")
    kwargs.pop("quantity_stage", None)
    kwargs.setdefault("provenance_kind", QuantityProvenanceKind.EXTERNAL_OBSERVED)
    kwargs.setdefault("measurement_method", MeasurementMethod.INSPECTION_CERTIFICATE)
    merged = dict(metadata or {})
    if rejection_reason is not None:
        merged["rejection_reason"] = rejection_reason
    return QuantityObservation(quantity=q, quantity_stage=QuantityStage.REJECTED, metadata=merged, **kwargs)
