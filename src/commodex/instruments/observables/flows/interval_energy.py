"""Interval energy and DST-aware power-to-energy conversion helpers (Section 17.2)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from ....core.calendar.durations import elapsed_hours
from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from ..types import ObservationWindow
from .types import (
    FlowCommodityKind,
    FlowMeasurementType,
    FlowObservation,
    GapTreatmentPolicy,
)

__all__ = (
    "create_interval_quantity",
    "power_rate_to_interval_energy",
    "aggregate_interval_quantities",
)


def create_interval_quantity(
    flow_id: str,
    *,
    value: Decimal | int | str,
    unit: str,
    interval: ObservationWindow,
    commodity_kind: FlowCommodityKind | str = FlowCommodityKind.POWER,
    **kwargs: Any,
) -> FlowObservation:
    """Create an interval delivery quantity observation (e.g. MWh over an hour or DST delivery day)."""
    if not isinstance(interval, ObservationWindow):
        raise TypeError("interval must be an ObservationWindow")
    kwargs.pop("measurement_type", None)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=FlowMeasurementType.INTERVAL_QUANTITY,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=commodity_kind,
        interval=interval,
        **kwargs,
    )


def power_rate_to_interval_energy(
    flow_id: str,
    *,
    average_power_mw: Decimal | int | str,
    start: datetime,
    end: datetime,
    target_energy_unit: str = "MWh",
    **kwargs: Any,
) -> FlowObservation:
    """Convert constant/interval-average MW over ``[start, end)`` to energy using Core Calendar DST hours & Core Units.

    Automatically yields 23 h, 24 h, or 25 h across timezone DST spring-forward and fall-back transitions.
    """
    if isinstance(average_power_mw, (bool, float)):
        raise TypeError("average_power_mw must be Decimal, int, or decimal string")
    mw = average_power_mw if isinstance(average_power_mw, Decimal) else Decimal(str(average_power_mw))
    hours = elapsed_hours(start, end, as_decimal=True)
    assert isinstance(hours, Decimal)
    energy = Quantity(mw * hours, "MWh")
    if target_energy_unit.strip().lower() != "mwh":
        energy = convert_units(energy, target_energy_unit)

    meta = dict(kwargs.pop("metadata", {}) or {})
    meta["average_power_mw"] = str(mw)
    meta["elapsed_hours"] = str(hours)
    e_val = energy.magnitude if isinstance(energy.magnitude, Decimal) else Decimal(str(energy.magnitude))
    e_unit = f"{energy.units:~}" or str(energy.units)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=FlowMeasurementType.INTERVAL_QUANTITY,
        value=e_val,
        unit=e_unit,
        commodity_kind=FlowCommodityKind.POWER,
        interval=ObservationWindow(start=start, end=end),
        origin=ObservationOrigin.CALCULATED,
        metadata=meta,
        **kwargs,
    )


def aggregate_interval_quantities(
    observations: Sequence[FlowObservation],
    *,
    flow_id: str,
    target_unit: str | None = None,
    gap_policy: GapTreatmentPolicy | str = GapTreatmentPolicy.PROHIBIT_ZERO_ASSUMPTION,
    allow_incomplete_intervals: bool = False,
) -> FlowObservation:
    """Sum contiguous interval quantities in a common Core Units basis while flagging/rejecting gaps and overlaps."""
    from .validation import detect_interval_anomalies

    items = tuple(observations)
    if not items:
        raise ValueError("observations cannot be empty")
    for obs in items:
        if not isinstance(obs, FlowObservation):
            raise TypeError("observations must contain FlowObservation instances")
        if obs.measurement_type not in {
            FlowMeasurementType.INTERVAL_QUANTITY,
            FlowMeasurementType.DAILY_QUANTITY,
        }:
            raise ValueError(
                f"aggregate_interval_quantities requires INTERVAL_QUANTITY or DAILY_QUANTITY "
                f"(got {obs.measurement_type.value!r}); cannot sum raw flow rates directly"
            )

    anomalies = detect_interval_anomalies(items)
    if anomalies.duplicate_intervals:
        raise ValueError(f"Duplicate intervals detected: {len(anomalies.duplicate_intervals)}")
    if anomalies.overlapping_pairs:
        raise ValueError(f"Overlapping intervals detected: {len(anomalies.overlapping_pairs)}")
    if anomalies.incomplete_indices and not allow_incomplete_intervals:
        raise ValueError(f"Incomplete intervals detected at indices {anomalies.incomplete_indices}")

    gpol = GapTreatmentPolicy(str(gap_policy).strip().lower())
    if anomalies.gaps and gpol is GapTreatmentPolicy.PROHIBIT_ZERO_ASSUMPTION:
        raise ValueError(
            f"Detected {len(anomalies.gaps)} measurement gap(s); "
            "refusing to treat gaps as zero flow without GapTreatmentPolicy.AUTHORISED_ZERO_FLOW"
        )

    ordered = sorted(items, key=lambda o: o.interval.start if o.interval else o.observed_at)  # type: ignore[arg-type,return-value]
    unit = target_unit or ordered[0].unit
    total = Decimal("0")
    for obs in ordered:
        q = Quantity(obs.value, obs.unit)
        if obs.unit.strip().lower() != unit.strip().lower():
            q = convert_units(q, unit)
        q_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))
        total += q_val

    span = (
        ObservationWindow(start=ordered[0].interval.start, end=ordered[-1].interval.end)
        if ordered[0].interval is not None and ordered[-1].interval is not None
        else None
    )
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=FlowMeasurementType.INTERVAL_QUANTITY,
        value=total,
        unit=unit,
        commodity_kind=ordered[0].commodity_kind,
        direction=ordered[0].direction,
        interval=span,
        gas_day=ordered[0].gas_day,
        facility_id=ordered[0].facility_id,
        location=ordered[0].location,
        meter_id=ordered[0].meter_id,
        is_complete_interval=not anomalies.has_anomalies,
        origin=ObservationOrigin.CALCULATED,
        metadata={
            "aggregated_interval_count": len(ordered),
            "gap_count": len(anomalies.gaps),
            "gap_policy": gpol.value,
        },
    )
