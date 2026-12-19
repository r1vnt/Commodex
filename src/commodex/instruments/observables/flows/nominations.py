"""Operational nomination and confirmed-flow constructors (Section 17.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import FlowCommodityKind, FlowMeasurementType, FlowObservation

__all__ = (
    "create_flow_nomination",
    "create_confirmed_flow",
)


def create_flow_nomination(
    flow_id: str,
    *,
    value: Decimal | int | str,
    unit: str,
    commodity_kind: FlowCommodityKind | str = FlowCommodityKind.NATURAL_GAS,
    **kwargs: Any,
) -> FlowObservation:
    """Create a requested operational flow nomination (``FlowMeasurementType.NOMINATION``)."""
    kwargs.pop("measurement_type", None)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=FlowMeasurementType.NOMINATION,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=commodity_kind,
        **kwargs,
    )


def create_confirmed_flow(
    flow_id: str,
    *,
    value: Decimal | int | str,
    unit: str,
    commodity_kind: FlowCommodityKind | str = FlowCommodityKind.NATURAL_GAS,
    **kwargs: Any,
) -> FlowObservation:
    """Create an accepted/confirmed operational flow (``FlowMeasurementType.CONFIRMED_FLOW``)."""
    kwargs.pop("measurement_type", None)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=FlowMeasurementType.CONFIRMED_FLOW,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=commodity_kind,
        **kwargs,
    )
