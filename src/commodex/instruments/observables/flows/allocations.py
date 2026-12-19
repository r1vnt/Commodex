"""Attributed settlement allocation flow constructors (Section 17.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import FlowCommodityKind, FlowMeasurementType, FlowObservation

__all__ = ("create_flow_allocation",)


def create_flow_allocation(
    flow_id: str,
    *,
    value: Decimal | int | str,
    unit: str,
    commodity_kind: FlowCommodityKind | str = FlowCommodityKind.NATURAL_GAS,
    **kwargs: Any,
) -> FlowObservation:
    """Create an attributed settlement allocation flow (``FlowMeasurementType.ALLOCATION``)."""
    kwargs.pop("measurement_type", None)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=FlowMeasurementType.ALLOCATION,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=commodity_kind,
        **kwargs,
    )
