"""Externally supplied benchmark fixing observation recording (Sections 12.2 & 12.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.settlement.fixing import FixingStatus
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .types import (
    FixingActionResult,
    FixingEventKind,
    FixingId,
    FixingSlotStatus,
    FixingState,
    ObservedFixingRecord,
)

__all__ = (
    "record_fixing",
    "get_received_fixings",
)


def record_fixing(
    state: FixingState,
    *,
    observation_id: str,
    price: Decimal | int,
    received_at: date | datetime | UTCTimestamp,
    source_id: str,
    fixing_id: FixingId | str | None = None,
    fixing_date: date | None = None,
    benchmark_id: str | None = None,
    fixing_status: FixingStatus | str = FixingStatus.FINAL,
    published_at: datetime | UTCTimestamp | None = None,
    publication_date: date | None = None,
    currency: str | None = None,
    price_unit: str | None = None,
    quantity: Decimal | int | None = None,
    volume: Decimal | int | None = None,
    delivery_hours: Decimal | int | None = None,
    auto_accept: bool = False,
    evidence_reference: str | None = None,
    metadata: Mapping[str, object] | None = None,
) -> FixingActionResult:
    """Record an externally supplied benchmark fixing observation for a scheduled slot."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    if state.get_observation(observation_id) is not None:
        raise ValueError(f"Duplicate observation_id {observation_id!r}")

    if fixing_id is not None:
        slot = state.get_slot(fixing_id)
        if slot is None:
            raise KeyError(f"Unknown fixing_id {str(fixing_id)!r}")
    elif fixing_date is not None:
        slot = state.get_slot_by_date(fixing_date)
        if slot is None:
            raise KeyError(f"No scheduled fixing slot matches date {fixing_date.isoformat()!r}")
    else:
        raise ValueError("Either fixing_id or fixing_date must be supplied")

    rec_at = _temporal_point(received_at, "received_at")
    assert rec_at is not None

    eff_benchmark = benchmark_id or slot.substitute_benchmark_id or slot.benchmark_id
    eff_slot_status = FixingSlotStatus.ACCEPTED if auto_accept else FixingSlotStatus.RECEIVED

    prior = state.latest_observation_for_slot(slot.fixing_id)
    supersedes_id: str | None = None
    revision = 1
    if prior is not None and prior.slot_status is FixingSlotStatus.REJECTED:
        supersedes_id = prior.observation_id
        revision = prior.revision + 1
    elif prior is not None:
        raise ValueError(
            f"Fixing slot {str(slot.fixing_id)!r} already has active observation "
            f"{prior.observation_id!r}; use record_correction() to revise it"
        )

    record = ObservedFixingRecord(
        observation_id=observation_id,
        fixing_id=slot.fixing_id,
        instrument_id=state.instrument_id,
        benchmark_id=eff_benchmark,
        fixing_date=fixing_date or slot.fixing_date,
        price=Decimal(price) if isinstance(price, int) else price,
        received_at=rec_at,
        source_id=source_id,
        fixing_status=FixingStatus(fixing_status),
        slot_status=eff_slot_status,
        published_at=published_at,  # type: ignore[arg-type]
        publication_date=publication_date,
        revision=revision,
        supersedes_observation_id=supersedes_id,
        currency=currency or state.currency,
        price_unit=price_unit or state.price_unit,
        quantity=quantity,  # type: ignore[arg-type]
        volume=volume,  # type: ignore[arg-type]
        delivery_hours=delivery_hours,  # type: ignore[arg-type]
        evidence_reference=evidence_reference,
        metadata=metadata or {},
    )

    updated_slots = tuple(
        replace(s, status=eff_slot_status) if s.fixing_id == slot.fixing_id else s
        for s in state.scheduled_fixings
    )
    new_state = replace(
        state,
        scheduled_fixings=updated_slots,
        observations=(*state.observations, record),
    )

    obs = ObservedEvent(
        event_id=f"EVT:OBS_FIX:{record.observation_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.FIXING,
        status=LifecycleEventStatus.CONFIRMED if auto_accept else LifecycleEventStatus.OCCURRED,
        occurred_at=rec_at,
        source_id=record.source_id,
        evidence_reference=evidence_reference,
        payload={
            "fixing_event_kind": FixingEventKind.OBSERVATION_RECEIVED.value,
            "observation_id": record.observation_id,
            "fixing_id": str(record.fixing_id),
            "benchmark_id": record.benchmark_id,
            "fixing_date": record.fixing_date.isoformat(),
            "price": str(record.price),
            "fixing_status": record.fixing_status.value,
            "auto_accepted": auto_accept,
        },
    )
    return FixingActionResult(state=new_state, event=obs.to_lifecycle_event())


def get_received_fixings(state: FixingState) -> tuple[ObservedFixingRecord, ...]:
    """Return all active (non-superseded) received benchmark observations."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    return state.active_observations()
