"""Contractual price determination delegating aggregation to Core Conventions (Section 12.2)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.settlement.averaging import (
    AveragingConvention,
    AveragingMethod,
    AveragingObservation,
    AveragingResult,
    CustomAggregator,
    calculate_settlement_average,
)
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .scheduled_fixing import is_pricing_complete
from .types import (
    DeterminedPriceRecord,
    FixingActionResult,
    FixingEventKind,
    FixingSlotStatus,
    FixingState,
    PriceDeterminationStatus,
)

__all__ = ("determine_price",)


def _aggregate_via_core(
    state: FixingState,
    *,
    averaging_convention: AveragingConvention | None,
    include_received: bool,
    custom_aggregator: CustomAggregator | None,
) -> tuple[AveragingResult | None, list[AveragingObservation]]:
    eligible_statuses = (
        {FixingSlotStatus.ACCEPTED, FixingSlotStatus.RECEIVED}
        if include_received
        else {FixingSlotStatus.ACCEPTED}
    )
    active = [
        o for o in state.active_observations() if o.slot_status in eligible_statuses
    ]
    if not active:
        raise ValueError("No eligible fixing observations are available for price determination")

    avg_obs = [
        AveragingObservation(
            price=o.price,
            observation_date=o.fixing_date,
            quantity=o.quantity,
            volume=o.volume,
            delivery_hours=o.delivery_hours,
            eligible=True,
            source=o.source_id,
        )
        for o in active
    ]

    conv = averaging_convention or state.averaging_convention
    if conv is None:
        if len(avg_obs) == 1:
            return None, avg_obs
        conv = AveragingConvention(
            method=AveragingMethod.ARITHMETIC_MEAN,
            benchmark_id=state.benchmark_id,
            currency=state.currency,
            price_unit=state.price_unit,
        )

    result = calculate_settlement_average(
        conv,
        avg_obs,
        custom_aggregator=custom_aggregator,
    )
    return result, avg_obs


def determine_price(
    state: FixingState,
    *,
    determined_at: date | datetime | UTCTimestamp,
    source_id: str,
    averaging_convention: AveragingConvention | None = None,
    require_complete: bool = True,
    custom_aggregator: CustomAggregator | None = None,
    evidence_reference: str | None = None,
) -> FixingActionResult:
    """Resolve the contractual settlement reference price by delegating to Core Conventions.

    Does not re-implement benchmark pricing or averaging inside Lifecycle.
    """
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    if require_complete and not is_pricing_complete(state):
        raise ValueError(
            "Pricing is not complete; use determine_provisional_price() or record remaining fixings first"
        )

    at = _temporal_point(determined_at, "determined_at")
    assert at is not None
    src = _text(source_id, "source_id")

    avg_res, avg_obs = _aggregate_via_core(
        state,
        averaging_convention=averaging_convention,
        include_received=False,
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
        status=PriceDeterminationStatus.DETERMINED,
        benchmark_id=state.benchmark_id,
        determined_at=at,
        observation_count=obs_count,
        source_id=src,
        currency=state.currency,
        price_unit=state.price_unit,
        is_provisional=False,
        averaging_result=avg_res,
        evidence_reference=evidence_reference,
    )
    new_state = replace(state, determined_prices=(*state.determined_prices, det))

    obs = ObservedEvent(
        event_id=f"EVT:PRICE_DET:{state.instrument_id}:{len(new_state.determined_prices)}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PRICE_DETERMINATION,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "fixing_event_kind": FixingEventKind.PRICE_DETERMINED.value,
            "price": str(det.price),
            "unrounded_price": str(det.unrounded_price) if det.unrounded_price is not None else None,
            "benchmark_id": det.benchmark_id,
            "observation_count": det.observation_count,
            "is_provisional": False,
        },
    )
    return FixingActionResult(state=new_state, event=obs.to_lifecycle_event())
