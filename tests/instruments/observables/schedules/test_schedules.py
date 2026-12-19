"""Unit tests for Section 28 — Observation schedules (observables/schedules/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.schedules import (
    CompositeCombineMode,
    MonitoringMode,
    ObservationScheduleRegistry,
    PeriodicCadence,
    PublicationExpectation,
    ScheduleKind,
    compose_observation_schedules,
    create_conditional_schedule,
    create_continuous_schedule,
    create_daily_schedule,
    create_delivery_matched_schedule,
    create_event_driven_schedule,
    create_intraday_schedule,
    create_irregular_schedule,
    create_periodic_schedule,
    create_publication_schedule,
    create_terminal_schedule,
    create_window_schedule,
    ensure_monitoring_mode_compatibility,
    partition_schedule_as_of,
    resolve_observation_schedule,
    validate_delivery_matched_alignment,
    validate_observation_schedule,
    validate_publication_expectations,
)
from commodex.instruments.observables.types import ObservationKey, ObservationWindow


def _utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def test_all_seventeen_schedule_modules_importable() -> None:
    modules = (
        "base",
        "types",
        "terminal",
        "periodic",
        "daily",
        "intraday",
        "window",
        "continuous",
        "irregular",
        "conditional",
        "event_driven",
        "delivery_matched",
        "publication_schedule",
        "composite",
        "schedule_resolution",
        "validation",
    )
    base = "commodex.instruments.observables.schedules"
    pkg = importlib.import_module(base)
    assert hasattr(pkg, "DailyObservationSchedule")
    for mod in modules:
        imported = importlib.import_module(f"{base}.{mod}")
        assert imported is not None


def test_continuous_monitoring_never_equated_with_daily_sampling() -> None:
    daily = create_daily_schedule(
        "SCHED-DAILY-1",
        observable_reference="PRICE.CRUDE.SETTLEMENT",
        dates=(date(2026, 6, 1), date(2026, 6, 2), date(2026, 6, 3)),
        calendar_reference="CAL-EXCH-1",
    )
    assert daily.monitoring_mode is MonitoringMode.DISCRETE
    assert daily.requires_continuous_monitoring is False

    cont = create_continuous_schedule(
        "SCHED-CONT-BARRIER",
        observable_reference="PRICE.CRUDE.TICK",
        monitoring_window=ObservationWindow(start=_utc(2026, 6, 1, 0), end=_utc(2026, 6, 30, 23)),
        venue_or_source_basis="PRIMARY_EXCHANGE_CONTINUOUS_SESSION",
        excluded_windows=(ObservationWindow(start=_utc(2026, 6, 6, 0), end=_utc(2026, 6, 7, 23)),),
    )
    assert cont.monitoring_mode is MonitoringMode.CONTINUOUS
    assert cont.requires_continuous_monitoring is True
    assert cont.is_monitored_at(_utc(2026, 6, 5, 12)) is True
    assert cont.is_monitored_at(_utc(2026, 6, 6, 12)) is False  # excluded weekend window

    # Daily sampling schedule is rejected when continuous monitoring is required
    with pytest.raises(ValueError, match="CONTINUOUS"):
        ensure_monitoring_mode_compatibility(daily, required_mode=MonitoringMode.CONTINUOUS)
    res = validate_observation_schedule(daily, required_monitoring_mode=MonitoringMode.CONTINUOUS)
    assert not res.is_valid
    assert "CONTINUOUS_MONITORING_REQUIRED" in res.error_codes

    # Continuous schedule cannot be silently flattened to discrete daily items
    with pytest.raises(ValueError, match="continuous monitoring"):
        cont.to_scheduled_items()

    # Resolution preserves continuous flag without silently discretising
    resolved_cont = resolve_observation_schedule(cont)
    assert resolved_cont.requires_continuous_monitoring is True
    assert resolved_cont.observation_schedule is None
    assert len(resolved_cont.continuous_windows) == 1

    # Composite containing a continuous component inherits continuous monitoring requirement
    comp = compose_observation_schedules(
        "SCHED-COMP-CONT",
        observable_reference="PRICE.CRUDE",
        components=(daily, cont),
    )
    assert comp.requires_continuous_monitoring is True
    with pytest.raises(ValueError, match="continuous-monitoring"):
        comp.to_scheduled_items()


def test_all_section_28_1_schedule_types_resolution_partition_and_validation() -> None:
    reg = ObservationScheduleRegistry()

    # Terminal (European option)
    term = create_terminal_schedule(
        "SCHED-TERM",
        observable_reference="PRICE.COPPER.FINAL",
        observation_date=date(2026, 12, 18),
    )
    reg.register(term)
    assert len(term.to_scheduled_items()) == 1
    assert term.to_observation_schedule().keys[0].observation_date == date(2026, 12, 18)

    # Daily & Periodic
    daily = create_daily_schedule(
        "SCHED-DAILY",
        observable_reference="BENCHMARK.CRUDE.DAILY",
        dates=(date(2026, 7, 1), date(2026, 7, 2), date(2026, 7, 3)),
        weights=(Decimal("1"), Decimal("1"), Decimal("1")),
    )
    weekly = create_periodic_schedule(
        "SCHED-WEEKLY",
        observable_reference="BENCHMARK.GAS.WEEKLY",
        cadence=PeriodicCadence.WEEKLY,
        dates=(date(2026, 7, 3), date(2026, 7, 10)),
    )
    reg.register(daily)
    reg.register(weekly)

    part = partition_schedule_as_of(daily, as_of=date(2026, 7, 2))
    assert len(part.elapsed) == 2
    assert len(part.remaining) == 1

    # Intraday & Window
    w1 = ObservationWindow(start=_utc(2026, 7, 1, 0), end=_utc(2026, 7, 1, 1))
    w2 = ObservationWindow(start=_utc(2026, 7, 1, 1), end=_utc(2026, 7, 1, 2))
    intraday = create_intraday_schedule(
        "SCHED-INTRA",
        observable_reference="POWER.HOURLY",
        intervals=(w1, w2),
        granularity_minutes=60,
    )
    win_sched = create_window_schedule(
        "SCHED-WIN",
        observable_reference="CARGO.PRICING_WINDOW",
        windows=(ObservationWindow(start=_utc(2026, 7, 1, 0), end=_utc(2026, 7, 5, 23)),),
    )
    assert len(intraday.to_scheduled_items()) == 2
    assert len(win_sched.to_scheduled_items()) == 1

    # Irregular
    irreg = create_irregular_schedule(
        "SCHED-IRREG",
        observable_reference="CARGO.LOADING_FIXING",
        keys=(
            ObservationKey(observation_date=date(2026, 7, 4)),
            ObservationKey(observation_date=date(2026, 7, 19)),
        ),
        labels=("parcel_1", "parcel_2"),
    )
    assert len(irreg.to_scheduled_items()) == 2

    # Conditional (inactive yields empty items; activated yields conditional items)
    cond = create_conditional_schedule(
        "SCHED-COND",
        trigger_condition_reference="KNOCK_IN_TRIGGER",
        inner_schedule=daily,
    )
    assert cond.to_scheduled_items() == ()
    cond_active = cond.activate(activated_at=_utc(2026, 7, 1, 9))
    assert len(cond_active.to_scheduled_items()) == 3
    assert all(i.is_conditional for i in cond_active.to_scheduled_items())

    # Event-driven (assay / registry confirmation)
    ev_sched = create_event_driven_schedule(
        "SCHED-EVENT",
        observable_reference="QUALITY.ASSAY.SULPHUR",
        trigger_event_kinds=("bill_of_lading_received", "assay_certificate_received"),
        expected_lag_hours=24,
        observed_trigger_timestamps=(_utc(2026, 7, 10, 12),),
    )
    ev_items = ev_sched.to_scheduled_items()
    assert len(ev_items) == 1
    assert ev_items[0].expected_available_at == _utc(2026, 7, 11, 12)

    # Delivery-matched (PPA / physical power)
    dm = create_delivery_matched_schedule(
        "SCHED-DM",
        observable_reference="POWER.METERED.PPA",
        delivery_intervals=(w1, w2),
        delivery_period_reference="DELIV-2026-07-01",
    )
    assert validate_delivery_matched_alignment(dm, (w1, w2)).is_valid
    assert not validate_delivery_matched_alignment(dm, (w1,)).is_valid

    # Publication schedule
    pub = create_publication_schedule(
        "SCHED-PUB",
        observable_reference="BENCHMARK.CRUDE.ASSESSMENT",
        expectations=(
            PublicationExpectation(
                observation_key=ObservationKey(window=w1),
                expected_published_at=_utc(2026, 7, 1, 2),
                publisher_reference="PRA_EXAMPLE",
            ),
        ),
    )
    assert validate_publication_expectations(pub).is_valid

    bad_pub = create_publication_schedule(
        "SCHED-PUB-BAD",
        observable_reference="BENCHMARK.CRUDE.ASSESSMENT",
        expectations=(
            PublicationExpectation(
                observation_key=ObservationKey(window=w1),
                expected_published_at=_utc(2026, 7, 1, 0),  # precedes window end (01:00)
            ),
        ),
    )
    assert "PUBLICATION_BEFORE_WINDOW_END" in validate_publication_expectations(bad_pub).error_codes

    # Composite UNION preserves distinct observables on same date (3 + 2 = 5) and deduplicates identical (obs, key)
    comp_union = compose_observation_schedules(
        "SCHED-UNION",
        observable_reference="BENCHMARK.COMBINED",
        components=(daily, weekly),
        combine_mode=CompositeCombineMode.UNION,
    )
    resolved_union = resolve_observation_schedule(comp_union)
    assert resolved_union.schedule_kind is ScheduleKind.COMPOSITE
    assert len(resolved_union.items) == 5

    same_obs_weekly = create_periodic_schedule(
        "SCHED-WEEKLY-SAME",
        observable_reference="BENCHMARK.CRUDE.DAILY",
        cadence=PeriodicCadence.WEEKLY,
        dates=(date(2026, 7, 3), date(2026, 7, 10)),
    )
    comp_dedup = compose_observation_schedules(
        "SCHED-UNION-DEDUP",
        observable_reference="BENCHMARK.CRUDE.DAILY",
        components=(daily, same_obs_weekly),
        combine_mode=CompositeCombineMode.UNION,
    )
    assert len(resolve_observation_schedule(comp_dedup).items) == 4
    assert len(reg.list_schedules()) == 3
