"""Unit tests for Section 38 — Alignment (observables/alignment/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.alignment import (
    AlignableObservation,
    AlignmentMethod,
    AlignmentStatus,
    DeliveryPeriodKey,
    FrequencyAggregationMode,
    TimestampTolerance,
    TradingSessionWindow,
    align_as_of,
    align_by_delivery_period,
    align_by_interval_overlap,
    align_by_reference_date,
    align_by_session,
    align_by_timestamp,
    align_exact,
    align_frequency,
    align_nearest,
    align_next,
    align_observations,
    align_previous,
    align_series,
    align_timezone,
    check_series_synchronisation,
    get_alignment_diagnostics,
    get_unmatched_observations,
    validate_alignment,
)
from commodex.instruments.observables.types import ObservationWindow


def _utc(y: int, m: int, d: int, h: int = 12, minute: int = 0) -> datetime:
    return datetime(y, m, d, h, minute, tzinfo=timezone.utc)


def test_all_seventeen_alignment_modules_importable() -> None:
    modules = (
        "__init__",
        "types",
        "exact",
        "asof",
        "previous",
        "next",
        "nearest",
        "tolerance",
        "calendar_alignment",
        "session_alignment",
        "delivery_alignment",
        "timezone_alignment",
        "frequency_alignment",
        "interval_overlap",
        "multi_series",
        "synchronisation",
        "validation",
    )
    for mod in modules:
        name = (
            "commodex.instruments.observables.alignment"
            if mod == "__init__"
            else f"commodex.instruments.observables.alignment.{mod}"
        )
        imported = importlib.import_module(name)
        assert imported is not None


def test_section_38_2_clean_spark_spread_point_in_time_cutoff_and_simultaneous_availability() -> None:
    # Exact Section 38.2 example:
    # Electricity 15:00, Natural gas 15:05, Carbon 15:10 -> valuation at 15:06 CANNOT use 15:10 carbon!
    elec = AlignableObservation(
        observation_id="elec-1500",
        observable_reference="PRICE.POWER.UK.DA",
        value=Decimal("85.00"),
        unit="GBP/MWh",
        currency="GBP",
        observed_at=_utc(2026, 7, 1, 15, 0),
        available_at=_utc(2026, 7, 1, 15, 0),
        reference_date=date(2026, 7, 1),
    )
    gas = AlignableObservation(
        observation_id="gas-1505",
        observable_reference="PRICE.GAS.NBP.DA",
        value=Decimal("32.00"),
        unit="GBP/MWh",
        currency="GBP",
        observed_at=_utc(2026, 7, 1, 15, 5),
        available_at=_utc(2026, 7, 1, 15, 5),
        reference_date=date(2026, 7, 1),
    )
    carbon = AlignableObservation(
        observation_id="eua-1510",
        observable_reference="PRICE.CARBON.UKA",
        value=Decimal("42.00"),
        unit="GBP/tCO2",
        currency="GBP",
        observed_at=_utc(2026, 7, 1, 15, 10),
        available_at=_utc(2026, 7, 1, 15, 10),
        reference_date=date(2026, 7, 1),
    )

    series = {"electricity": (elec,), "natural_gas": (gas,), "carbon": (carbon,)}

    # Historical valuation at 15:06
    res_1506 = align_series(
        series,
        target_timestamps=(_utc(2026, 7, 1, 15, 6),),
        method=AlignmentMethod.AS_OF,
        as_of=_utc(2026, 7, 1, 15, 6),
        max_timestamp_spread=timedelta(minutes=10),
    )
    row_1506 = res_1506.rows[0]
    assert row_1506.observations["electricity"] == elec
    assert row_1506.observations["natural_gas"] == gas
    assert row_1506.observations["carbon"] is None  # 15:10 MUST NOT leak into 15:06!
    assert row_1506.matches["carbon"].status is AlignmentStatus.EXCLUDED_LOOKAHEAD
    assert row_1506.all_matched is False
    assert get_unmatched_observations(res_1506)["carbon"] == (_utc(2026, 7, 1, 15, 6).isoformat(),)
    assert not validate_alignment(res_1506, require_all_matched=True).is_valid
    assert validate_alignment(res_1506, require_all_matched=False).is_valid

    # Same-calendar-day reference_date alignment at 15:06 ALSO excludes 15:10 carbon!
    cal_carbon = align_by_reference_date(
        (date(2026, 7, 1),),
        (carbon,),
        as_of=_utc(2026, 7, 1, 15, 6),
    )
    assert cal_carbon.matches[0].status is AlignmentStatus.EXCLUDED_LOOKAHEAD
    assert cal_carbon.matches[0].matched_observation is None

    # At 15:12 all three are available, with 10-minute observation spread
    res_1512 = align_series(
        series,
        target_timestamps=(_utc(2026, 7, 1, 15, 12),),
        method=AlignmentMethod.AS_OF,
        as_of=_utc(2026, 7, 1, 15, 12),
        max_timestamp_spread=timedelta(minutes=10),
    )
    assert res_1512.rows[0].all_matched is True
    assert res_1512.rows[0].synchronisation.observation_time_spread == timedelta(minutes=10)
    assert res_1512.rows[0].synchronisation.is_synchronised is True
    assert not validate_alignment(res_1512, max_allowed_spread=timedelta(minutes=5)).is_valid
    assert validate_alignment(res_1512, max_allowed_spread=timedelta(minutes=10), require_all_matched=True).is_valid


def test_section_38_1_and_38_3_all_methodologies_and_functions() -> None:
    o1 = AlignableObservation(
        observation_id="p-1000",
        observable_reference="PRICE.POWER.HR",
        value=Decimal("50"),
        unit="EUR/MWh",
        currency="EUR",
        observed_at=_utc(2026, 7, 1, 10, 0),
        available_at=_utc(2026, 7, 1, 10, 0),
        delivery_start=_utc(2026, 7, 1, 10, 0),
        delivery_end=_utc(2026, 7, 1, 11, 0),
        interval=ObservationWindow(start=_utc(2026, 7, 1, 10, 0), end=_utc(2026, 7, 1, 11, 0)),
        session_id="SESS-AM",
    )
    o2 = AlignableObservation(
        observation_id="p-1100",
        observable_reference="PRICE.POWER.HR",
        value=Decimal("60"),
        unit="EUR/MWh",
        currency="EUR",
        observed_at=_utc(2026, 7, 1, 11, 0),
        available_at=_utc(2026, 7, 1, 11, 0),
        delivery_start=_utc(2026, 7, 1, 11, 0),
        delivery_end=_utc(2026, 7, 1, 12, 0),
        interval=ObservationWindow(start=_utc(2026, 7, 1, 11, 0), end=_utc(2026, 7, 1, 12, 0)),
        session_id="SESS-AM",
    )

    # Exact
    r_ex = align_exact((_utc(2026, 7, 1, 10, 0), _utc(2026, 7, 1, 10, 30)), (o1, o2))
    assert r_ex.matches[0].matched_observation == o1
    assert r_ex.matches[1].matched_observation is None

    # Previous & As-of
    assert align_previous((_utc(2026, 7, 1, 10, 45),), (o1, o2)).matches[0].matched_observation == o1
    assert align_as_of((_utc(2026, 7, 1, 10, 45),), (o1, o2)).matches[0].matched_observation == o1

    # Next requires explicit allow_lookahead=True
    with pytest.raises(ValueError, match="allow_lookahead=True"):
        align_next((_utc(2026, 7, 1, 10, 45),), (o1, o2))
    r_next = align_next((_utc(2026, 7, 1, 10, 45),), (o1, o2), allow_lookahead=True)
    assert r_next.matches[0].matched_observation == o2

    # Nearest (allow_future=False by default vs True)
    r_near_safe = align_nearest((_utc(2026, 7, 1, 10, 50),), (o1, o2))
    assert r_near_safe.matches[0].matched_observation == o1
    r_near_fut = align_nearest(
        (_utc(2026, 7, 1, 10, 50),),
        (o1, o2),
        tolerance=TimestampTolerance(max_absolute=timedelta(minutes=20), allow_future=True),
    )
    assert r_near_fut.matches[0].matched_observation == o2

    # Delivery period alignment
    dp = DeliveryPeriodKey(start_utc=_utc(2026, 7, 1, 11, 0), end_utc=_utc(2026, 7, 1, 12, 0), label="H12")
    r_dp = align_by_delivery_period((dp,), (o1, o2))
    assert r_dp.matches[0].matched_observation == o2

    # Interval overlap alignment (50% overlap on 10:30..11:30)
    r_ov = align_by_interval_overlap(
        (ObservationWindow(start=_utc(2026, 7, 1, 10, 30), end=_utc(2026, 7, 1, 11, 30)),),
        (o1, o2),
        min_overlap_ratio=Decimal("0.5"),
    )
    assert r_ov.matches[0].is_matched is True
    assert r_ov.matches[0].overlap_ratio == Decimal("0.5")

    # Session, timezone & frequency alignment
    sess = TradingSessionWindow(session_id="SESS-AM", start_utc=_utc(2026, 7, 1, 8, 0), end_utc=_utc(2026, 7, 1, 12, 0))
    assert align_by_session((sess,), (o1, o2), selection="first").matches[0].matched_observation == o1
    tz_aligned = align_timezone((o1,), target_timezone="Europe/London")
    assert tz_aligned[0].observed_local.hour == 11  # BST = UTC+1 in July
    buckets = align_frequency(
        (o1, o2),
        target_windows=(ObservationWindow(start=_utc(2026, 7, 1, 10, 0), end=_utc(2026, 7, 1, 12, 0)),),
        mode=FrequencyAggregationMode.MEAN,
    )
    assert buckets[0].value == Decimal("55")

    # Unified dispatchers + diagnostics + synchronisation check
    r_uni = align_observations((dp,), (o1, o2), method=AlignmentMethod.DELIVERY_PERIOD)
    assert get_alignment_diagnostics(r_uni).matched_count == 1
    r_ts = align_by_timestamp((_utc(2026, 7, 1, 10, 0),), (o1, o2), method=AlignmentMethod.EXACT)
    assert r_ts.matches[0].matched_observation == o1
    sync = check_series_synchronisation({"a": o1, "b": o2}, max_timestamp_spread=timedelta(minutes=30))
    assert sync.is_synchronised is False
