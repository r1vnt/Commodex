"""Balancing imbalance observations and convention-driven computation (Section 17.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from .types import (
    FlowCommodityKind,
    FlowDirection,
    FlowMeasurementType,
    FlowObservation,
    ImbalanceConvention,
)

__all__ = (
    "create_flow_imbalance",
    "compute_flow_imbalance",
)


def create_flow_imbalance(
    flow_id: str,
    *,
    value: Decimal | int | str,
    unit: str,
    convention: ImbalanceConvention | str = ImbalanceConvention.ALLOCATION_MINUS_NOMINATION,
    commodity_kind: FlowCommodityKind | str = FlowCommodityKind.NATURAL_GAS,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> FlowObservation:
    """Create a signed balancing imbalance observation under a defined :class:`ImbalanceConvention`."""
    kwargs.pop("measurement_type", None)
    conv = ImbalanceConvention(str(convention).strip().lower())
    merged = dict(metadata or {})
    merged["imbalance_convention"] = conv.value
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=FlowMeasurementType.IMBALANCE,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=commodity_kind,
        direction=FlowDirection.NET,
        metadata=merged,
        **kwargs,
    )


def compute_flow_imbalance(
    actual_or_allocated: FlowObservation,
    reference_or_nominated: FlowObservation,
    *,
    flow_id: str,
    convention: ImbalanceConvention | str = ImbalanceConvention.ALLOCATION_MINUS_NOMINATION,
    target_unit: str | None = None,
) -> FlowObservation:
    """Compute signed balancing imbalance ``actual - reference`` aligned via Core Units."""
    if not isinstance(actual_or_allocated, FlowObservation) or not isinstance(reference_or_nominated, FlowObservation):
        raise TypeError("Both arguments must be FlowObservation instances")
    if actual_or_allocated.is_rate or reference_or_nominated.is_rate:
        raise ValueError("Cannot compute quantity imbalance directly from raw rate observations; integrate rates first")

    unit = target_unit or actual_or_allocated.unit
    q_act = Quantity(actual_or_allocated.value, actual_or_allocated.unit)
    q_ref = Quantity(reference_or_nominated.value, reference_or_nominated.unit)
    if actual_or_allocated.unit.strip().lower() != unit.strip().lower():
        q_act = convert_units(q_act, unit)
    if reference_or_nominated.unit.strip().lower() != unit.strip().lower():
        q_ref = convert_units(q_ref, unit)

    act_val = q_act.magnitude if isinstance(q_act.magnitude, Decimal) else Decimal(str(q_act.magnitude))
    ref_val = q_ref.magnitude if isinstance(q_ref.magnitude, Decimal) else Decimal(str(q_ref.magnitude))
    conv = ImbalanceConvention(str(convention).strip().lower())
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=FlowMeasurementType.IMBALANCE,
        value=act_val - ref_val,
        unit=unit,
        commodity_kind=actual_or_allocated.commodity_kind,
        direction=FlowDirection.NET,
        interval=actual_or_allocated.interval or reference_or_nominated.interval,
        gas_day=actual_or_allocated.gas_day or reference_or_nominated.gas_day,
        facility_id=actual_or_allocated.facility_id or reference_or_nominated.facility_id,
        location=actual_or_allocated.location or reference_or_nominated.location,
        origin=ObservationOrigin.CALCULATED,
        metadata={
            "imbalance_convention": conv.value,
            "actual_flow_id": actual_or_allocated.flow_id,
            "reference_flow_id": reference_or_nominated.flow_id,
        },
    )
