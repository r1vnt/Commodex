"""Settlement quantity basis recording (Section 14)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .types import (
    SettlementActionResult,
    SettlementQuantityReference,
    SettlementState,
)

__all__ = ("record_settlement_quantity",)


def record_settlement_quantity(
    state: SettlementState,
    *,
    quantity: Decimal | int,
    quantity_unit: str,
    recorded_at: date | datetime | UTCTimestamp,
    source_id: str,
    reference_date: date | None = None,
    is_provisional: bool = False,
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Record the recognised settlement quantity basis (provisional or final)."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    at = _temporal_point(recorded_at, "recorded_at")
    assert at is not None

    ref = SettlementQuantityReference(
        quantity=Decimal(quantity) if isinstance(quantity, int) else quantity,
        quantity_unit=quantity_unit,
        reference_date=reference_date,
        is_provisional=is_provisional,
        source_id=source_id,
        evidence_reference=evidence_reference,
    )
    new_state = replace(state, latest_quantity=ref)

    obs = ObservedEvent(
        event_id=f"EVT:SETT_QTY:{state.instrument_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.QUANTITY_RECONCILIATION,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=at,
        source_id=ref.source_id,
        evidence_reference=evidence_reference,
        payload={
            "quantity": str(ref.quantity),
            "quantity_unit": ref.quantity_unit,
            "is_provisional": is_provisional,
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event())
