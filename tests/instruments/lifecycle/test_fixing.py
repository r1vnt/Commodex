"""Tests for Section 12 — Fixing and price determination lifecycle (commodex.instruments.lifecycle.fixing)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from commodex.core.calendar.types import UTCTimestamp
from commodex.core.conventions.benchmarks.corrections import BenchmarkCorrectionPolicy
from commodex.core.conventions.benchmarks.enums import CorrectionTreatment
from commodex.core.conventions.settlement.averaging import (
    AveragingConvention,
    AveragingMethod,
)
from commodex.core.conventions.settlement.fixing import (
    BenchmarkSubstitutionRule,
    DisruptionPolicy,
    FixingConvention,
    FixingMode,
    FixingStatus,
    MissingFixingPolicy,
)
from commodex.instruments.lifecycle.enums import LifecycleEventStatus, LifecycleEventType
from commodex.instruments.lifecycle.fixing import (
    FixingEventKind,
    FixingProgress,
    FixingSlotStatus,
    FixingState,
    PriceDeterminationStatus,
    PricingWindowSpec,
    accept_fixing,
    close_pricing_window,
    create_scheduled_fixings,
    determine_price,
    determine_provisional_price,
    finalise_price,
    get_disrupted_fixings,
    get_expected_fixings,
    get_first_fixing,
    get_fixing_correction_chain,
    get_fixing_progress,
    get_last_fixing,
    get_missing_fixings,
    get_pricing_window,
    get_received_fixings,
    get_remaining_fixings,
    is_price_finalised,
    is_pricing_complete,
    is_within_pricing_window,
    open_pricing_window,
    record_benchmark_publication,
    record_correction,
    record_disrupted_fixing,
    record_fixing,
    record_missing_fixing,
    reject_fixing,
    schedule_first_fixing_event,
    schedule_fixing_events,
    schedule_last_fixing_event,
    validate_fixing_state,
)


def test_section_12_3_average_price_progress_example_and_replacement_semantics() -> None:
    """Reproduce the exact Section 12.3 FixingProgress counts (22 expected, 15 received, 14 accepted, 1 rejected)."""
    start = date(2027, 6, 1)
    fixing_dates = [start + timedelta(days=i) for i in range(22)]
    slots = create_scheduled_fixings(
        "SYNTH.CRUDE.APO.202706",
        "BENCH.CRUDE.SYNTH",
        fixing_dates,
        calendar_id="PRA.OIL.DAILY",
    )
    avg_conv = AveragingConvention(
        method=AveragingMethod.ARITHMETIC_MEAN,
        benchmark_id="BENCH.CRUDE.SYNTH",
        currency="USD",
        price_unit="bbl",
        decimal_places=4,
    )
    state = FixingState(
        instrument_id="SYNTH.CRUDE.APO.202706",
        benchmark_id="BENCH.CRUDE.SYNTH",
        currency="USD",
        price_unit="bbl",
        averaging_convention=avg_conv,
        require_replacement_for_rejected=False,
        scheduled_fixings=slots,
    )

    assert len(get_expected_fixings(state)) == 22
    assert get_first_fixing(state).fixing_date == date(2027, 6, 1)  # type: ignore[union-attr]
    assert get_last_fixing(state).fixing_date == date(2027, 6, 22)  # type: ignore[union-attr]

    # Record 15 observations: accept first 14, reject the 15th
    for i in range(15):
        d = fixing_dates[i]
        res = record_fixing(
            state,
            observation_id=f"OBS.{i + 1:02d}",
            fixing_date=d,
            price=Decimal("75") + Decimal(i),
            received_at=d,
            source_id="market_data_feed",
        )
        state = res.state
        if i < 14:
            state = accept_fixing(
                state,
                observation_id=f"OBS.{i + 1:02d}",
                accepted_at=d,
                source_id="validation_ops",
            ).state
        else:
            state = reject_fixing(
                state,
                observation_id=f"OBS.{i + 1:02d}",
                rejected_at=d,
                reason="Stale quote outside tolerance",
                source_id="validation_ops",
            ).state

    assert len(get_received_fixings(state)) == 15
    assert not is_pricing_complete(state)
    assert not is_price_finalised(state)

    # Exact Section 12.3 worked example (rejected does not require replacement -> 7 outstanding)
    prog_no_replace = get_fixing_progress(state, require_replacement_for_rejected=False)
    assert prog_no_replace == FixingProgress(
        expected_fixings=22,
        received_fixings=15,
        accepted_fixings=14,
        outstanding_fixings=7,
        rejected_fixings=1,
        missing_fixings=0,
        disrupted_fixings=0,
        require_replacement_for_rejected=False,
    )
    assert len(get_remaining_fixings(state, require_replacement_for_rejected=False)) == 7

    # When rejected observations MUST be replaced -> 8 outstanding (7 unreceived + 1 rejected)
    prog_replace = get_fixing_progress(state, require_replacement_for_rejected=True)
    assert prog_replace.outstanding_fixings == 8
    assert len(get_remaining_fixings(state, require_replacement_for_rejected=True)) == 8

    # Provisional price works prior to completion via Core AveragingConvention
    prov = determine_provisional_price(
        state,
        determined_at=date(2027, 6, 15),
        source_id="valuation_ops",
    )
    state = prov.state
    assert prov.state.latest_determined_price().status is PriceDeterminationStatus.PROVISIONAL  # type: ignore[union-attr]
    # Mean of 75..88 (14 values) = 81.5000
    assert prov.state.latest_determined_price().price == Decimal("81.5000")  # type: ignore[union-attr]
    assert not is_price_finalised(state)

    # Cannot determine final price or finalise before pricing is complete
    with pytest.raises(ValueError, match="not complete"):
        determine_price(state, determined_at=date(2027, 6, 15), source_id="ops")
    with pytest.raises(ValueError, match="incomplete"):
        finalise_price(state, finalised_at=date(2027, 6, 15), source_id="ops")

    # Replace the rejected 15th observation and supply the remaining 7 fixings
    state = record_fixing(
        state,
        observation_id="OBS.15.REPL",
        fixing_date=fixing_dates[14],
        price=Decimal("89"),
        received_at=date(2027, 6, 16),
        source_id="market_data_feed",
        auto_accept=True,
    ).state
    for i in range(15, 22):
        d = fixing_dates[i]
        state = record_fixing(
            state,
            observation_id=f"OBS.{i + 1:02d}",
            fixing_date=d,
            price=Decimal("75") + Decimal(i),
            received_at=d,
            source_id="market_data_feed",
            auto_accept=True,
        ).state

    assert is_pricing_complete(state)
    fin = finalise_price(state, finalised_at=date(2027, 6, 23), source_id="settlement_ops")
    state = fin.state
    assert is_price_finalised(state)
    assert fin.event.payload["fixing_event_kind"] == FixingEventKind.FINAL_PRICE_CONFIRMED.value
    # Mean of 75..96 (22 values) = (75 + 96)/2 = 85.5000
    assert state.final_price is not None
    assert state.final_price.price == Decimal("85.5000")
    validate_fixing_state(state)


def test_section_12_2_all_events_corrections_disruptions_negative_prices_and_validation() -> None:
    """Exercise all 11 fixing events, correction policy enforcement, missing/disrupted slots, and negative prices."""
    fixing_conv = FixingConvention(
        benchmark_id="BENCH.PWR.NEG",
        mode=FixingMode.MULTIPLE_FIXINGS,
        allow_preliminary=False,
        missing_policy=MissingFixingPolicy.SUBSTITUTE_BENCHMARK,
        disruption_policy=DisruptionPolicy.POSTPONE,
        substitution_rule=BenchmarkSubstitutionRule(
            primary_benchmark_id="BENCH.PWR.NEG",
            substitute_benchmark_ids=("BENCH.PWR.FALLBACK",),
        ),
    )
    corr_policy = BenchmarkCorrectionPolicy(
        treatment=CorrectionTreatment.APPLY_WITHIN_WINDOW,
        revision_window_days=5,
        materiality_threshold=Decimal("0.05"),
    )
    avg_conv = AveragingConvention(
        method=AveragingMethod.QUANTITY_WEIGHTED_MEAN,
        benchmark_id="BENCH.PWR.NEG",
        currency="EUR",
        price_unit="MWh",
        decimal_places=2,
    )

    dates = [date(2027, 5, 1), date(2027, 5, 2), date(2027, 5, 3)]
    slots = create_scheduled_fixings("SYNTH.PWR.SWAP.202705", "BENCH.PWR.NEG", dates)
    win = PricingWindowSpec(
        window_id="PWIN.PWR.202705",
        instrument_id="SYNTH.PWR.SWAP.202705",
        benchmark_id="BENCH.PWR.NEG",
        start_date=date(2027, 5, 1),
        end_date=date(2027, 5, 5),
    )
    assert get_pricing_window(win).window_id == "PWIN.PWR.202705"
    assert is_within_pricing_window(win, date(2027, 5, 2))

    state = FixingState(
        instrument_id="SYNTH.PWR.SWAP.202705",
        benchmark_id="BENCH.PWR.NEG",
        currency="EUR",
        price_unit="MWh",
        fixing_convention=fixing_conv,
        averaging_convention=avg_conv,
        correction_policy=corr_policy,
        scheduled_fixings=slots,
    )

    # Open window + scheduled fixing events
    r_open = open_pricing_window(state, win, opened_at=date(2027, 5, 1))
    state = r_open.state
    assert r_open.event.payload["fixing_event_kind"] == FixingEventKind.PRICING_WINDOW_OPEN.value
    sched_events = schedule_fixing_events(state)
    assert [e.event_type for e in sched_events] == [
        LifecycleEventType.FIRST_FIXING,
        LifecycleEventType.FIXING,
        LifecycleEventType.LAST_FIXING,
    ]
    assert schedule_first_fixing_event(state).event_type is LifecycleEventType.FIRST_FIXING
    assert schedule_last_fixing_event(state).event_type is LifecycleEventType.LAST_FIXING

    # Day 1: negative power price (-10.00 EUR/MWh), preliminary rejected for acceptance until corrected/final
    state = record_fixing(
        state,
        observation_id="OBS.D1.PRELIM",
        fixing_date=date(2027, 5, 1),
        price=Decimal("-10.00"),
        received_at=date(2027, 5, 1),
        fixing_status=FixingStatus.PRELIMINARY,
        quantity=Decimal("100"),
        source_id="exchange_feed",
    ).state
    with pytest.raises(ValueError, match="PRELIMINARY"):
        accept_fixing(
            state,
            observation_id="OBS.D1.PRELIM",
            accepted_at=date(2027, 5, 1),
            source_id="ops",
        )

    # Benchmark publication event
    r_pub = record_benchmark_publication(
        state,
        observation_id="OBS.D1.PRELIM",
        published_at=UTCTimestamp(datetime(2027, 5, 1, 15, 0, tzinfo=timezone.utc)),
        source_id="exchange_pub",
    )
    state = r_pub.state
    assert r_pub.event.event_type is LifecycleEventType.BENCHMARK_PUBLICATION
    assert r_pub.event.payload["fixing_event_kind"] == FixingEventKind.BENCHMARK_PUBLICATION.value

    # Correction outside window (days_since_publication=10 > 5) rejected by BenchmarkCorrectionPolicy
    with pytest.raises(ValueError, match="BenchmarkCorrectionPolicy"):
        record_correction(
            state,
            observation_id="OBS.D1.LATE",
            supersedes_observation_id="OBS.D1.PRELIM",
            corrected_price=Decimal("-12.00"),
            corrected_at=date(2027, 5, 12),
            days_since_publication=10,
            reason="Late restatement",
            source_id="exchange_pub",
        )

    # Correction below materiality threshold (delta = 0.01 < 0.05) rejected
    with pytest.raises(ValueError, match="BenchmarkCorrectionPolicy"):
        record_correction(
            state,
            observation_id="OBS.D1.TINY",
            supersedes_observation_id="OBS.D1.PRELIM",
            corrected_price=Decimal("-10.01"),
            corrected_at=date(2027, 5, 2),
            days_since_publication=1,
            reason="Immaterial rounding tick",
            source_id="exchange_pub",
        )

    # Valid correction within window and above materiality threshold (-10.00 -> -20.00)
    r_corr = record_correction(
        state,
        observation_id="OBS.D1.CORR",
        supersedes_observation_id="OBS.D1.PRELIM",
        corrected_price=Decimal("-20.00"),
        corrected_at=date(2027, 5, 2),
        days_since_publication=1,
        reason="Official exchange restatement",
        source_id="exchange_pub",
        auto_accept=True,
    )
    state = r_corr.state
    assert r_corr.event.event_type is LifecycleEventType.FIXING_CORRECTION
    assert r_corr.event.payload["fixing_event_kind"] == FixingEventKind.FIXING_CORRECTION.value
    chain = get_fixing_correction_chain(state, "OBS.D1.CORR")
    assert [o.observation_id for o in chain] == ["OBS.D1.PRELIM", "OBS.D1.CORR"]
    assert chain[0].slot_status is FixingSlotStatus.CORRECTED
    assert chain[1].slot_status is FixingSlotStatus.ACCEPTED

    # Day 2: missing fixing resolved via authorised substitute benchmark
    r_miss = record_missing_fixing(
        state,
        fixing_date=date(2027, 5, 2),
        recorded_at=date(2027, 5, 2),
        reason="Primary feed outage",
        substitute_benchmark_id="BENCH.PWR.FALLBACK",
        source_id="data_ops",
    )
    state = r_miss.state
    assert r_miss.event.payload["fixing_event_kind"] == FixingEventKind.MISSING_FIXING.value
    assert len(get_missing_fixings(state)) == 1
    state = record_fixing(
        state,
        observation_id="OBS.D2.SUB",
        fixing_date=date(2027, 5, 2),
        price=Decimal("40.00"),
        quantity=Decimal("100"),
        received_at=date(2027, 5, 2),
        source_id="fallback_feed",
        auto_accept=True,
    ).state
    assert len(get_missing_fixings(state)) == 0
    assert state.get_observation("OBS.D2.SUB").benchmark_id == "BENCH.PWR.FALLBACK"  # type: ignore[union-attr]

    # Day 3: disrupted fixing postponed to May 4, then observed on postponed date
    r_disr = record_disrupted_fixing(
        state,
        fixing_date=date(2027, 5, 3),
        recorded_at=date(2027, 5, 3),
        reason="Exchange trading halt",
        postponed_to_date=date(2027, 5, 4),
        source_id="exchange_ops",
    )
    state = r_disr.state
    assert len(get_disrupted_fixings(state)) == 1
    state = record_fixing(
        state,
        observation_id="OBS.D3.POST",
        fixing_date=date(2027, 5, 4),
        price=Decimal("70.00"),
        quantity=Decimal("200"),
        received_at=date(2027, 5, 4),
        source_id="exchange_feed",
        auto_accept=True,
    ).state

    # Close pricing window & determine weighted average via Core Conventions:
    # ((-20)*100 + 40*100 + 70*200) / (100+100+200) = 16000 / 400 = 40.00
    r_close = close_pricing_window(state, win, closed_at=date(2027, 5, 5))
    state = r_close.state
    assert r_close.event.payload["fixing_event_kind"] == FixingEventKind.PRICING_WINDOW_CLOSE.value

    r_det = determine_price(state, determined_at=date(2027, 5, 5), source_id="calc_ops")
    state = r_det.state
    assert r_det.event.payload["fixing_event_kind"] == FixingEventKind.PRICE_DETERMINED.value
    assert state.latest_determined_price().price == Decimal("40.00")  # type: ignore[union-attr]

    r_fin = finalise_price(state, finalised_at=date(2027, 5, 5), source_id="settlement_ops")
    state = r_fin.state
    assert r_fin.event.status is LifecycleEventStatus.COMPLETED
    assert is_price_finalised(state)
    validate_fixing_state(state)
