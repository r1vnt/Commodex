"""Regression guards for subtle lifecycle edge cases across precision, DST, and state invariants."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.calendar.types import DateRange, DeliveryPeriod, UTCTimestamp
from commodex.instruments.lifecycle import (
    InstrumentLifecycle,
    LifecycleEngine,
    LifecycleEvent,
    LifecycleEventStatus,
    LifecycleEventType,
    from_json,
    to_json,
)
from commodex.instruments.lifecycle.queries import (
    get_remaining_delivery_days,
    get_remaining_delivery_hours,
)


def test_regression_date_only_precision_preserved_across_serialisation() -> None:
    """Date-only scheduled_at must round-trip as exact datetime.date without fabricating midnight."""
    ev = LifecycleEvent(
        event_id="REG.DATE.1",
        instrument_id="SYNTH.REG",
        event_type=LifecycleEventType.EXPIRY,
        status=LifecycleEventStatus.SCHEDULED,
        scheduled_at=date(2027, 6, 30),
    )
    restored = from_json(to_json(ev))
    assert isinstance(restored, LifecycleEvent)
    assert type(restored.scheduled_at) is date
    assert restored.scheduled_at == date(2027, 6, 30)


def test_regression_timestamp_precision_preserved_across_serialisation() -> None:
    """Aware UTC timestamps must round-trip as UTCTimestamp without losing sub-day cutoff time."""
    ts = UTCTimestamp(datetime(2027, 5, 28, 19, 30, tzinfo=timezone.utc))
    ev = LifecycleEvent(
        event_id="REG.TS.1",
        instrument_id="SYNTH.REG",
        event_type=LifecycleEventType.LAST_TRADE,
        status=LifecycleEventStatus.SCHEDULED,
        scheduled_at=ts,
    )
    restored = from_json(to_json(ev))
    assert isinstance(restored, LifecycleEvent)
    assert isinstance(restored.scheduled_at, UTCTimestamp)
    assert restored.scheduled_at == ts


def test_regression_dst_autumn_fallback_25_hour_day() -> None:
    """Verify Core-delegated power delivery hour counting handles autumn 25-hour DST transition."""
    # Europe/London autumn fallback in 2027 is Sunday 31 October 2027 (25 hours)
    period = DeliveryPeriod(
        interval=DateRange(date(2027, 10, 31), date(2027, 11, 1)),
        timezone="Europe/London",
        commodity="POWER",
    )
    assert get_remaining_delivery_days(period, as_of=date(2027, 10, 31)) == 1
    assert get_remaining_delivery_hours(period, as_of=date(2027, 10, 31)) == Decimal("25")


def test_regression_simulation_never_mutates_source_lifecycle() -> None:
    """Simulating events must never alter the input InstrumentLifecycle."""
    lc = InstrumentLifecycle(
        lifecycle_id="LC.SIM",
        instrument_id="SYNTH.SIM",
        events=(
            LifecycleEvent(
                event_id="E1",
                instrument_id="SYNTH.SIM",
                event_type=LifecycleEventType.LISTING,
                status=LifecycleEventStatus.COMPLETED,
                occurred_at=date(2027, 1, 1),
            ),
        ),
    )
    fp_before = lc.fingerprint()
    engine = LifecycleEngine()
    sim = engine.simulate(
        lifecycle=lc,
        events=(
            LifecycleEvent(
                event_id="E2",
                instrument_id="SYNTH.SIM",
                event_type=LifecycleEventType.FIRST_TRADE,
                status=LifecycleEventStatus.COMPLETED,
                occurred_at=date(2027, 1, 5),
            ),
        ),
        until=date(2027, 2, 1),
    )
    assert lc.fingerprint() == fp_before
    assert len(lc.events) == 1
    assert len(sim.simulated_lifecycle.events) == 2
