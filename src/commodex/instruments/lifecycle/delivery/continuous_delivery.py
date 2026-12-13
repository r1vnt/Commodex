"""Continuous commodity flow delivery (power, natural gas, pipeline flows).

Delegates delivery-hour (DST-aware) and delivery-day counting to Core
Conventions day-count / Calendar delivery periods rather than reimplementing
calendar or DST math.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import DateRange, DeliveryPeriod, UTCTimestamp
from ....core.conventions.day_count import count_delivery_days, count_delivery_hours
from ....core.conventions.delivery import PhysicalDeliveryMechanism
from ..types import TemporalPoint
from .base import DeliveryActionResult
from .partial_delivery import record_partial_delivery
from .types import (
    DeliveryId,
    DeliveryLifecycleStatus,
    DeliveryObligationState,
    DeliveryRecord,
)

__all__ = (
    "ContinuousFlowSummary",
    "calculate_scheduled_flow_quantity",
    "record_continuous_flow",
)


@dataclass(frozen=True, slots=True)
class ContinuousFlowSummary:
    """Expected continuous flow quantity computed via Core Calendar/day_count."""

    period: DeliveryPeriod
    units_counted: Decimal
    basis: str
    rate: Decimal
    total_quantity: Decimal
    quantity_unit: str


def calculate_scheduled_flow_quantity(
    period: DeliveryPeriod,
    *,
    rate: Decimal | int,
    basis: str = "hours",
    quantity_unit: str = "MWh",
) -> ContinuousFlowSummary:
    """Compute continuous flow quantity (DST-aware hours for power; gas days for gas) via Core."""
    if not isinstance(period, DeliveryPeriod):
        raise TypeError("period must be a Core Calendar DeliveryPeriod")
    dec_rate = Decimal(rate) if isinstance(rate, int) else rate
    if not isinstance(dec_rate, Decimal) or not dec_rate.is_finite() or dec_rate <= 0:
        raise ValueError("rate must be a positive finite Decimal")
    b = basis.strip().lower()
    if b == "hours":
        counted = count_delivery_hours(period)
    elif b == "days":
        counted = Decimal(count_delivery_days(period))
    else:
        raise ValueError(f"Unsupported continuous flow basis {basis!r}; use 'hours' or 'days'")
    return ContinuousFlowSummary(
        period=period,
        units_counted=counted,
        basis=b,
        rate=dec_rate,
        total_quantity=counted * dec_rate,
        quantity_unit=quantity_unit,
    )


def record_continuous_flow(
    state: DeliveryObligationState,
    *,
    delivery_id: DeliveryId | str,
    period: DeliveryPeriod | DateRange,
    metered_quantity: Decimal | int,
    quantity_unit: str,
    delivery_location: str,
    recorded_at: TemporalPoint | datetime,
    source_id: str,
    mechanism: PhysicalDeliveryMechanism = PhysicalDeliveryMechanism.GRID_DELIVERY,
    accepted: bool = True,
    published_at: datetime | UTCTimestamp | None = None,
) -> DeliveryActionResult:
    """Record metered continuous delivery flow for a delivery interval (power/gas/pipeline)."""
    qty = Decimal(metered_quantity) if isinstance(metered_quantity, int) else metered_quantity
    rec = DeliveryRecord(
        delivery_id=DeliveryId(delivery_id),
        instrument_id=state.instrument_id,
        quantity=qty,
        quantity_unit=quantity_unit,
        delivered_at=recorded_at,  # type: ignore[arg-type]
        delivery_location=delivery_location,
        mechanism=mechanism,
        delivery_period=period,
        accepted_quantity=qty if accepted else None,
        status=DeliveryLifecycleStatus.ACCEPTED if accepted else DeliveryLifecycleStatus.PENDING_CONFIRMATION,
        source_id=source_id,
        published_at=published_at,  # type: ignore[arg-type]
        payload={"delivery_mode": "continuous"},
    )
    return record_partial_delivery(state, rec, allow_partial=True)
