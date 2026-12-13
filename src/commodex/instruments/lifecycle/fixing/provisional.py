"""Provisional price determination prior to pricing completion (Section 12.2)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.settlement.averaging import AveragingConvention, CustomAggregator
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .price_determination import _aggregate_via_core
from .types import (
    DeterminedPriceRecord,
    FixingActionResult,
    FixingEventKind,
    FixingState,
    PriceDeterminationStatus,
)

__all__ = ("determine_provisional_price",)


def determine_provisional_price(
    state: FixingState,
    *,
    determined_at: date | datetime | UTCTimestamp,
    source_id: str,
    averaging_convention: AveragingConvention | None = None,
    include_unconfirmed_received: bool = False,
    custom_aggregator: CustomAggregator | None = None,
    evidence_reference: str | None = None,
) -> FixingActionResult:
    """Determine a provisional reference price from currently available fixings via Core Conventions.

    Does not finalise pricing or close the pricing window; preserves full
    provisional history for later finalisation and true-up settlement.
    """
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    if state.final_price is not None:
        raise ValueError("Cannot determine a provisional price after price has been finalised")

    at = _temporal_point(determined_at, "determined_at")
    assert at is not None
    src = _text(source_id, "source_id")

    avg_res, avg_obs = _aggregate_via_core(
        state,
        averaging_convention=averaging_convention,
        include_received=include_unconfirmed_received,
        custom_aggregator=custom_aggregator,
    )

    if avg_res is not None:
        price = avg_res.price
        unrounded = avg_res.unrounded_price
        obs_count = avg_res.observation_count
    else:
        price = avg_obs[0].price
        unrounded = avg_obs[0].price
        obs_count = 1

    det = DeterminedPriceRecord(
        price=price,
        unrounded_price=unrounded,
        status=PriceDeterminationStatus.PROVISIONAL,
        benchmark_id=state.benchmark_id,
        determined_at=at,
        observation_count=obs_count,
        source_id=src,
        currency=state.currency,
        price_unit=state.price_unit,
        is_provisional=True,
        averaging_result=avg_res,
        evidence_reference=evidence_reference,
    )
    new_state = replace(state, determined_prices=(*state.determined_prices, det))

    obs = ObservedEvent(
        event_id=f"EVT:PROV_PRICE:{state.instrument_id}:{len(new_state.determined_prices)}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PRICE_DETERMINATION,
        status=LifecycleEventStatus.PARTIALLY_COMPLETED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "fixing_event_kind": FixingEventKind.PRICE_DETERMINED.value,
            "price": str(det.price),
            "benchmark_id": det.benchmark_id,
            "observation_count": det.observation_count,
            "is_provisional": True,
        },
    )
    return FixingActionResult(state=new_state, event=obs.to_lifecycle_event())
