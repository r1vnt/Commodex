"""Storage facility withdrawal flow constructors (Section 17)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import FlowCommodityKind, FlowDirection, FlowMeasurementType, FlowObservation

__all__ = ("create_withdrawal_flow",)


def create_withdrawal_flow(
    flow_id: str,
    *,
    facility_id: str,
    value: Decimal | int | str,
    unit: str,
    commodity_kind: FlowCommodityKind | str = FlowCommodityKind.NATURAL_GAS,
    measurement_type: FlowMeasurementType | str = FlowMeasurementType.INTERVAL_QUANTITY,
    **kwargs: Any,
) -> FlowObservation:
    """Create a storage withdrawal :class:`FlowObservation` (``FlowDirection.WITHDRAWAL``)."""
    kwargs.pop("direction", None)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=measurement_type,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=commodity_kind,
        direction=FlowDirection.WITHDRAWAL,
        facility_id=facility_id,
        **kwargs,
    )
