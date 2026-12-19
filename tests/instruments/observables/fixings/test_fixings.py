"""Unit tests for Section 30 — Fixing infrastructure (observables/fixings/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.enums import ObservationStatus
from commodex.instruments.observables.fixings import (
    FixingClassification,
    FixingCompletenessStatus,
    FixingRejectionReason,
    FixingResolutionContext,
    InMemoryFixingProvider,
    PreliminaryAcceptancePolicy,
    apply_fixing_correction,
    build_fixing_schedule,
    compute_partial_fixing_scenario,
    create_fixing_record,
    generate_fixing_requirements,
    get_accepted_fixings,
    get_available_fixings,
    get_corrected_fixings,
    get_expected_fixings,
    get_final_fixings,
    get_fixing_progress,
    get_known_average,
    get_missing_fixings,
    get_pending_fixings,
    get_preliminary_fixings,
    get_realised_weight,
    get_realised_weighted_sum,
    get_rejected_fixings,
    get_remaining_fixings,
    get_remaining_weight,
    is_final_fixing_available,
    is_fixing_complete,
    promote_preliminary_to_final,
    reconcile_fixing_series,
    resolve_fixing,
    resolve_fixing_series,
    validate_fixing_requirements,
    validate_fixing_series_for_settlement,
    validate_not_hypothetical_settlement,
)
from commodex.instruments.observables.schedules import create_daily_schedule
from commodex.instruments.observables.types import ObservationKey


def _utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def test_all_twenty_three_fixings_modules_importable() -> None:
    modules = (
        "base",
        "types",
        "enums",
        "fixing_requirement",
        "fixing_record",
        "fixing_series",
        "fixing_schedule",
        "expected",
        "available",
        "accepted",
        "missing",
        "rejected",
        "partial",
        "realised",
        "remaining",
        "preliminary",
        "final",
        "corrections",
        "fixing_progress",
        "fixing_resolution",
        "reconciliation",
        "validation",
    )
    base = "commodex.instruments.observables.fixings"
    pkg = importlib.import_module(base)
    assert hasattr(pkg, "FixingProgress")
    for mod in modules:
        imported = importlib.import_module(f"{base}.{mod}")
        assert imported is not None


def test_section_30_2_and_30_3_partial_fixing_asian_and_weighted_asian() -> None:
    # Exact Section 30.2 example: 22 equally weighted observations; 15 realised at avg $75, 7 outstanding; hyp $80 -> $76.5909...
    start = date(2026, 6, 1)
    dates = tuple(start + timedelta(days=i) for i in range(22))
    daily_sched = create_daily_schedule(
        "SCHED-ASIAN-JUN26",
        observable_reference="BENCHMARK.CRUDE.DAILY",
        dates=dates,
        unit="USD/bbl",
        currency="USD",
    )
    binding = build_fixing_schedule("FIX-SCHED-1", daily_sched)
    assert binding.expected_count == 22
    assert validate_fixing_requirements(binding.requirements).is_valid

    provider = InMemoryFixingProvider("PRA_FEED")
    for i in range(15):
        provider.add(
            create_fixing_record(
                f"FIX-{i+1}",
                observable_reference="BENCHMARK.CRUDE.DAILY",
                observation_key=ObservationKey(observation_date=dates[i]),
                value=Decimal("75"),
                unit="USD/bbl",
                currency="USD",
                source_reference="PRA_OFFICIAL",
            )
        )

    as_of_day15 = date(2026, 6, 15)
    ctx = FixingResolutionContext(as_of=as_of_day15)
    series = resolve_fixing_series("SERIES-ASIAN-1", binding.requirements, context=ctx, provider=provider)

    progress = get_fixing_progress(series)
    assert progress.expected_count == 22
    assert progress.accepted_count == 15
    assert progress.pending_count == 7
    assert progress.missing_count == 0
    assert progress.rejected_count == 0
    assert progress.completeness_status is FixingCompletenessStatus.PARTIAL
    assert progress.realised_weight == Decimal("15") / Decimal("22")
    assert progress.remaining_weight == Decimal("7") / Decimal("22")
    assert progress.realised_weighted_sum == Decimal("1125")
    assert progress.known_average == Decimal("75")
    assert not is_fixing_complete(series)
    assert not is_final_fixing_available(series)

    # All Section 30.4 query helpers agree
    assert len(get_expected_fixings(series)) == 22
    assert len(get_available_fixings(series)) == 15
    assert len(get_accepted_fixings(series)) == 15
    assert len(get_missing_fixings(series)) == 0
    assert len(get_pending_fixings(series)) == 7
    assert len(get_remaining_fixings(series)) == 7
    assert get_realised_weight(series) == Decimal("15") / Decimal("22")
    assert get_remaining_weight(series) == Decimal("7") / Decimal("22")
    assert get_realised_weighted_sum(series) == Decimal("1125")
    assert get_known_average(series) == Decimal("75")

    # Partial fixing hypothetical scenario average: (15*75 + 7*80) / 22 = 1685 / 22 ≈ 76.5909
    scenario = compute_partial_fixing_scenario(series, hypothetical_remaining_average=Decimal("80"))
    assert scenario.scenario_average == Decimal("1685") / Decimal("22")
    assert round(scenario.scenario_average, 2) == Decimal("76.59")
    assert scenario.is_hypothetical_scenario is True
    assert scenario.is_final_settlement is False
    assert "HYPOTHETICAL_NOT_FINAL_SETTLEMENT" in validate_not_hypothetical_settlement(scenario).error_codes

    # Weighted Asian structure: 2 of 4 fixings received (50% by count) but weights are (80, 10, 5, 5) -> 90% by weight!
    w_reqs = generate_fixing_requirements(
        dates[:4],
        observable_reference="BENCHMARK.GAS.DAILY",
        weights=(Decimal("80"), Decimal("10"), Decimal("5"), Decimal("5")),
        required_unit="USD/MMBtu",
        required_currency="USD",
    )
    w_recs = (
        create_fixing_record("W1", observable_reference="BENCHMARK.GAS.DAILY", observation_key=ObservationKey(observation_date=dates[0]), value=Decimal("3.00"), unit="USD/MMBtu", currency="USD"),
        create_fixing_record("W2", observable_reference="BENCHMARK.GAS.DAILY", observation_key=ObservationKey(observation_date=dates[1]), value=Decimal("4.00"), unit="USD/MMBtu", currency="USD"),
    )
    w_series = resolve_fixing_series("SERIES-WEIGHTED", w_reqs, context=FixingResolutionContext(as_of=dates[1]), records=w_recs)
    w_prog = get_fixing_progress(w_series)
    assert w_prog.accepted_count == 2
    assert w_prog.expected_count == 4
    assert w_prog.realised_weight == Decimal("0.9")  # 90% of weight despite 50% of count
    assert w_prog.remaining_weight == Decimal("0.1")


def test_section_30_1_preliminary_final_corrections_rejections_missing_and_reconciliation() -> None:
    d1, d2, d3, d4 = date(2026, 7, 1), date(2026, 7, 2), date(2026, 7, 3), date(2026, 7, 4)
    reqs = generate_fixing_requirements(
        (d1, d2, d3, d4),
        observable_reference="BENCHMARK.POWER.DA",
        required_unit="EUR/MWh",
        required_currency="EUR",
        allowed_sources=("EXCH_OFFICIAL",),
    )

    # d1: Preliminary fixing
    r1_prelim = create_fixing_record(
        "F-D1-P",
        observable_reference="BENCHMARK.POWER.DA",
        observation_key=ObservationKey(observation_date=d1),
        value=Decimal("60"),
        unit="EUR/MWh",
        currency="EUR",
        classification=FixingClassification.PRELIMINARY,
        status=ObservationStatus.PRELIMINARY,
        source_reference="EXCH_OFFICIAL",
    )
    # d2: Wrong source -> REJECTED
    r2_bad_src = create_fixing_record(
        "F-D2-BAD",
        observable_reference="BENCHMARK.POWER.DA",
        observation_key=ObservationKey(observation_date=d2),
        value=Decimal("62"),
        unit="EUR/MWh",
        currency="EUR",
        source_reference="UNAPPROVED_FEED",
    )
    # d3: Past due with no record -> MISSING
    # d4: Future -> PENDING

    ctx = FixingResolutionContext(as_of=d3, preliminary_policy=PreliminaryAcceptancePolicy.ALLOW_FOR_PROVISIONAL)
    series = resolve_fixing_series("S-MIX", reqs, context=ctx, records=(r1_prelim, r2_bad_src))
    prog = get_fixing_progress(series)
    assert prog.accepted_count == 1
    assert prog.preliminary_count == 1
    assert prog.rejected_count == 1
    assert prog.missing_count == 1
    assert prog.pending_count == 1
    assert len(get_preliminary_fixings(series)) == 1
    assert len(get_final_fixings(series)) == 0
    assert get_rejected_fixings(series)[0].reason is FixingRejectionReason.SOURCE_UNAUTHORIZED

    sett_check = validate_fixing_series_for_settlement(series, require_final=True)
    assert not sett_check.is_valid
    assert set(sett_check.error_codes) >= {"MISSING_FIXINGS", "REJECTED_FIXINGS", "PENDING_FIXINGS"}

    # Strict policy rejects preliminary fixing
    strict_entry = resolve_fixing(
        reqs[0],
        (r1_prelim,),
        context=FixingResolutionContext(as_of=d3, preliminary_policy=PreliminaryAcceptancePolicy.REJECT_PRELIMINARY),
    )
    assert strict_entry.is_rejected
    assert strict_entry.rejected_candidates[0].reason is FixingRejectionReason.PRELIMINARY_NOT_PERMITTED

    # Promote preliminary -> final, apply retrospective correction, and complete all 4 fixings
    r1_final = promote_preliminary_to_final(r1_prelim, final_fixing_id="F-D1-FIN", finalised_at=_utc(2026, 7, 1, 18))
    corr = apply_fixing_correction(
        r1_final,
        corrected_fixing_id="F-D1-CORR",
        new_value=Decimal("61.5"),
        corrected_at=_utc(2026, 7, 2, 10),
        reason="exchange_republication",
    )
    assert corr.value_delta == Decimal("1.5")

    full_records = (
        r1_prelim,
        r1_final,
        corr.corrected_record,
        create_fixing_record("F-D2", observable_reference="BENCHMARK.POWER.DA", observation_key=ObservationKey(observation_date=d2), value=Decimal("62"), unit="EUR/MWh", currency="EUR", source_reference="EXCH_OFFICIAL"),
        create_fixing_record("F-D3", observable_reference="BENCHMARK.POWER.DA", observation_key=ObservationKey(observation_date=d3), value=Decimal("63"), unit="EUR/MWh", currency="EUR", source_reference="EXCH_OFFICIAL"),
        create_fixing_record("F-D4", observable_reference="BENCHMARK.POWER.DA", observation_key=ObservationKey(observation_date=d4), value=Decimal("64"), unit="EUR/MWh", currency="EUR", source_reference="EXCH_OFFICIAL"),
    )
    complete_series = resolve_fixing_series("S-FULL", reqs, context=FixingResolutionContext(as_of=d4), records=full_records)
    assert is_fixing_complete(complete_series, require_final=True)
    assert is_final_fixing_available(complete_series)
    assert len(get_corrected_fixings(complete_series)) == 1
    assert get_accepted_fixings(complete_series)[0].value == Decimal("61.5")
    assert validate_fixing_series_for_settlement(complete_series, require_final=True).is_valid

    # Reconciliation against counterparty fixings catches 0.5 discrepancy on d1
    recon = reconcile_fixing_series(
        complete_series,
        {
            ObservationKey(observation_date=d1): Decimal("61.0"),
            ObservationKey(observation_date=d2): Decimal("62.0"),
            ObservationKey(observation_date=d3): Decimal("63.0"),
            ObservationKey(observation_date=d4): Decimal("64.0"),
        },
    )
    assert not recon.is_reconciled
    assert recon.matched_count == 3
    assert recon.break_count == 1
    assert recon.breaks[0].difference == Decimal("0.5")
