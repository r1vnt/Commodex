"""Pipeline entry/exit/throughput flow constructors (Section 17)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import FlowCommodityKind, FlowDirection, FlowMeasurementType, FlowObservation

__all__ = ("create_pipeline_flow",)


def create_pipeline_flow(
    flow_id: str,
    *,
    pipeline_id: str,
    value: Decimal | int | str,
    unit: str,
    commodity_kind: FlowCommodityKind | str = FlowCommodityKind.NATURAL_GAS,
    direction: FlowDirection | str = FlowDirection.ENTRY,
    measurement_type: FlowMeasurementType | str = FlowMeasurementType.INTERVAL_QUANTITY,
    **kwargs: Any,
) -> FlowObservation:
    """Create a pipeline :class:`FlowObservation` attributed to ``pipeline_id``."""
    kwargs.setdefault("facility_id", pipeline_id)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=measurement_type,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=commodity_kind,
        direction=direction,
        **kwargs,
    )
