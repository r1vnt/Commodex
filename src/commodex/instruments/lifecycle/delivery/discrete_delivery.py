"""Discrete physical commodity delivery (cargoes, lots, vessels, trucks, railcars)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.delivery import PhysicalDeliveryMechanism
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import LifecycleEvent, TemporalPoint
from .base import DeliveryActionResult
from .partial_delivery import record_partial_delivery
from .types import (
    DeliveryId,
    DeliveryLifecycleStatus,
    DeliveryMilestoneType,
    DeliveryObligationState,
    DeliveryRecord,
)

__all__ = (
    "CARGO_MILESTONES",
    "record_cargo_milestone",
    "record_discrete_delivery",
)

CARGO_MILESTONES: frozenset[DeliveryMilestoneType] = frozenset(
    {
        DeliveryMilestoneType.LOADING_COMMENCEMENT,
        DeliveryMilestoneType.LOADING_COMPLETION,
        DeliveryMilestoneType.DISCHARGE_COMMENCEMENT,
        DeliveryMilestoneType.DISCHARGE_COMPLETION,
    }
)


def record_cargo_milestone(
    state: DeliveryObligationState,
    *,
    milestone: DeliveryMilestoneType,
    occurred_at: TemporalPoint | datetime,
    location: str,
    source_id: str,
    vessel_or_carrier: str | None = None,
    document_references: tuple[str, ...] = (),
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> LifecycleEvent:
    """Record a physical loading or discharge milestone (commencement/completion)."""
    ms = DeliveryMilestoneType(milestone)
    if ms not in CARGO_MILESTONES:
        raise ValueError(f"Expected a loading/discharge cargo milestone, got {ms.value!r}")
    ev_type = (
        LifecycleEventType.DELIVERY_START
        if ms in {DeliveryMilestoneType.LOADING_COMMENCEMENT, DeliveryMilestoneType.DISCHARGE_COMMENCEMENT}
        else LifecycleEventType.DELIVERY_END
    )
    return create_observed_event(
        instrument_id=state.instrument_id,
        event_type=ev_type,
        occurred_at=occurred_at,
        source_id=_text(source_id, "source_id"),
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "milestone": ms.value,
            "location": _text(location, "location"),
            "vessel_or_carrier": vessel_or_carrier,
            "document_references": document_references,
        },
    ).to_lifecycle_event()


def record_discrete_delivery(
    state: DeliveryObligationState,
    *,
    delivery_id: DeliveryId | str,
    quantity: Decimal | int,
    quantity_unit: str,
    delivered_at: TemporalPoint | datetime,
    delivery_location: str,
    source_id: str,
    mechanism: PhysicalDeliveryMechanism = PhysicalDeliveryMechanism.VESSEL_LOADING,
    grade_id: str | None = None,
    accepted_quantity: Decimal | int | None = None,
    document_references: tuple[str, ...] = (),
    allow_partial: bool = True,
) -> DeliveryActionResult:
    """Record a discrete shipment/cargo delivery onto ``state``."""
    qty = Decimal(quantity) if isinstance(quantity, int) else quantity
    acc = (Decimal(accepted_quantity) if isinstance(accepted_quantity, int) else accepted_quantity)
    rec = DeliveryRecord(
        delivery_id=DeliveryId(delivery_id),
        instrument_id=state.instrument_id,
        quantity=qty,
        quantity_unit=quantity_unit,
        delivered_at=delivered_at,  # type: ignore[arg-type]
        delivery_location=delivery_location,
        mechanism=mechanism,
        grade_id=grade_id,
        accepted_quantity=acc,
        status=(
            DeliveryLifecycleStatus.ACCEPTED
            if acc is not None and acc == qty
            else (DeliveryLifecycleStatus.PARTIALLY_ACCEPTED if acc is not None else DeliveryLifecycleStatus.PENDING_CONFIRMATION)
        ),
        document_references=document_references,
        source_id=source_id,
        payload={"delivery_mode": "discrete"},
    )
    return record_partial_delivery(state, rec, allow_partial=allow_partial)
