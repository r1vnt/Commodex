"""Terminal send-out / loading / throughput flow constructors (Section 17)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import FlowCommodityKind, FlowDirection, FlowMeasurementType, FlowObservation

__all__ = ("create_terminal_flow",)


def create_terminal_flow(
    flow_id: str,
    *,
    terminal_id: str,
    value: Decimal | int | str,
    unit: str,
    commodity_kind: FlowCommodityKind | str = FlowCommodityKind.LNG,
    direction: FlowDirection | str = FlowDirection.EXIT,
    measurement_type: FlowMeasurementType | str = FlowMeasurementType.INTERVAL_QUANTITY,
    **kwargs: Any,
) -> FlowObservation:
    """Create a terminal throughput :class:`FlowObservation` attributed to ``terminal_id``."""
    kwargs.setdefault("facility_id", terminal_id)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=measurement_type,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=commodity_kind,
        direction=direction,
        **kwargs,
    )
