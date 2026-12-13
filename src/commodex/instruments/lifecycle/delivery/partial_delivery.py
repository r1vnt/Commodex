"""Partial delivery tracking, excess/shortfall detection, and immutable delivery corrections (Section 10.4)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from .base import DeliveryActionResult, compute_delivery_progress
from .types import (
    DeliveryId,
    DeliveryLifecycleStatus,
    DeliveryMilestoneType,
    DeliveryObligationState,
    DeliveryRecord,
    convert_delivery_quantity,
)

__all__ = (
    "record_partial_delivery",
    "correct_delivery_record",
)


def record_partial_delivery(
    state: DeliveryObligationState,
    record: DeliveryRecord,
    *,
    allow_partial: bool = True,
) -> DeliveryActionResult:
    """Record a partial or full delivery onto ``state`` using Core Units & tolerance evaluation."""
    if not isinstance(state, DeliveryObligationState):
        raise TypeError("state must be a DeliveryObligationState")
    if not isinstance(record, DeliveryRecord):
        raise TypeError("record must be a DeliveryRecord")
    if record.instrument_id != state.instrument_id:
        raise ValueError(
            f"DeliveryRecord targets {record.instrument_id!r}, expected {state.instrument_id!r}"
        )
    if any(r.delivery_id == record.delivery_id for r in state.records):
        raise ValueError(f"Duplicate delivery_id {record.delivery_id!r}")

    # Validate unit compatibility via Core Units immediately
    converted_qty = convert_delivery_quantity(record.quantity, record.quantity_unit, state.quantity_unit)
    if not allow_partial and converted_qty < state.contracted_quantity:
        if state.tolerance is None:
            raise ValueError(
                f"Partial delivery prohibited: delivered {converted_qty} {state.quantity_unit} "
                f"< contracted {state.contracted_quantity} {state.quantity_unit}"
            )

    locations = state.delivery_locations
    if record.delivery_location not in locations:
        locations = (*locations, record.delivery_location)
    periods = state.delivery_periods
    if record.delivery_period is not None and record.delivery_period not in periods:
        periods = (*periods, record.delivery_period)

    tentative = replace(
        state,
        records=(*state.records, record),
        delivery_locations=locations,
        delivery_periods=periods,
    )
    progress = compute_delivery_progress(tentative)
    updated = replace(tentative, status=progress.derived_status)

    ev = create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PARTIAL_DELIVERY,
        occurred_at=record.delivered_at,
        source_id=record.source_id or "delivery_ops",
        status=LifecycleEventStatus.OCCURRED,
        published_at=record.published_at,
        recorded_at=record.recorded_at,
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "delivery_id": str(record.delivery_id),
            "milestone": DeliveryMilestoneType.PARTIAL_DELIVERY.value,
            "delivered_quantity": converted_qty,
            "quantity_unit": state.quantity_unit,
            "cumulative_accepted": progress.cumulative_accepted,
            "outstanding_quantity": progress.outstanding_quantity,
            "delivered_percent": progress.delivered_percent,
            "delivery_status": updated.status.value,
        },
    ).to_lifecycle_event()
    return DeliveryActionResult(state=updated, event=ev)


def correct_delivery_record(
    state: DeliveryObligationState,
    *,
    original_delivery_id: DeliveryId | str,
    replacement: DeliveryRecord,
    reason: str,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> DeliveryActionResult:
    """Immutably supersede a prior :class:`DeliveryRecord` with a corrected record."""
    orig_id = DeliveryId(original_delivery_id)
    if not any(r.delivery_id == orig_id for r in state.records):
        raise KeyError(f"Delivery record {orig_id!r} not found")
    if replacement.delivery_id == orig_id:
        raise ValueError("Replacement delivery record must have a distinct delivery_id")
    cleaned_reason = _text(reason, "reason")

    linked = replace(
        replacement,
        supersedes_delivery_id=orig_id,
        published_at=published_at if published_at is not None else replacement.published_at,
        recorded_at=recorded_at if recorded_at is not None else replacement.recorded_at,
        payload={**dict(replacement.payload), "correction_reason": cleaned_reason},
    )
    tentative = replace(state, records=(*state.records, linked))
    progress = compute_delivery_progress(tentative)
    updated = replace(tentative, status=progress.derived_status)

    ev = create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.CORRECTION,
        occurred_at=linked.delivered_at,
        source_id=linked.source_id or "delivery_ops",
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "superseded_delivery_id": str(orig_id),
            "replacement_delivery_id": str(linked.delivery_id),
            "reason": cleaned_reason,
        },
    ).to_lifecycle_event()
    return DeliveryActionResult(state=updated, event=ev)
