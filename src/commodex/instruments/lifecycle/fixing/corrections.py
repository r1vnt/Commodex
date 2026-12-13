"""Benchmark fixing corrections and immutable revision chains (Sections 12.2 & 12.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.settlement.fixing import FixingStatus
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .types import (
    FixingActionResult,
    FixingEventKind,
    FixingSlotStatus,
    FixingState,
    ObservedFixingRecord,
)

__all__ = (
    "record_correction",
    "get_fixing_correction_chain",
)


def record_correction(
    state: FixingState,
    *,
    observation_id: str,
    supersedes_observation_id: str,
    corrected_price: Decimal | int,
    corrected_at: date | datetime | UTCTimestamp,
    reason: str,
    source_id: str,
    published_at: datetime | UTCTimestamp | None = None,
    publication_date: date | None = None,
    days_since_publication: int | None = None,
    auto_accept: bool = True,
    evidence_reference: str | None = None,
    metadata: Mapping[str, object] | None = None,
) -> FixingActionResult:
    """Record a benchmark fixing correction while preserving the original observation immutably.

    Evaluates ``state.correction_policy`` when present and ``days_since_publication``
    is supplied, rejecting ineligible revisions outside the contractual window or
    below the materiality threshold.
    """
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    if state.get_observation(observation_id) is not None:
        raise ValueError(f"Duplicate observation_id {observation_id!r}")

    prior = state.get_observation(supersedes_observation_id)
    if prior is None:
        raise KeyError(f"Unknown supersedes_observation_id {supersedes_observation_id!r}")
    if prior.slot_status is FixingSlotStatus.CORRECTED:
        raise ValueError(
            f"Observation {supersedes_observation_id!r} has already been superseded by a newer correction"
        )

    at = _temporal_point(corrected_at, "corrected_at")
    assert at is not None
    why = _text(reason, "reason")
    src = _text(source_id, "source_id")
    new_price = Decimal(corrected_price) if isinstance(corrected_price, int) else corrected_price
    delta = new_price - prior.price

    if state.correction_policy is not None and days_since_publication is not None:
        if not state.correction_policy.should_apply_correction(
            days_since_publication=days_since_publication,
            price_delta=delta,
        ):
            raise ValueError(
                f"Correction for {supersedes_observation_id!r} is not eligible under "
                f"BenchmarkCorrectionPolicy (treatment={state.correction_policy.treatment.value!r}, "
                f"days_since_publication={days_since_publication}, delta={delta})"
            )

    new_slot_status = FixingSlotStatus.ACCEPTED if auto_accept else FixingSlotStatus.RECEIVED
    corrected_rec = ObservedFixingRecord(
        observation_id=observation_id,
        fixing_id=prior.fixing_id,
        instrument_id=state.instrument_id,
        benchmark_id=prior.benchmark_id,
        fixing_date=prior.fixing_date,
        price=new_price,
        received_at=at,
        source_id=src,
        fixing_status=FixingStatus.CORRECTED,
        slot_status=new_slot_status,
        published_at=published_at,  # type: ignore[arg-type]
        publication_date=publication_date,
        revision=prior.revision + 1,
        supersedes_observation_id=prior.observation_id,
        currency=prior.currency,
        price_unit=prior.price_unit,
        quantity=prior.quantity,
        volume=prior.volume,
        delivery_hours=prior.delivery_hours,
        evidence_reference=evidence_reference,
        metadata={**(metadata or {}), "correction_reason": why},
    )

    updated_obs = tuple(
        replace(o, slot_status=FixingSlotStatus.CORRECTED)
        if o.observation_id == prior.observation_id
        else o
        for o in state.observations
    ) + (corrected_rec,)

    updated_slots = tuple(
        replace(s, status=new_slot_status) if s.fixing_id == prior.fixing_id else s
        for s in state.scheduled_fixings
    )

    new_state = replace(
        state,
        scheduled_fixings=updated_slots,
        observations=updated_obs,
    )

    obs = ObservedEvent(
        event_id=f"EVT:FIX_CORR:{corrected_rec.observation_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.FIXING_CORRECTION,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "fixing_event_kind": FixingEventKind.FIXING_CORRECTION.value,
            "observation_id": corrected_rec.observation_id,
            "supersedes_observation_id": prior.observation_id,
            "fixing_id": str(prior.fixing_id),
            "prior_price": str(prior.price),
            "corrected_price": str(new_price),
            "price_delta": str(delta),
            "revision": corrected_rec.revision,
            "reason": why,
        },
    )
    return FixingActionResult(state=new_state, event=obs.to_lifecycle_event())


def get_fixing_correction_chain(
    state: FixingState,
    observation_id: str,
) -> tuple[ObservedFixingRecord, ...]:
    """Return the chronological revision chain ending at ``observation_id``."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    current = state.get_observation(observation_id)
    if current is None:
        raise KeyError(f"Unknown observation_id {observation_id!r}")

    chain: list[ObservedFixingRecord] = []
    seen: set[str] = set()
    while current is not None:
        if current.observation_id in seen:
            raise ValueError(
                f"Cycle detected in fixing correction chain at {current.observation_id!r}"
            )
        seen.add(current.observation_id)
        chain.append(current)
        if current.supersedes_observation_id is None:
            break
        current = state.get_observation(current.supersedes_observation_id)
    chain.reverse()
    return tuple(chain)
