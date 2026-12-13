"""Settlement reference price and publication date recording (Section 14.2)."""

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
    SettlementDateSchedule,
    SettlementPriceReference,
    SettlementState,
)

__all__ = ("record_settlement_price",)


def record_settlement_price(
    state: SettlementState,
    *,
    price: Decimal | int,
    reference_date: date,
    source_id: str,
    published_at: date | datetime | UTCTimestamp | None = None,
    currency: str | None = None,
    price_unit: str | None = None,
    benchmark_id: str | None = None,
    is_provisional: bool = False,
    evidence_reference: str | None = None,
) -> SettlementActionResult:
    """Record settlement reference price keeping reference date and publication date distinct."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")
    pub_pt = _temporal_point(published_at, "published_at")

    ref = SettlementPriceReference(
        price=Decimal(price) if isinstance(price, int) else price,
        reference_date=reference_date,
        published_at=pub_pt,
        currency=currency,
        price_unit=price_unit,
        benchmark_id=benchmark_id,
        is_provisional=is_provisional,
        source_id=source_id,
        evidence_reference=evidence_reference,
    )
    new_dates = state.dates.merge_from(
        SettlementDateSchedule(
            settlement_reference_date=reference_date,
            settlement_price_publication_date=pub_pt,
        )
    )
    new_state = replace(state, dates=new_dates, latest_price=ref)

    obs = ObservedEvent(
        event_id=f"EVT:SETT_PRICE:{state.instrument_id}:{reference_date.isoformat()}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.BENCHMARK_PUBLICATION
        if pub_pt is not None
        else LifecycleEventType.PRICE_DETERMINATION,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=pub_pt if pub_pt is not None else reference_date,
        source_id=ref.source_id,
        evidence_reference=evidence_reference,
        payload={
            "price": str(ref.price),
            "settlement_reference_date": reference_date.isoformat(),
            "settlement_price_publication_date": pub_pt.isoformat() if pub_pt is not None else None,
            "benchmark_id": benchmark_id,
            "is_provisional": is_provisional,
        },
    )
    return SettlementActionResult(state=new_state, event=obs.to_lifecycle_event())
