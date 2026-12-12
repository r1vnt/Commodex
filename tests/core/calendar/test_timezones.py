"""Unit tests for IANA timezone infrastructure, DST policies, elapsed durations, and historical anomalies."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

import commodex.core.calendar.enums as ce
import commodex.core.calendar.exceptions as cx
import commodex.core.calendar.timezones as ctz
import commodex.core.calendar.types as ct

COMMODITY_TRADING_TIMEZONES = (
    "Europe/London",
    "Europe/Amsterdam",
    "Europe/Berlin",
    "Europe/Paris",
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Los_Angeles",
    "America/Sao_Paulo",
    "Asia/Shanghai",
    "Asia/Singapore",
    "Asia/Tokyo",
    "Asia/Kolkata",
    "Asia/Dubai",
    "Australia/Sydney",
    "Pacific/Auckland",
    "UTC",
)


def test_global_commodity_centres_full_iana_coverage_and_snapshots():
    avail = ctz.list_available_timezones()
    assert len(avail) >= 500
    ver = ctz.timezone_data_version()
    assert isinstance(ver, str) and len(ver) >= 4

    for tz_name in COMMODITY_TRADING_TIMEZONES:
        zone = ctz.get_timezone(tz_name)
        assert ctz.validate_timezone(tz_name, required_version=ver) is zone
        snap = ctz.timezone_snapshot(tz_name)
        assert snap.key == (zone.key or "UTC")
        assert snap.iana_version == ver
        assert len(snap.ruleset_sha256) == 64

    # Cross-zone roundtrip across all 17 commodity centres
    ref_utc = ct.UTCTimestamp.from_iso("2026-06-15T14:30:00Z")
    for tz_name in COMMODITY_TRADING_TIMEZONES:
        loc = ctz.from_utc(ref_utc, tz_name)
        assert ctz.to_utc(loc) == ref_utc
        converted = ctz.convert_timezone(ref_utc, tz_name)
        assert ctz.to_utc(converted) == ref_utc

    with pytest.raises(cx.UnknownTimezoneError):
        ctz.get_timezone("Invalid/Timezone_Name")
    with pytest.raises(cx.TimezoneVersionMismatchError):
        ctz.validate_timezone("Europe/London", required_version="1900a")


def test_python_datetime_subtraction_pitfall_vs_utc_normalised_elapsed_duration():
    """Demonstrates why direct ZoneInfo subtraction is wrong across DST and verifies elapsed_duration."""
    lon = ctz.get_timezone("Europe/London")

    # UK Spring Forward: Sunday 2026-03-29 (clocks jump 01:00 GMT -> 02:00 BST; day has 23 physical hours)
    s_spring = datetime(2026, 3, 29, 0, 0, tzinfo=lon)
    e_spring = datetime(2026, 3, 30, 0, 0, tzinfo=lon)
    # Python's raw datetime subtraction ignores the offset change when tzinfo is shared!
    assert (e_spring - s_spring) == timedelta(hours=24)
    # Commodex wall_clock_duration explicitly reports nominal clock delta (24h),
    # while elapsed_duration normalises to UTC and reports exact physical elapsed time (23h)!
    assert ctz.wall_clock_duration(s_spring, e_spring) == timedelta(hours=24)
    assert ctz.elapsed_duration(s_spring, e_spring) == timedelta(hours=23)
    assert ctz.local_day_hours(date(2026, 3, 29), "Europe/London") == 23.0

    # UK Autumn Fall-Back: Sunday 2026-10-25 (clocks fall back 02:00 BST -> 01:00 GMT; day has 25 physical hours)
    s_autumn = datetime(2026, 10, 25, 0, 0, tzinfo=lon)
    e_autumn = datetime(2026, 10, 26, 0, 0, tzinfo=lon)
    assert (e_autumn - s_autumn) == timedelta(hours=24)
    assert ctz.wall_clock_duration(s_autumn, e_autumn) == timedelta(hours=24)
    assert ctz.elapsed_duration(s_autumn, e_autumn) == timedelta(hours=25)
    assert ctz.local_day_hours(date(2026, 10, 25), "Europe/London") == 25.0


def test_default_rejection_and_explicit_policies_for_ambiguous_and_nonexistent_times():
    # UK Spring-forward nonexistent time: 2026-03-29 01:30 Europe/London
    gap_dt = datetime(2026, 3, 29, 1, 30)
    assert ctz.is_nonexistent(gap_dt, "Europe/London")
    assert not ctz.is_ambiguous(gap_dt, "Europe/London")

    with pytest.raises(cx.NonexistentLocalTimeError):
        ctz.localise(gap_dt, "Europe/London")

    fwd = ctz.resolve_nonexistent(
        gap_dt, "Europe/London", policy=ce.NonexistentTimePolicy.SHIFT_FORWARD
    )
    bwd = ctz.resolve_nonexistent(
        gap_dt, "Europe/London", policy=ce.NonexistentTimePolicy.SHIFT_BACKWARD
    )
    # SHIFT_FORWARD snaps to 02:00:00+01:00 (01:00:00Z); SHIFT_BACKWARD snaps to 00:59:59.999999+00:00
    assert fwd.replace(tzinfo=None) == datetime(2026, 3, 29, 2, 0, 0)
    assert fwd.utcoffset() == timedelta(hours=1)
    assert bwd.replace(tzinfo=None) == datetime(2026, 3, 29, 0, 59, 59, 999999)
    assert bwd.utcoffset() == timedelta(hours=0)

    # Monotonicity across gap boundary: 01:45 shifted forward <= 02:15!
    t_0145 = ctz.localise(
        datetime(2026, 3, 29, 1, 45), "Europe/London", nonexistent="shift_forward"
    )
    t_0215 = ctz.localise(datetime(2026, 3, 29, 2, 15), "Europe/London")
    assert t_0145 < t_0215

    # UK Autumn fall-back ambiguous time: 2026-10-25 01:30 Europe/London
    fold_dt = datetime(2026, 10, 25, 1, 30)
    assert ctz.is_ambiguous(fold_dt, "Europe/London")
    assert not ctz.is_nonexistent(fold_dt, "Europe/London")

    with pytest.raises(cx.AmbiguousLocalTimeError):
        ctz.localise(fold_dt, "Europe/London")

    earlier = ctz.localise(
        fold_dt, "Europe/London", ambiguous=ce.AmbiguousTimePolicy.EARLIER
    )
    later = ctz.localise(
        fold_dt, "Europe/London", ambiguous=ce.AmbiguousTimePolicy.LATER
    )
    assert earlier == ct.UTCTimestamp.from_iso("2026-10-25T00:30:00Z")
    assert later == ct.UTCTimestamp.from_iso("2026-10-25T01:30:00Z")
    assert (later - earlier) == timedelta(hours=1)


def test_non_hour_dst_half_hour_and_quarter_hour_timezones():
    """Tests 30-minute DST (Australia/Lord_Howe), +05:30 (Asia/Kolkata), and +05:45 / +12:45 quarter-hour zones."""
    # 1. Half-hour standard offset: Asia/Kolkata (+05:30, no DST)
    kol_ts = ctz.localise(datetime(2026, 5, 10, 10, 0), "Asia/Kolkata")
    assert kol_ts == ct.UTCTimestamp.from_iso("2026-05-10T04:30:00Z")
    assert ctz.utc_offset(kol_ts, "Asia/Kolkata") == timedelta(hours=5, minutes=30)
    assert ctz.dst_offset(kol_ts, "Asia/Kolkata") == timedelta(0)

    # 2. Quarter-hour standard offset: Asia/Kathmandu (+05:45)
    kat_ts = ctz.localise(datetime(2026, 5, 10, 10, 0), "Asia/Kathmandu")
    assert kat_ts == ct.UTCTimestamp.from_iso("2026-05-10T04:15:00Z")
    assert ctz.utc_offset(kat_ts, "Asia/Kathmandu") == timedelta(hours=5, minutes=45)

    # 3. Quarter-hour zone WITH DST: Pacific/Chatham (UTC+12:45 standard, UTC+13:45 summer DST)
    chat_sum = ct.UTCTimestamp.from_iso("2026-01-15T00:00:00Z")
    chat_win = ct.UTCTimestamp.from_iso("2026-07-15T00:00:00Z")
    assert ctz.utc_offset(chat_sum, "Pacific/Chatham") == timedelta(
        hours=13, minutes=45
    )
    assert ctz.dst_offset(chat_sum, "Pacific/Chatham") == timedelta(hours=1)
    assert ctz.utc_offset(chat_win, "Pacific/Chatham") == timedelta(
        hours=12, minutes=45
    )
    assert ctz.dst_offset(chat_win, "Pacific/Chatham") == timedelta(0)

    # 4. Non-hour (30-minute) DST transition: Australia/Lord_Howe (UTC+10:30 <-> UTC+11:00)
    #    Autumn fall-back on 2026-04-05 -> 24.5h day; Spring forward on 2026-10-04 -> 23.5h day!
    lh_trs = ctz.transitions("Australia/Lord_Howe", date(2026, 1, 1), date(2027, 1, 1))
    assert len(lh_trs) == 2
    assert lh_trs[0].offset_delta == timedelta(minutes=-30) and lh_trs[0].is_fold
    assert lh_trs[1].offset_delta == timedelta(minutes=30) and lh_trs[1].is_gap

    assert ctz.local_day_hours(date(2026, 4, 5), "Australia/Lord_Howe") == 24.5
    assert ctz.local_day_hours(date(2026, 10, 4), "Australia/Lord_Howe") == 23.5

    # 2026-10-04 02:15 is nonexistent in Australia/Lord_Howe (30-min gap 02:00 -> 02:30)
    lh_gap = datetime(2026, 10, 4, 2, 15)
    assert ctz.is_nonexistent(lh_gap, "Australia/Lord_Howe")
    lh_resolved = ctz.resolve_nonexistent(
        lh_gap, "Australia/Lord_Howe", policy="shift_forward"
    )
    assert lh_resolved.replace(tzinfo=None) == datetime(2026, 10, 4, 2, 30)
    assert lh_resolved.dst() == timedelta(minutes=30)


def test_historical_political_offset_changes():
    """Tests real historical political rule changes in London (1968-1971), Singapore (1982), and Sao Paulo."""
    # 1. UK 1968-1971 year-round UTC+1 experiment: zero transitions in 1969 & 1970, single fallback on 1971-10-31
    assert ctz.transitions("Europe/London", date(1969, 1, 1), date(1971, 1, 1)) == ()
    assert ctz.utc_offset(datetime(1970, 1, 15, 12, 0), "Europe/London") == timedelta(
        hours=1
    )
    tr_1971 = ctz.transitions("Europe/London", date(1971, 1, 1), date(1972, 1, 1))
    assert len(tr_1971) == 1
    assert tr_1971[0].instant_utc.value.date() == date(1971, 10, 31)
    assert tr_1971[0].offset_delta == timedelta(hours=-1)

    # 2. Singapore permanent +30m shift on 1982-01-01 (UTC+07:30 -> UTC+08:00 at 1981-12-31T16:00Z / 16:30Z)
    sg_trs = ctz.transitions("Asia/Singapore", date(1981, 12, 1), date(1982, 2, 1))
    assert len(sg_trs) == 1
    assert sg_trs[0].offset_before == timedelta(hours=7, minutes=30)
    assert sg_trs[0].offset_after == timedelta(hours=8)
    assert sg_trs[0].offset_delta == timedelta(minutes=30)

    # 3. Brazil DST: active in Nov 2018 (midnight 00:00 -> 01:00 spring jump = 23h day), abolished from 2019+
    assert ctz.local_day_hours(date(2018, 11, 4), "America/Sao_Paulo") == 23.0
    assert (
        ctz.transitions("America/Sao_Paulo", date(2020, 1, 1), date(2026, 1, 1)) == ()
    )
    assert ctz.local_day_hours(date(2025, 11, 2), "America/Sao_Paulo") == 24.0


def test_skipped_calendar_date_across_international_date_line():
    """Pacific/Apia (Samoa) jumped from UTC-10 to UTC+14 after 2011-12-29, skipping 2011-12-30 entirely."""
    apia_trs = ctz.transitions("Pacific/Apia", date(2011, 12, 25), date(2012, 1, 5))
    assert len(apia_trs) == 1
    jump = apia_trs[0]
    assert jump.offset_before == timedelta(hours=-10)
    assert jump.offset_after == timedelta(hours=14)
    assert jump.offset_delta == timedelta(hours=24)
    assert jump.is_gap

    # Every wall-clock time on 2011-12-30 in Pacific/Apia is nonexistent
    skipped_noon = datetime(2011, 12, 30, 12, 0)
    assert ctz.is_nonexistent(skipped_noon, "Pacific/Apia")
    with pytest.raises(cx.NonexistentLocalTimeError):
        ctz.localise(skipped_noon, "Pacific/Apia")

    # SHIFT_FORWARD snaps cleanly to 2011-12-31 00:00:00+14:00 (2011-12-30T10:00:00Z)
    snapped = ctz.resolve_nonexistent(
        skipped_noon, "Pacific/Apia", policy="shift_forward"
    )
    assert snapped.replace(tzinfo=None) == datetime(2011, 12, 31, 0, 0, 0)
    assert snapped.utcoffset() == timedelta(hours=14)

    # local_day_bounds rejects the skipped date by default, and yields 0.0 elapsed hours if reject_skipped_day=False
    with pytest.raises(cx.NonexistentLocalTimeError, match="completely skipped"):
        ctz.local_day_bounds(date(2011, 12, 30), "Pacific/Apia")
    assert (
        ctz.local_day_hours(
            date(2011, 12, 30), "Pacific/Apia", reject_skipped_day=False
        )
        == 0.0
    )
    assert ctz.local_day_hours(date(2011, 12, 29), "Pacific/Apia") == 24.0
    assert ctz.local_day_hours(date(2011, 12, 31), "Pacific/Apia") == 24.0
