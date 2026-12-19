"""Unit tests for Section 29 — Observation sampling (observables/sampling/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest

from commodex.core.calendar.durations import elapsed_hours
from commodex.instruments.observables.sampling import (
    BucketLabelSide,
    DuplicateTimestampPolicy,
    EmptyWindowPolicy,
    IntervalBoundaryMode,
    PartialIntervalPolicy,
    SampleInput,
    SamplingMethodKind,
    align_timestamp_to_timezone,
    assign_samples_to_buckets,
    build_local_day_window,
    group_samples_by_local_date,
    resample_samples,
    sample_exact_point,
    sample_first,
    sample_interval_overlap,
    sample_last,
    sample_maximum,
    sample_mean,
    sample_minimum,
    sample_ohlc,
    sample_sum,
    sample_weighted,
    validate_official_exchange_close_claim,
    validate_sampled_observation,
)
from commodex.instruments.observables.types import ObservationWindow


def _utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


def test_all_seventeen_sampling_modules_importable() -> None:
    modules = (
        "types",
        "point",
        "interval",
        "first",
        "last",
        "minimum",
        "maximum",
        "mean",
        "sum",
        "ohlc",
        "weighted",
        "resampling",
        "bucket_assignment",
        "timezone_alignment",
        "sampling_windows",
        "validation",
    )
    base = "commodex.instruments.observables.sampling"
    pkg = importlib.import_module(base)
    assert hasattr(pkg, "SampledObservation")
    for mod in modules:
        imported = importlib.import_module(f"{base}.{mod}")
        assert imported is not None


def test_all_section_29_1_sampling_methods_lineage_and_unofficial_close_guard() -> None:
    win = ObservationWindow(start=_utc(2026, 6, 1, 9, 0), end=_utc(2026, 6, 1, 17, 0))
    intraday_prices = (
        SampleInput(observation_id="P1", timestamp=_utc(2026, 6, 1, 9, 0), value=Decimal("80"), unit="USD/bbl", weight=Decimal("2"), is_additive=False),
        SampleInput(observation_id="P2", timestamp=_utc(2026, 6, 1, 12, 0), value=Decimal("85"), unit="USD/bbl", weight=Decimal("3"), is_additive=False),
        SampleInput(observation_id="P3", timestamp=_utc(2026, 6, 1, 15, 0), value=Decimal("78"), unit="USD/bbl", weight=Decimal("1"), is_additive=False),
        SampleInput(observation_id="P4", timestamp=_utc(2026, 6, 1, 16, 30), value=Decimal("82"), unit="USD/bbl", weight=Decimal("4"), is_additive=False),
        # On right boundary (17:00) -> excluded under [start, end), included under CLOSED
        SampleInput(observation_id="P5", timestamp=_utc(2026, 6, 1, 17, 0), value=Decimal("90"), unit="USD/bbl", weight=Decimal("1"), is_additive=False),
    )

    # Exact point
    pt = sample_exact_point(intraday_prices, sample_id="PT-1", target_timestamp=_utc(2026, 6, 1, 12, 0))
    assert pt.value == Decimal("85")
    assert pt.lineage.sampling_method is SamplingMethodKind.EXACT_POINT

    # First, Last, Min, Max, Mean, Weighted
    first = sample_first(intraday_prices, sample_id="F1", window=win)
    last = sample_last(intraday_prices, sample_id="L1", window=win)
    lo = sample_minimum(intraday_prices, sample_id="MIN1", window=win)
    hi = sample_maximum(intraday_prices, sample_id="MAX1", window=win)
    avg = sample_mean(intraday_prices, sample_id="AVG1", window=win)
    w_avg = sample_weighted(intraday_prices, sample_id="W1", window=win)

    assert first.value == Decimal("80")
    assert last.value == Decimal("82")  # P5 at 17:00 excluded under [start, end)
    assert lo.value == Decimal("78")
    assert hi.value == Decimal("85")
    assert avg.value == Decimal("81.25")
    # Weighted: (80*2 + 85*3 + 78*1 + 82*4) / 10 = (160 + 255 + 78 + 328) / 10 = 82.1
    assert w_avg.value == Decimal("82.1")

    # Closed boundary includes P5 at 17:00
    last_closed = sample_last(
        intraday_prices,
        sample_id="L-CLOSED",
        window=win,
        boundary_mode=IntervalBoundaryMode.CLOSED,
    )
    assert last_closed.value == Decimal("90")

    # Constructed close / OHLC is NOT official exchange close unless official_definition_reference is supplied
    ohlc = sample_ohlc(intraday_prices, sample_id="OHLC-1", window=win)
    assert (ohlc.open, ohlc.high, ohlc.low, ohlc.close) == (Decimal("80"), Decimal("85"), Decimal("78"), Decimal("82"))
    assert ohlc.is_official_exchange_close is False
    assert last.lineage.is_official_exchange_price is False
    assert "UNOFFICIAL_CONSTRUCTED_CLOSE" in validate_official_exchange_close_claim(last).error_codes
    assert "UNOFFICIAL_CONSTRUCTED_CLOSE" in validate_official_exchange_close_claim(ohlc).error_codes

    official_close = sample_last(
        intraday_prices,
        sample_id="L-OFFICIAL",
        window=win,
        official_definition_reference="EXCH_OFFICIAL_CLOSE_RULE_V1",
    )
    assert official_close.lineage.is_official_exchange_price is True
    assert validate_official_exchange_close_claim(official_close).is_valid

    # SUM refuses non-additive prices, accepts additive volumes
    with pytest.raises(ValueError, match="non-additive"):
        sample_sum(intraday_prices, sample_id="SUM-BAD", window=win)

    vols = (
        SampleInput(observation_id="V1", timestamp=_utc(2026, 6, 1, 10, 0), value=Decimal("100"), unit="MWh", is_additive=True),
        SampleInput(observation_id="V2", timestamp=_utc(2026, 6, 1, 11, 0), value=Decimal("150"), unit="MWh", is_additive=True),
    )
    s_vol = sample_sum(vols, sample_id="SUM-OK", window=win)
    assert s_vol.value == Decimal("250")
    assert s_vol.lineage.sampling_method is SamplingMethodKind.SUM


def test_section_29_2_duplicates_empty_min_count_interval_overlap_tz_dst_and_resampling() -> None:
    win = ObservationWindow(start=_utc(2026, 6, 2, 0, 0), end=_utc(2026, 6, 2, 4, 0))
    dups = (
        SampleInput(observation_id="D1", timestamp=_utc(2026, 6, 2, 1, 0), value=Decimal("10"), unit="MWh"),
        SampleInput(observation_id="D2", timestamp=_utc(2026, 6, 2, 1, 0), value=Decimal("20"), unit="MWh"),
    )
    with pytest.raises(ValueError, match="Duplicate timestamp"):
        sample_mean(dups, sample_id="M-RAISE", window=win, duplicate_policy=DuplicateTimestampPolicy.RAISE)
    assert sample_mean(dups, sample_id="M-FIRST", window=win, duplicate_policy=DuplicateTimestampPolicy.KEEP_FIRST).value == Decimal("10")
    assert sample_mean(dups, sample_id="M-LAST", window=win, duplicate_policy=DuplicateTimestampPolicy.KEEP_LAST).value == Decimal("20")

    # Empty window & min_sample_count
    empty_res = sample_mean((), sample_id="E-1", window=win, empty_policy=EmptyWindowPolicy.RETURN_EMPTY)
    assert empty_res.is_empty is True
    assert empty_res.value is None
    assert "EMPTY_SAMPLING_WINDOW" in validate_sampled_observation(empty_res, require_non_empty=True).error_codes

    with pytest.raises(ValueError, match="Insufficient samples"):
        sample_mean(dups[:1], sample_id="E-2", window=win, min_sample_count=3, empty_policy=EmptyWindowPolicy.RAISE)

    # Interval overlap sampling with pro-rata partial interval
    # Source interval: 00:00..02:00 with 200 MWh; target window: 01:00..03:00 -> 50% overlap = 100 MWh
    iv_sample = SampleInput(
        observation_id="IV-1",
        timestamp=_utc(2026, 6, 2, 0, 0),
        value=Decimal("200"),
        unit="MWh",
        interval=ObservationWindow(start=_utc(2026, 6, 2, 0, 0), end=_utc(2026, 6, 2, 2, 0)),
        is_additive=True,
    )
    target = ObservationWindow(start=_utc(2026, 6, 2, 1, 0), end=_utc(2026, 6, 2, 3, 0))
    sampled_ov, entries = sample_interval_overlap(
        (iv_sample,),
        sample_id="OV-1",
        target_window=target,
        partial_policy=PartialIntervalPolicy.INCLUDE_PRO_RATA,
    )
    assert sampled_ov.value == Decimal("100")
    assert sampled_ov.lineage.is_partial_window is True
    assert len(entries) == 1 and entries[0].overlap_fraction == Decimal("0.5")

    with pytest.raises(ValueError, match="partially overlaps"):
        sample_interval_overlap((iv_sample,), sample_id="OV-RAISE", target_window=target, partial_policy=PartialIntervalPolicy.RAISE)

    # Timezone alignment & DST-aware local day window (Europe/London spring-forward 2026-03-29 = 23h, fall-back 2026-10-25 = 25h)
    spring_win = build_local_day_window(date(2026, 3, 29), "Europe/London")
    fall_win = build_local_day_window(date(2026, 10, 25), "Europe/London")
    assert elapsed_hours(spring_win.start, spring_win.end, as_decimal=True) == Decimal("23")
    assert elapsed_hours(fall_win.start, fall_win.end, as_decimal=True) == Decimal("25")

    ny_dt = align_timestamp_to_timezone(_utc(2026, 6, 2, 14, 0), "America/New_York")
    assert ny_dt.hour == 10
    grouped = group_samples_by_local_date(dups, timezone_name="America/New_York")
    assert date(2026, 6, 1) in grouped  # 2026-06-02 01:00 UTC is 2026-06-01 21:00 EDT

    # Bucket assignment & resampling with empty bucket + unassigned sample reporting
    b1 = ObservationWindow(start=_utc(2026, 6, 2, 0, 0), end=_utc(2026, 6, 2, 2, 0))
    b2 = ObservationWindow(start=_utc(2026, 6, 2, 2, 0), end=_utc(2026, 6, 2, 4, 0))
    out_of_range = SampleInput(observation_id="OOR", timestamp=_utc(2026, 6, 2, 5, 0), value=Decimal("99"), unit="MWh")
    assigned = assign_samples_to_buckets((*dups, out_of_range), (b1, b2), label_side=BucketLabelSide.LEFT)
    assert len(assigned.buckets[0].samples) == 2
    assert len(assigned.buckets[1].samples) == 0
    assert len(assigned.unassigned_samples) == 1

    resampled = resample_samples((*dups, out_of_range), buckets=(b1, b2), method=SamplingMethodKind.SUM)
    assert resampled.observations[0].value == Decimal("30")
    assert resampled.observations[1].is_empty is True
    assert resampled.empty_bucket_count == 1
    assert resampled.unassigned_count == 1
