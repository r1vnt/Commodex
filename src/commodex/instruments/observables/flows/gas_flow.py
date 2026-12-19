"""Natural gas flow rate and contractual gas-day quantity constructors (Section 17.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .types import FlowCommodityKind, FlowMeasurementType, FlowObservation

__all__ = (
    "create_gas_flow",
    "create_gas_day_quantity",
)


def create_gas_flow(
    flow_id: str,
    *,
    value: Decimal | int | str,
    unit: str,
    measurement_type: FlowMeasurementType | str = FlowMeasurementType.INTERVAL_QUANTITY,
    **kwargs: Any,
) -> FlowObservation:
    """Create a natural gas :class:`FlowObservation`."""
    kwargs.pop("commodity_kind", None)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=measurement_type,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=FlowCommodityKind.NATURAL_GAS,
        **kwargs,
    )


def create_gas_day_quantity(
    flow_id: str,
    *,
    gas_day: date,
    value: Decimal | int | str,
    unit: str = "MMBtu",
    **kwargs: Any,
) -> FlowObservation:
    """Create a daily natural-gas quantity observation anchored to a contractual ``gas_day``."""
    kwargs.pop("commodity_kind", None)
    kwargs.pop("measurement_type", None)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=FlowMeasurementType.DAILY_QUANTITY,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=FlowCommodityKind.NATURAL_GAS,
        gas_day=gas_day,
        **kwargs,
    )
