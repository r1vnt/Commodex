"""Meter reset and counter rollover handling for cumulative totalisers (Section 17.2)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from .types import CumulativeMeterReading, MeterResetEvent

__all__ = (
    "MeterResetEvent",
    "record_meter_reset",
    "compute_reading_delta_with_reset",
)


def record_meter_reset(
    meter_id: str,
    *,
    reset_at: datetime,
    pre_reset_reading: Decimal | int | str,
    post_reset_reading: Decimal | int | str = Decimal("0"),
    unit: str,
    is_counter_rollover: bool = False,
    rollover_limit: Decimal | int | str | None = None,
    reason: str = "",
) -> MeterResetEvent:
    """Create an immutable :class:`MeterResetEvent` for a manual reset or counter rollover."""
    return MeterResetEvent(
        meter_id=meter_id,
        reset_at=reset_at,
        pre_reset_reading=pre_reset_reading,  # type: ignore[arg-type]
        post_reset_reading=post_reset_reading,  # type: ignore[arg-type]
        unit=unit,
        is_counter_rollover=is_counter_rollover,
        rollover_limit=rollover_limit,  # type: ignore[arg-type]
        reason=reason,
    )


def compute_reading_delta_with_reset(
    previous: CumulativeMeterReading,
    current: CumulativeMeterReading,
    *,
    reset_event: MeterResetEvent | None = None,
) -> Decimal:
    """Compute exact throughput between two cumulative meter readings, handling rollovers and resets.

    - Normal monotonic advance: ``current - previous``
    - Explicit ``reset_event``: ``(pre_reset - previous) + (current - post_reset)``
    - Counter rollover (``current < previous`` with ``rollover_limit``): ``(rollover_limit - previous) + current``
    - Unexplained downward reading without reset event or rollover limit raises ``ValueError``.
    """
    if not isinstance(previous, CumulativeMeterReading) or not isinstance(current, CumulativeMeterReading):
        raise TypeError("previous and current must be CumulativeMeterReading instances")
    if previous.meter_id != current.meter_id:
        raise ValueError(f"Meter ID mismatch ({previous.meter_id!r} vs {current.meter_id!r})")
    if previous.unit.lower() != current.unit.lower():
        raise ValueError(f"Meter unit mismatch ({previous.unit!r} vs {current.unit!r})")
    if current.reading_at <= previous.reading_at:
        raise ValueError("current.reading_at must be strictly after previous.reading_at")

    if reset_event is not None:
        if not isinstance(reset_event, MeterResetEvent):
            raise TypeError("reset_event must be a MeterResetEvent")
        if reset_event.meter_id != previous.meter_id:
            raise ValueError("reset_event.meter_id does not match meter readings")
        if not (previous.reading_at <= reset_event.reset_at <= current.reading_at):
            raise ValueError("reset_event.reset_at must lie between previous and current reading timestamps")
        if reset_event.pre_reset_reading < previous.reading_value:
            raise ValueError("pre_reset_reading cannot be less than previous reading_value")
        if current.reading_value < reset_event.post_reset_reading:
            raise ValueError("current reading_value cannot be less than post_reset_reading")
        return (reset_event.pre_reset_reading - previous.reading_value) + (
            current.reading_value - reset_event.post_reset_reading
        )

    if current.reading_value >= previous.reading_value:
        return current.reading_value - previous.reading_value

    limit = current.rollover_limit or previous.rollover_limit
    if limit is not None:
        return (limit - previous.reading_value) + current.reading_value

    raise ValueError(
        f"Cumulative meter {previous.meter_id!r} decreased from {previous.reading_value} to "
        f"{current.reading_value} without a MeterResetEvent or rollover_limit"
    )
