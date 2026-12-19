"""Crude oil and liquid petroleum flow constructors (Section 17)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import FlowCommodityKind, FlowMeasurementType, FlowObservation

__all__ = ("create_oil_flow",)


def create_oil_flow(
    flow_id: str,
    *,
    value: Decimal | int | str,
    unit: str = "bbl",
    measurement_type: FlowMeasurementType | str = FlowMeasurementType.INTERVAL_QUANTITY,
    **kwargs: Any,
) -> FlowObservation:
    """Create a crude/liquids :class:`FlowObservation`."""
    kwargs.pop("commodity_kind", None)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=measurement_type,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=FlowCommodityKind.CRUDE_OIL,
        **kwargs,
    )
