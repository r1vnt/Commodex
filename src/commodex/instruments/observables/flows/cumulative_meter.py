"""Cumulative meter totaliser readings and interval throughput derivation (Section 17.1 & 17.2)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin
from ..types import ObservationWindow
from .meter_resets import compute_reading_delta_with_reset
from .types import (
    CumulativeMeterReading,
    FlowCommodityKind,
    FlowDirection,
    FlowMeasurementType,
    FlowObservation,
    MeterResetEvent,
)

__all__ = (
    "CumulativeMeterReading",
    "create_cumulative_meter_reading",
    "derive_interval_flows_from_meter_readings",
)


def create_cumulative_meter_reading(
    meter_id: str,
    *,
    reading_at: datetime,
    reading_value: Decimal | int | str,
    unit: str,
    rollover_limit: Decimal | int | str | None = None,
    source_reference: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> CumulativeMeterReading:
    """Create an immutable :class:`CumulativeMeterReading`."""
    return CumulativeMeterReading(
        meter_id=meter_id,
        reading_at=reading_at,
        reading_value=reading_value,  # type: ignore[arg-type]
        unit=unit,
        rollover_limit=rollover_limit,  # type: ignore[arg-type]
        source_reference=source_reference,
        metadata=metadata if metadata is not None else {},
    )


def derive_interval_flows_from_meter_readings(
    readings: Sequence[CumulativeMeterReading],
    *,
    flow_id_prefix: str,
    reset_events: Sequence[MeterResetEvent] = (),
    commodity_kind: FlowCommodityKind | str = FlowCommodityKind.CUSTOM,
    direction: FlowDirection | str = FlowDirection.DELIVERY,
    facility_id: str | None = None,
    location: str | None = None,
) -> tuple[FlowObservation, ...]:
    """Derive consecutive ``INTERVAL_QUANTITY`` flow observations from chronological cumulative meter readings."""
    ordered = sorted(readings, key=lambda r: r.reading_at)
    if len(ordered) < 2:
        return ()

    results: list[FlowObservation] = []
    for idx in range(len(ordered) - 1):
        prev_r, curr_r = ordered[idx], ordered[idx + 1]
        matching_resets = [
            ev
            for ev in reset_events
            if ev.meter_id == prev_r.meter_id and prev_r.reading_at <= ev.reset_at <= curr_r.reading_at
        ]
        if len(matching_resets) > 1:
            raise ValueError(
                f"Multiple meter reset events between {prev_r.reading_at} and {curr_r.reading_at}; "
                "supply intermediate readings around each reset"
            )
        ev = matching_resets[0] if matching_resets else None
        delta = compute_reading_delta_with_reset(prev_r, curr_r, reset_event=ev)
        results.append(
            FlowObservation(
                flow_id=f"{flow_id_prefix}.{idx}",
                measurement_type=FlowMeasurementType.INTERVAL_QUANTITY,
                value=delta,
                unit=curr_r.unit,
                commodity_kind=commodity_kind,
                direction=direction,
                interval=ObservationWindow(start=prev_r.reading_at, end=curr_r.reading_at),
                facility_id=facility_id,
                location=location,
                meter_id=curr_r.meter_id,
                origin=ObservationOrigin.CALCULATED,
                metadata={
                    "previous_reading": str(prev_r.reading_value),
                    "current_reading": str(curr_r.reading_value),
                    "reset_or_rollover_applied": ev is not None or curr_r.reading_value < prev_r.reading_value,
                },
            )
        )
    return tuple(results)
