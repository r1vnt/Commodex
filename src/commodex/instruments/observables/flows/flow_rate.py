"""Instantaneous and interval-average flow rate constructors and DST-aware integration (Section 17.1 & 17.2)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from ....core.calendar.durations import elapsed_hours, elapsed_seconds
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
    "create_instantaneous_flow_rate",
    "create_interval_average_flow_rate",
    "integrate_interval_rates",
)

_POWER_RATE_TO_ENERGY_PER_HOUR: dict[str, str] = {
    "w": "Wh",
    "kw": "kWh",
    "mw": "MWh",
    "gw": "GWh",
}


def create_instantaneous_flow_rate(
    flow_id: str,
    *,
    value: Decimal | int | str,
    unit: str,
    observed_at: datetime,
    commodity_kind: FlowCommodityKind | str = FlowCommodityKind.CUSTOM,
    **kwargs: Any,
) -> FlowObservation:
    """Create an instantaneous flow-rate observation at a specific timestamp (distinct from interval quantity)."""
    kwargs.pop("measurement_type", None)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=FlowMeasurementType.INSTANTANEOUS_RATE,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=commodity_kind,
        observed_at=observed_at,
        **kwargs,
    )


def create_interval_average_flow_rate(
    flow_id: str,
    *,
    value: Decimal | int | str,
    unit: str,
    interval: ObservationWindow,
    commodity_kind: FlowCommodityKind | str = FlowCommodityKind.CUSTOM,
    **kwargs: Any,
) -> FlowObservation:
    """Create an interval-average flow-rate observation over an explicit UTC/aware :class:`ObservationWindow`."""
    if not isinstance(interval, ObservationWindow):
        raise TypeError("interval must be an ObservationWindow")
    kwargs.pop("measurement_type", None)
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=FlowMeasurementType.INTERVAL_AVERAGE_RATE,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        commodity_kind=commodity_kind,
        interval=interval,
        **kwargs,
    )


def _integrate_single_rate(
    obs: FlowObservation,
    *,
    rate_time_unit: str = "hour",
    output_unit: str | None = None,
) -> tuple[Decimal, str]:
    """Compute exact ``R_i * Delta_t_i`` using Core Calendar DST-aware elapsed duration and Core Units."""
    if obs.interval is None:
        raise ValueError(f"Interval-average rate {obs.flow_id!r} requires an ObservationWindow interval")

    tu = rate_time_unit.strip().lower()
    if tu in {"h", "hr", "hour", "hours"}:
        dt = elapsed_hours(obs.interval.start, obs.interval.end, as_decimal=True)
    elif tu in {"s", "sec", "second", "seconds"}:
        dt = elapsed_seconds(obs.interval.start, obs.interval.end, as_decimal=True)
    elif tu in {"d", "day", "days"}:
        dt = elapsed_hours(obs.interval.start, obs.interval.end, as_decimal=True) / Decimal("24")
    else:
        raise ValueError(f"Unsupported rate_time_unit {rate_time_unit!r}; use 'hour', 'second', or 'day'")

    assert isinstance(dt, Decimal)
    raw_qty = obs.value * dt
    norm_u = obs.unit.strip().lower()
    if norm_u in _POWER_RATE_TO_ENERGY_PER_HOUR and tu in {"h", "hr", "hour", "hours"}:
        natural_unit = _POWER_RATE_TO_ENERGY_PER_HOUR[norm_u]
    elif "/" in obs.unit:
        natural_unit = obs.unit.split("/", 1)[0].strip()
    else:
        natural_unit = output_unit or obs.unit

    if output_unit is not None and output_unit.strip().lower() != natural_unit.strip().lower():
        converted = convert_units(Quantity(raw_qty, natural_unit), output_unit)
        cval = converted.magnitude if isinstance(converted.magnitude, Decimal) else Decimal(str(converted.magnitude))
        return cval, f"{converted.units:~}" or str(converted.units)
    return raw_qty, natural_unit


def integrate_interval_rates(
    rates: Sequence[FlowObservation],
    *,
    flow_id: str,
    rate_time_unit: str = "hour",
    output_unit: str | None = None,
    gap_policy: GapTreatmentPolicy | str = GapTreatmentPolicy.PROHIBIT_ZERO_ASSUMPTION,
    allow_incomplete_intervals: bool = False,
) -> FlowObservation:
    """Integrate interval-average flow rates ``Q = sum_i R_i * Delta_t_i`` via Core Calendar & Core Units.

    Refuses integrating ``INSTANTANEOUS_RATE`` or already-integrated ``INTERVAL_QUANTITY`` observations,
    rejects duplicate/overlapping intervals, and NEVER treats measurement gaps as zero flow unless
    ``gap_policy=GapTreatmentPolicy.AUTHORISED_ZERO_FLOW`` is explicitly specified.
    """
    from .validation import detect_interval_anomalies

    items = tuple(rates)
    if not items:
        raise ValueError("rates cannot be empty")
    for obs in items:
        if not isinstance(obs, FlowObservation):
            raise TypeError("rates must contain FlowObservation instances")
        if obs.measurement_type is not FlowMeasurementType.INTERVAL_AVERAGE_RATE:
            raise ValueError(
                f"integrate_interval_rates requires INTERVAL_AVERAGE_RATE observations "
                f"(got {obs.measurement_type.value!r} on {obs.flow_id!r}); rates and quantities are dimensionally distinct"
            )

    anomalies = detect_interval_anomalies(items)
    if anomalies.duplicate_intervals:
        raise ValueError(f"Duplicate intervals detected in flow rate series: {len(anomalies.duplicate_intervals)}")
    if anomalies.overlapping_pairs:
        raise ValueError(f"Overlapping intervals detected in flow rate series: {len(anomalies.overlapping_pairs)}")
    if anomalies.incomplete_indices and not allow_incomplete_intervals:
        raise ValueError(f"Incomplete intervals detected at indices {anomalies.incomplete_indices}")

    gpol = GapTreatmentPolicy(str(gap_policy).strip().lower())
    if anomalies.gaps and gpol is GapTreatmentPolicy.PROHIBIT_ZERO_ASSUMPTION:
        raise ValueError(
            f"Detected {len(anomalies.gaps)} measurement gap(s) in flow rate series; "
            "never treating gaps as zero flow without explicit GapTreatmentPolicy.AUTHORISED_ZERO_FLOW"
        )

    ordered = sorted(items, key=lambda o: o.interval.start)  # type: ignore[union-attr]
    total = Decimal("0")
    resolved_unit: str | None = output_unit
    for obs in ordered:
        q_val, q_unit = _integrate_single_rate(obs, rate_time_unit=rate_time_unit, output_unit=resolved_unit)
        if resolved_unit is None:
            resolved_unit = q_unit
        total += q_val

    assert resolved_unit is not None
    span = ObservationWindow(
        start=ordered[0].interval.start,  # type: ignore[union-attr]
        end=ordered[-1].interval.end,  # type: ignore[union-attr]
    )
    return FlowObservation(
        flow_id=flow_id,
        measurement_type=FlowMeasurementType.INTERVAL_QUANTITY,
        value=total,
        unit=resolved_unit,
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
            "integrated_interval_count": len(ordered),
            "gap_count": len(anomalies.gaps),
            "gap_policy": gpol.value,
        },
    )
