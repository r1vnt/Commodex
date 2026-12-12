"""Unit tests for universal half-open temporal interval set-arithmetic in calendar.intervals."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal

import pytest

import commodex.core.calendar.exceptions as cx
import commodex.core.calendar.intervals as ci
import commodex.core.calendar.timezones as ctz
import commodex.core.calendar.types as ct


def test_disjoint_union_preserves_gaps_and_boolean_algebra_identities_hold():
    jan = ct.DateRange(date(2026, 1, 1), date(2026, 2, 1))
    mar = ct.DateRange(date(2026, 3, 1), date(2026, 4, 1))
    feb = ct.DateRange(date(2026, 2, 1), date(2026, 3, 1))
    q1 = ct.DateRange(date(2026, 1, 1), date(2026, 4, 1))

    # Disjoint union MUST return a 2-component IntervalSet without including Feb!
    disjoint_u = ci.union(jan, mar)
    assert isinstance(disjoint_u, ct.IntervalSet)
    assert len(disjoint_u) == 2
    assert disjoint_u.calendar_days() == 31 + 31
    assert not ci.contains(disjoint_u, date(2026, 2, 15))
    assert ci.find_gaps(disjoint_u) == ct.IntervalSet((feb,))

    # Filling the gap coalesces all three into Q1
    full_q1 = ci.union(jan, feb, mar)
    assert len(full_q1) == 1 and full_q1.intervals[0] == q1
    assert ci.is_adjacent(jan, feb) and not ci.overlaps(jan, feb)

    # Boolean algebra & De Morgan's laws on multi-component IntervalSets within universe Q1
    set_a = ci.union(
        ct.DateRange(date(2026, 1, 5), date(2026, 1, 20)),
        ct.DateRange(date(2026, 2, 10), date(2026, 3, 10)),
    )
    set_b = ci.union(
        ct.DateRange(date(2026, 1, 15), date(2026, 2, 15)),
        ct.DateRange(date(2026, 3, 5), date(2026, 3, 25)),
    )

    assert ci.complement(ci.union(set_a, set_b), q1) == ci.intersection(
        ci.complement(set_a, q1),
        ci.complement(set_b, q1),
    )
    assert ci.complement(ci.intersection(set_a, set_b), q1) == ci.union(
        ci.complement(set_a, q1),
        ci.complement(set_b, q1),
    )
    # Symmetric difference == (A U B) \ (A n B) == set_a ^ set_b
    sym = ci.symmetric_difference(set_a, set_b)
    assert sym == ci.difference(ci.union(set_a, set_b), ci.intersection(set_a, set_b))
    assert sym == (set_a ^ set_b)


def test_power_peak_offpeak_complement_coverage_and_uk_dst_settlement_partitions():
    # German/European weekday peakload 08:00-20:00 Europe/Berlin over a 24h day
    day_bounds = ctz.local_day_bounds(date(2026, 6, 10), "Europe/Berlin")
    peak_start = ctz.localise(datetime(2026, 6, 10, 8, 0), "Europe/Berlin")
    peak_end = ctz.localise(datetime(2026, 6, 10, 20, 0), "Europe/Berlin")
    peak = ct.TimeInterval(peak_start, peak_end)

    off_peak = ci.complement(peak, day_bounds)
    assert len(off_peak) == 2
    assert off_peak.total_duration() == timedelta(hours=12)
    assert ci.coverage_fraction(peak, day_bounds) == Decimal("0.5")
    assert ci.coverage_fraction(off_peak, day_bounds) == Decimal("0.5")
    assert ci.union(peak, off_peak) == ct.IntervalSet((day_bounds,))

    # UK Half-Hourly electricity settlement periods across Spring (46 SPs), Normal (48 SPs), Autumn (50 SPs)
    sp_spring = ci.partition(
        ctz.local_day_bounds(date(2026, 3, 29), "Europe/London"),
        timedelta(minutes=30),
        exact_multiple=True,
    )
    sp_normal = ci.partition(
        ctz.local_day_bounds(date(2026, 6, 15), "Europe/London"),
        timedelta(minutes=30),
        exact_multiple=True,
    )
    sp_autumn = ci.partition(
        ctz.local_day_bounds(date(2026, 10, 25), "Europe/London"),
        timedelta(minutes=30),
        exact_multiple=True,
    )
    assert len(sp_spring) == 46
    assert len(sp_normal) == 48
    assert len(sp_autumn) == 50

    # Business-day coverage fraction
    jan = ct.DateRange(date(2026, 1, 1), date(2026, 2, 1))
    first_half = ct.DateRange(date(2026, 1, 1), date(2026, 1, 16))
    bday_frac = ci.coverage_fraction(
        first_half, jan, business_calendar=lambda d: d.weekday() < 5
    )
    assert Decimal(0) < bday_frac < Decimal(1)


def test_cross_exchange_session_intersection_merge_split_clip_shift_expand_contract():
    # London (08:00-18:00 London), New York (09:00-17:00 NY), Singapore (09:00-19:00 SG) on 2026-06-15
    lon_sess = ct.TimeInterval(
        ctz.localise(datetime(2026, 6, 15, 8, 0), "Europe/London"),
        ctz.localise(datetime(2026, 6, 15, 18, 0), "Europe/London"),
    )
    ny_sess = ct.TimeInterval(
        ctz.localise(datetime(2026, 6, 15, 9, 0), "America/New_York"),
        ctz.localise(datetime(2026, 6, 15, 17, 0), "America/New_York"),
    )
    sg_sess = ct.TimeInterval(
        ctz.localise(datetime(2026, 6, 15, 9, 0), "Asia/Singapore"),
        ctz.localise(datetime(2026, 6, 15, 19, 0), "Asia/Singapore"),
    )

    lon_ny = ci.intersection(lon_sess, ny_sess)
    assert lon_ny.total_duration() == timedelta(hours=4)  # 13:00Z..17:00Z.
    assert ci.intersection(lon_sess, ny_sess, sg_sess).is_empty()

    # Merge across a 15-minute maintenance break when bridge_gaps_up_to=timedelta(minutes=15)
    seg1 = ct.TimeInterval(
        ct.UTCTimestamp.from_iso("2026-06-15T08:00:00Z"),
        ct.UTCTimestamp.from_iso("2026-06-15T10:00:00Z"),
    )
    seg2 = ct.TimeInterval(
        ct.UTCTimestamp.from_iso("2026-06-15T10:15:00Z"),
        ct.UTCTimestamp.from_iso("2026-06-15T12:00:00Z"),
    )
    assert len(ci.merge_intervals([seg1, seg2])) == 2
    assert (
        len(ci.merge_intervals([seg1, seg2], bridge_gaps_up_to=timedelta(minutes=15)))
        == 1
    )

    # Split, clip, shift, expand, contract
    dr = ct.DateRange(date(2026, 5, 10), date(2026, 5, 20))
    pieces = ci.split_interval(dr, [date(2026, 5, 12), date(2026, 5, 16)])
    assert len(pieces) == 3 and ci.normalise_intervals(pieces) == ct.IntervalSet((dr,))

    clipped = ci.clip_interval(dr, ct.DateRange(date(2026, 5, 15), date(2026, 5, 25)))
    assert clipped == ct.DateRange(date(2026, 5, 15), date(2026, 5, 20))
    disjoint_clip = ci.clip_interval(
        dr, ct.DateRange(date(2026, 6, 1), date(2026, 6, 5))
    )
    assert isinstance(disjoint_clip, ct.DateRange) and disjoint_clip.is_empty()

    shifted = ci.shift_interval(dr, 5)
    assert shifted == ct.DateRange(date(2026, 5, 15), date(2026, 5, 25))

    expanded = ci.expand_interval(dr, 2, 3)
    assert expanded == ct.DateRange(date(2026, 5, 8), date(2026, 5, 23))

    contracted = ci.contract_interval(expanded, 2, 3)
    assert contracted == dr
    assert ci.contract_interval(dr, 10, empty_if_inverted=True).is_empty()
    with pytest.raises(cx.InvalidDateRangeError):
        ci.contract_interval(dr, 10, empty_if_inverted=False)


def test_align_and_resample_intervals_for_contracts_and_ttf_gas_days():
    # Align partial multi-week DateRange to enclosing and interior month boundaries
    raw_dr = ct.DateRange(date(2026, 1, 15), date(2026, 3, 10))
    assert ci.align_intervals(raw_dr, "month", direction="enclose") == ct.DateRange(
        date(2026, 1, 1), date(2026, 4, 1)
    )
    assert ci.align_intervals(raw_dr, "month", direction="interior") == ct.DateRange(
        date(2026, 2, 1), date(2026, 3, 1)
    )

    # Resample across months in intersect, cover, and contained modes
    assert len(ci.resample_intervals(raw_dr, "month", mode="intersect")) == 3
    assert len(ci.resample_intervals(raw_dr, "month", mode="cover")) == 3
    assert ci.resample_intervals(raw_dr, "month", mode="contained") == (
        ct.DateRange(date(2026, 2, 1), date(2026, 3, 1)),
    )

    # TTF Dutch natural gas day (06:00 Europe/Amsterdam -> 06:00 next day) across Spring DST 2026-03-29 (23h gas day!)
    ttf_window = ct.TimeInterval(
        ctz.localise(datetime(2026, 3, 28, 6, 0), "Europe/Amsterdam"),
        ctz.localise(datetime(2026, 3, 30, 6, 0), "Europe/Amsterdam"),
    )
    gas_days = ci.resample_intervals(
        ttf_window,
        "local_day",
        tz="Europe/Amsterdam",
        day_start=time(6, 0),
        mode="contained",
    )
    assert len(gas_days) == 2
    assert gas_days[0].duration_hours() == 23.0
    assert gas_days[1].duration_hours() == 24.0


def test_incompatible_kind_and_invalid_parameter_error_contracts():
    dr = ct.DateRange(date(2026, 1, 1), date(2026, 1, 5))
    ti = ct.TimeInterval(
        ct.UTCTimestamp.from_iso("2026-01-01T00:00:00Z"),
        ct.UTCTimestamp.from_iso("2026-01-05T00:00:00Z"),
    )
    with pytest.raises(cx.IncompatibleIntervalError):
        ci.union(dr, ti)
    with pytest.raises(cx.IncompatibleIntervalError):
        ci.overlaps(dr, ti)
    with pytest.raises(cx.InvalidDurationError):
        ci.coverage_fraction(dr, ct.DateRange.empty())
    with pytest.raises(cx.InvalidDurationError):
        ci.partition(dr, 3, exact_multiple=True)
    with pytest.raises(cx.InvalidDurationError):
        ci.expand_interval(dr, -1)
