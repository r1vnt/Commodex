"""Final settlement reference price confirmation (Sections 12.2 & 12.3)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.settlement.averaging import AveragingConvention, CustomAggregator
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .price_determination import determine_price
from .scheduled_fixing import is_pricing_complete
from .types import (
    FixingActionResult,
    FixingEventKind,
    FixingState,
    PriceDeterminationStatus,
)

__all__ = (
    "finalise_price",
    "is_price_finalised",
)


def is_price_finalised(state: FixingState) -> bool:
    """Return True if the settlement reference price has been formally finalised."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    return (
        state.final_price is not None
        and state.final_price.status is PriceDeterminationStatus.FINALISED
        and not state.final_price.is_provisional
    )


def finalise_price(
    state: FixingState,
    *,
    finalised_at: date | datetime | UTCTimestamp,
    source_id: str,
    averaging_convention: AveragingConvention | None = None,
    custom_aggregator: CustomAggregator | None = None,
    evidence_reference: str | None = None,
) -> FixingActionResult:
    """Confirm and lock the final settlement reference price once pricing is complete."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    if not is_pricing_complete(state):
        raise ValueError("Cannot finalise price while pricing is incomplete")

    at = _temporal_point(finalised_at, "finalised_at")
    assert at is not None
    src = _text(source_id, "source_id")

    working = state
    latest = working.latest_determined_price()
    if latest is None or latest.is_provisional:
        working = determine_price(
            working,
            determined_at=at,
            source_id=src,
            averaging_convention=averaging_convention,
            require_complete=True,
            custom_aggregator=custom_aggregator,
            evidence_reference=evidence_reference,
        ).state
        latest = working.latest_determined_price()

    assert latest is not None
    final_rec = replace(
        latest,
        status=PriceDeterminationStatus.FINALISED,
        determined_at=at,
        is_provisional=False,
        source_id=src,
        evidence_reference=evidence_reference or latest.evidence_reference,
    )
    new_state = replace(
        working,
        window_open=False,
        window_closed=True,
        final_price=final_rec,
    )

    obs = ObservedEvent(
        event_id=f"EVT:FINAL_PRICE:{state.instrument_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PRICE_DETERMINATION,
        status=LifecycleEventStatus.COMPLETED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "fixing_event_kind": FixingEventKind.FINAL_PRICE_CONFIRMED.value,
            "price": str(final_rec.price),
            "unrounded_price": str(final_rec.unrounded_price)
            if final_rec.unrounded_price is not None
            else None,
            "benchmark_id": final_rec.benchmark_id,
            "observation_count": final_rec.observation_count,
            "currency": final_rec.currency,
            "price_unit": final_rec.price_unit,
        },
    )
    return FixingActionResult(state=new_state, event=obs.to_lifecycle_event())
