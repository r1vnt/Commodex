"""Physical delivery obligation completion with configurable contractual verification gates."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_observed_event
from ..types import TemporalPoint
from .base import DeliveryActionResult
from .reconciliation import reconcile_delivery
from .types import DeliveryLifecycleStatus, DeliveryMilestoneType, DeliveryObligationState

__all__ = ("complete_delivery",)


def complete_delivery(
    state: DeliveryObligationState,
    *,
    completed_at: TemporalPoint | datetime,
    source_id: str,
    require_tolerance_compliance: bool = True,
    require_quantity_confirmation: bool = False,
    require_quality_confirmation: bool = False,
    require_title_transfer: bool = False,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
) -> DeliveryActionResult:
    """Complete a physical delivery obligation once contractual performance prerequisites are met."""
    recon = reconcile_delivery(state)
    if require_tolerance_compliance and not recon.within_tolerance:
        raise ValueError(
            f"Cannot complete delivery {state.obligation_id!r}: delivered/accepted quantity "
            f"({recon.cumulative_accepted}) is outside tolerance "
            f"(shortfall={recon.shortfall_beyond_tolerance}, excess={recon.excess_beyond_tolerance})"
        )
    if require_quantity_confirmation and not state.quantity_confirmed:
        raise ValueError(f"Delivery {state.obligation_id!r} requires quantity confirmation prior to completion")
    if require_quality_confirmation and not state.quality_confirmed:
        raise ValueError(f"Delivery {state.obligation_id!r} requires quality confirmation prior to completion")
    if require_title_transfer and not state.title_transferred:
        raise ValueError(f"Delivery {state.obligation_id!r} requires title transfer prior to completion")

    updated = replace(
        state,
        status=DeliveryLifecycleStatus.COMPLETED,
        completed_at=completed_at,  # type: ignore[arg-type]
    )
    ev = create_observed_event(
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.DISCHARGE,
        occurred_at=completed_at,
        source_id=_text(source_id, "source_id"),
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        specification_version=state.specification_version,
        payload={
            "obligation_id": state.obligation_id,
            "milestone": DeliveryMilestoneType.DELIVERY_COMPLETION.value,
            "cumulative_accepted": recon.cumulative_accepted,
            "quantity_unit": state.quantity_unit,
        },
    ).to_lifecycle_event()
    return DeliveryActionResult(state=updated, event=ev)
