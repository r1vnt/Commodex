"""Unit tests for Section 36 — Availability (observables/availability/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.availability import (
    AccessStatus,
    AgeReferenceBasis,
    AvailabilityRecord,
    AvailabilityStatus,
    ForecastAvailabilityRecord,
    KnowledgeTimeSource,
    MissingTimestampPolicy,
    PublicationLagSpec,
    StalenessContext,
    StalenessPolicy,
    TemporalEligibilityStatus,
    TimelinessStatus,
    assess_delay,
    assess_forecast_availability,
    assess_staleness,
    classify_access_status,
    compute_availability_coverage,
    compute_expected_publication_time,
    evaluate_availability_eligibility,
    evaluate_point_in_time_availability,
    get_available_observations,
    get_expected_publication_time,
    get_observation_age,
    is_available,
    is_available_as_of,
    is_expected,
    is_forecast_available_as_of,
    is_overdue,
    is_stale,
    measure_publication_lag,
    validate_availability,
)


def _utc(y: int, m: int, d: int, h: int = 12, minute: int = 0) -> datetime:
    return datetime(y, m, d, h, minute, tzinfo=timezone.utc)


def test_all_fourteen_availability_modules_importable() -> None:
    modules = (
        "__init__",
        "types",
        "publication_lag",
        "expected_availability",
        "actual_availability",
        "point_in_time",
        "delayed",
        "stale",
        "freshness",
        "eligibility",
        "access_status",
        "forecast_availability",
        "coverage",
        "validation",
    )
    for mod in modules:
        name = (
            "commodex.instruments.observables.availability"
            if mod == "__init__"
            else f"commodex.instruments.observables.availability.{mod}"
        )
        imported = importlib.import_module(name)
        assert imported is not None


def test_section_36_1_context_specific_staleness_and_explicit_evaluation_time() -> None:
    # A historical settlement price from Jan 2026 evaluated in July 2026
    historical_settlement = AvailabilityRecord(
        observation_id="sett-2026-01-15",
        observable_reference="PRICE.FUTURE.CRUDE.JAN26.SETTLEMENT",
        reference_date=date(2026, 1, 15),
        observed_at=_utc(2026, 1, 15, 19, 30),
        published_at=_utc(2026, 1, 15, 20, 0),
        available_at=_utc(2026, 1, 15, 20, 5),
    )
    eval_ts = _utc(2026, 7, 1, 12, 0)

    # Freshness age is exact relative to explicit eval_ts
    age = get_observation_age(historical_settlement, as_of=eval_ts)
    assert age == eval_ts - _utc(2026, 1, 15, 20, 5)

    # 1) Stale for current market valuation (24h tolerance)
    valuation_policy = StalenessPolicy(
        context=StalenessContext.MARKET_VALUATION,
        max_age=timedelta(hours=24),
    )
    assert is_stale(historical_settlement, as_of=eval_ts, policy=valuation_policy) is True

    # 2) Valid (NOT stale!) for contractual fixing
    fixing_policy = StalenessPolicy(
        context=StalenessContext.CONTRACTUAL_FIXING,
        max_age=None,
    )
    assert is_stale(historical_settlement, as_of=eval_ts, policy=fixing_policy) is False
    elig_fix = evaluate_availability_eligibility(
        historical_settlement,
        as_of=eval_ts,
        staleness_policy=fixing_policy,
    )
    elig_val = evaluate_availability_eligibility(
        historical_settlement,
        as_of=eval_ts,
        staleness_policy=valuation_policy,
    )
    assert elig_fix.is_eligible is True
    assert elig_val.is_eligible is False

    # Naive datetime must be rejected everywhere
    with pytest.raises((TypeError, ValueError)):
        is_available_as_of(historical_settlement, as_of=datetime(2026, 7, 1, 12, 0))


def test_section_36_1_and_36_2_all_concepts_lags_pit_forecasts_coverage_and_validation() -> None:
    # Publication lag: T+1 at 09:00 Europe/London (BST = UTC+1 in July -> 08:00 UTC)
    lag = PublicationLagSpec(
        calendar_day_offset=1,
        publication_time=time(9, 0),
        publication_timezone="Europe/London",
        grace_period=timedelta(minutes=30),
    )
    expected_pub = compute_expected_publication_time(date(2026, 7, 1), lag)
    assert expected_pub == _utc(2026, 7, 2, 8, 0)

    # 1. On-time available record
    r_on_time = AvailabilityRecord(
        observation_id="obs-ontime",
        observable_reference="BENCHMARK.GAS.NBP",
        reference_date=date(2026, 7, 1),
        observed_at=_utc(2026, 7, 1, 17, 0),
        available_at=_utc(2026, 7, 2, 8, 10),
        expected_available_at=expected_pub,
    )
    # 2. Delayed available record (past expected + 30m grace)
    r_delayed = AvailabilityRecord(
        observation_id="obs-delayed",
        observable_reference="BENCHMARK.GAS.TTF",
        reference_date=date(2026, 7, 1),
        observed_at=_utc(2026, 7, 1, 17, 0),
        available_at=_utc(2026, 7, 2, 10, 0),
        expected_available_at=expected_pub,
    )
    # 3. Pending (expected in the future)
    r_pending = AvailabilityRecord(
        observation_id="obs-pending",
        observable_reference="BENCHMARK.POWER.DA",
        reference_date=date(2026, 7, 2),
        expected_available_at=_utc(2026, 7, 3, 8, 0),
    )
    # 4. Overdue / missing (expected earlier, still no available_at)
    r_overdue = AvailabilityRecord(
        observation_id="obs-overdue",
        observable_reference="BENCHMARK.CRUDE.DATED",
        reference_date=date(2026, 7, 1),
        expected_available_at=expected_pub,
    )
    # 5. Withheld (known to exist, restricted by licensing/embargo)
    r_withheld = AvailabilityRecord(
        observation_id="obs-withheld",
        observable_reference="BENCHMARK.PROPRIETARY.X",
        reference_date=date(2026, 7, 1),
        published_at=_utc(2026, 7, 2, 8, 0),
        available_at=_utc(2026, 7, 2, 8, 0),
        expected_available_at=expected_pub,
        access_status=AccessStatus.WITHHELD,
        access_restriction_reason="Vendor embargo until T+2",
    )
    # 6. Uncertain (no expected_available_at, no available_at)
    r_uncertain = AvailabilityRecord(
        observation_id="obs-uncertain",
        observable_reference="BENCHMARK.UNKNOWN.LAG",
        reference_date=date(2026, 7, 1),
    )

    eval_ts = _utc(2026, 7, 2, 11, 0)

    # Expected & publication time checks
    assert get_expected_publication_time(r_on_time) == expected_pub
    assert is_expected(r_on_time, as_of=eval_ts) is True
    assert is_expected(r_pending, as_of=eval_ts) is False

    # Actual & PIT availability (no look-ahead bias!)
    assert is_available(r_on_time, as_of=eval_ts) is True
    assert is_available(r_withheld, as_of=eval_ts) is False
    assert is_available_as_of(r_delayed, as_of=_utc(2026, 7, 2, 9, 0)) is False  # before 10:00 UTC!
    assert is_available_as_of(r_delayed, as_of=eval_ts) is True

    # Missing timestamp policy: UNCERTAIN vs ERROR vs EXCLUDE (never fabricates timestamp)
    pit_unc = evaluate_point_in_time_availability(
        r_uncertain,
        as_of=eval_ts,
        missing_timestamp_policy=MissingTimestampPolicy.UNCERTAIN,
    )
    assert pit_unc.temporal_status is TemporalEligibilityStatus.UNCERTAIN
    assert pit_unc.availability_status is AvailabilityStatus.UNCERTAIN
    with pytest.raises(ValueError, match="timestamp is missing"):
        evaluate_point_in_time_availability(
            r_uncertain,
            as_of=eval_ts,
            missing_timestamp_policy=MissingTimestampPolicy.ERROR,
        )

    # Filter available observations at eval_ts
    all_recs = (r_on_time, r_delayed, r_pending, r_overdue, r_withheld, r_uncertain)
    avail_obs = get_available_observations(all_recs, as_of=eval_ts)
    assert [r.observation_id for r in avail_obs] == ["obs-ontime", "obs-delayed"]

    # Delay & overdue checks
    d_ontime = assess_delay(r_on_time, as_of=eval_ts, grace_period=timedelta(minutes=30))
    d_delayed = assess_delay(r_delayed, as_of=eval_ts, grace_period=timedelta(minutes=30))
    assert d_ontime.timeliness is TimelinessStatus.ON_TIME
    assert d_delayed.timeliness is TimelinessStatus.DELAYED
    assert d_delayed.delay_duration == timedelta(hours=2)
    assert is_overdue(r_overdue, as_of=eval_ts, grace_period=timedelta(minutes=30)) is True
    assert is_overdue(r_pending, as_of=eval_ts, grace_period=timedelta(minutes=30)) is False

    # Publication lag measurement
    lag_meas = measure_publication_lag(_utc(2026, 7, 1, 17, 0), _utc(2026, 7, 2, 8, 10))
    assert lag_meas.lag_seconds == Decimal("54600")
    assert not lag_meas.is_negative

    # Access status classification covers every Section 36.1 concept
    assert classify_access_status(r_on_time, as_of=eval_ts, grace_period=timedelta(minutes=30)).availability_status is AvailabilityStatus.AVAILABLE
    assert classify_access_status(r_delayed, as_of=eval_ts, grace_period=timedelta(minutes=30)).availability_status is AvailabilityStatus.DELAYED
    assert classify_access_status(r_pending, as_of=eval_ts).availability_status is AvailabilityStatus.PENDING
    assert classify_access_status(r_overdue, as_of=eval_ts, grace_period=timedelta(minutes=30)).availability_status is AvailabilityStatus.MISSING
    assert classify_access_status(r_withheld, as_of=eval_ts).availability_status is AvailabilityStatus.WITHHELD
    assert classify_access_status(r_uncertain, as_of=eval_ts).availability_status is AvailabilityStatus.UNCERTAIN

    # Coverage report
    cov = compute_availability_coverage(
        all_recs,
        as_of=eval_ts,
        grace_period=timedelta(minutes=30),
        staleness_policy=StalenessPolicy(
            context=StalenessContext.OPERATIONAL_DISPATCH,
            max_age=timedelta(hours=2),
            basis=AgeReferenceBasis.AVAILABLE_AT,
        ),
    )
    assert cov.total_count == 6
    assert cov.available_count == 2
    assert cov.on_time_count == 1
    assert cov.delayed_count == 1
    assert cov.pending_count == 1
    assert cov.missing_count == 1
    assert cov.overdue_count == 1
    assert cov.withheld_count == 1
    assert cov.uncertain_count == 1
    assert cov.stale_count == 1  # r_on_time is 2h50m old > 2h tolerance; r_delayed is 1h old
    assert cov.fresh_available_count == 1

    # Forecast availability governed by forecast_issued_at (never target time!)
    fc = ForecastAvailabilityRecord(
        forecast_id="fc-wind-1",
        observable_reference="WEATHER.WIND.FORECAST",
        forecast_issued_at=_utc(2026, 7, 2, 6, 0),
        forecast_target_at=_utc(2026, 7, 5, 12, 0),
    )
    assert is_forecast_available_as_of(fc, as_of=_utc(2026, 7, 2, 5, 0)) is False
    assert is_forecast_available_as_of(fc, as_of=_utc(2026, 7, 2, 11, 0)) is True
    fc_ass = assess_forecast_availability(fc, as_of=_utc(2026, 7, 2, 11, 0), max_issue_age=timedelta(hours=4))
    assert fc_ass.is_available is True
    assert fc_ass.is_stale_forecast is True
    assert fc_ass.is_realised is False

    # Validation checks causal ordering and missing-with-timestamp contradiction
    bad_rec = AvailabilityRecord(
        observation_id="obs-bad",
        observable_reference="PRICE.SPOT.X",
        observed_at=_utc(2026, 7, 2, 12, 0),
        available_at=_utc(2026, 7, 2, 11, 0),
        access_status=AccessStatus.MISSING,
    )
    v_rep = validate_availability(bad_rec)
    assert not v_rep.is_valid
    codes = {i.code for i in v_rep.errors}
    assert "AVAILABLE_BEFORE_OBSERVED" in codes
    assert "MISSING_WITH_AVAILABLE_AT" in codes
    assert validate_availability(r_on_time, as_of=eval_ts).is_valid
