"""Electric power flow rate and interval energy constructors (Section 17.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import FlowCommodityKind, FlowMeasurementType, FlowObservation

__all__ = ("create_power_flow",)


def create_power_flow(
    flow_id: str,
    *,
    value: Decimal | int | str,
    unit: str = "MW",
    measurement_type: FlowMeasurementType | str = FlowMeasurementType.INTERVAL_AVERAGE_RATE,
    **kwargs: Any,
) -> FlowObservation:
    """Create an electric power :class:`FlowObservation` (rate in MW or energy quantity in MWh)."""
    kwargs.pop("commodity_kind", None)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=measurement_type,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=FlowCommodityKind.POWER,
        **kwargs,
    )
