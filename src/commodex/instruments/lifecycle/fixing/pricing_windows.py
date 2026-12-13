"""Pricing window specifications, open/close lifecycle events, and membership checks (Section 12.2)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, _text
from ..enums import (
    BoundaryPolicy,
    LifecycleEventStatus,
    LifecycleEventType,
    LifecycleWindowType,
)
from ..types import LifecycleEvent, LifecycleWindow, _opt_text, _temporal_point, _validate_timezone
from .types import FixingActionResult, FixingEventKind, FixingState, PricingWindowId

__all__ = (
    "PricingWindowSpec",
    "get_pricing_window",
    "is_within_pricing_window",
    "open_pricing_window",
    "close_pricing_window",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PricingWindowSpec:
    """Eligible contractual pricing/averaging period (may extend past last trade or delivery)."""

    window_id: PricingWindowId
    instrument_id: InstrumentId
    benchmark_id: str
    start_date: date
    end_date: date
    calendar_id: str | None = None
    timezone: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "window_id", PricingWindowId(self.window_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        if type(self.start_date) is not date or type(self.end_date) is not date:
            raise TypeError("start_date and end_date must be exact dates")
        if self.start_date > self.end_date:
            raise ValueError("Pricing window start_date cannot follow end_date")
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "timezone", _validate_timezone(self.timezone))


def get_pricing_window(spec: PricingWindowSpec) -> LifecycleWindow:
    """Build the :class:`LifecycleWindow` for ``spec``."""
    if not isinstance(spec, PricingWindowSpec):
        raise TypeError("spec must be a PricingWindowSpec")
    return LifecycleWindow(
        window_id=str(spec.window_id),
        window_type=LifecycleWindowType.PRICING,
        start=spec.start_date,
        end=spec.end_date,
        start_boundary=BoundaryPolicy.INCLUSIVE,
        end_boundary=BoundaryPolicy.INCLUSIVE,
        calendar_id=spec.calendar_id,
        timezone=spec.timezone,
        description=spec.description,
    )


def is_within_pricing_window(
    spec: PricingWindowSpec,
    reference_date: date | datetime | UTCTimestamp,
) -> bool:
    """Return True if ``reference_date`` lies within the pricing window."""
    if not isinstance(spec, PricingWindowSpec):
        raise TypeError("spec must be a PricingWindowSpec")
    ref = _temporal_point(reference_date, "reference_date")
    assert ref is not None
    day = ref if type(ref) is date else ref.value.date()
    return spec.start_date <= day <= spec.end_date


def open_pricing_window(
    state: FixingState,
    spec: PricingWindowSpec,
    *,
    opened_at: date | datetime | UTCTimestamp | None = None,
) -> FixingActionResult:
    """Open the pricing window and emit ``PRICING_START`` / ``PRICING_WINDOW_OPEN``."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    if not isinstance(spec, PricingWindowSpec):
        raise TypeError("spec must be a PricingWindowSpec")
    if state.window_closed:
        raise ValueError("Cannot open a pricing window that is already closed")

    at = _temporal_point(opened_at, "opened_at") if opened_at is not None else spec.start_date
    status = LifecycleEventStatus.OCCURRED if opened_at is not None else LifecycleEventStatus.SCHEDULED
    new_state = replace(state, window_open=True)
    ev = LifecycleEvent(
        event_id=f"EVT:PRICE_WIN_OPEN:{spec.window_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PRICING_START,
        status=status,
        scheduled_at=spec.start_date,
        occurred_at=at if opened_at is not None else None,
        calendar_id=spec.calendar_id,
        payload={
            "fixing_event_kind": FixingEventKind.PRICING_WINDOW_OPEN.value,
            "window_id": str(spec.window_id),
            "benchmark_id": spec.benchmark_id,
        },
    )
    return FixingActionResult(state=new_state, event=ev)


def close_pricing_window(
    state: FixingState,
    spec: PricingWindowSpec,
    *,
    closed_at: date | datetime | UTCTimestamp | None = None,
) -> FixingActionResult:
    """Close the pricing window (no further scheduled observations) and emit ``PRICING_END``."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    if not isinstance(spec, PricingWindowSpec):
        raise TypeError("spec must be a PricingWindowSpec")

    at = _temporal_point(closed_at, "closed_at") if closed_at is not None else spec.end_date
    status = LifecycleEventStatus.OCCURRED if closed_at is not None else LifecycleEventStatus.SCHEDULED
    new_state = replace(state, window_open=False, window_closed=True)
    ev = LifecycleEvent(
        event_id=f"EVT:PRICE_WIN_CLOSE:{spec.window_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PRICING_END,
        status=status,
        scheduled_at=spec.end_date,
        occurred_at=at if closed_at is not None else None,
        calendar_id=spec.calendar_id,
        payload={
            "fixing_event_kind": FixingEventKind.PRICING_WINDOW_CLOSE.value,
            "window_id": str(spec.window_id),
            "benchmark_id": spec.benchmark_id,
        },
    )
    return FixingActionResult(state=new_state, event=ev)
