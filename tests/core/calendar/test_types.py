"""Unit tests for fundamental immutable temporal data structures in commodex.core.calendar.types."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, is_dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

import commodex.core.calendar.types as ct


def test_all_exported_dataclasses_are_frozen_and_slotted():
    for name in ct.__all__:
        cls = getattr(ct, name)
        if is_dataclass(cls):
            assert cls.__dataclass_params__.frozen, f"{name} must be frozen=True"
            assert hasattr(cls, "__slots__"), f"{name} must declare slots=True"


def test_calendar_identifiers_weekmask_and_provenance():
    cid = ct.CalendarID("  ICE_IFEU  ")
    assert str(cid) == "ICE_IFEU"
    assert ct.CalendarID.coerce(cid) is cid
    assert ct.CalendarID.coerce("CME_NYMEX") == ct.CalendarID("CME_NYMEX")

    ver = ct.CalendarVersion(
        calendar_id="ICE_IFEU",
        version_id="2026.1",
        effective_from=date(2026, 1, 1),
        effective_to=None,
        published_at=datetime(2025, 11, 15, 12, 0, tzinfo=UTC),
        recorded_at=datetime(2025, 11, 16, 8, 0, tzinfo=UTC),
        superseded_at=None,
        status="confirmed",
        content_hash="a" * 64,
    )
    assert str(ver) == "2026.1"
    assert ver.version_id == "2026.1"

    with pytest.raises(FrozenInstanceError):
        cid.value = "OTHER"  # type: ignore[misc]
    with pytest.raises(ValueError):
        ct.CalendarID("   ")

    assert ct.WeekMask.MON_FRI.to_bitstring() == "1111100"
    assert ct.WeekMask.from_spec("Mon, Tue, Wed, Thu, Fri") == ct.WeekMask.MON_FRI
    assert ct.WeekMask.from_spec("1111001") == ct.WeekMask.SUN_THU
    assert ct.WeekMask.from_spec([1, 1, 1, 1, 1, 1, 0]) == ct.WeekMask.MON_SAT
    assert ct.WeekMask.MON_FRI.working_weekdays == (0, 1, 2, 3, 4)
    assert ct.WeekMask.MON_FRI.is_working_weekday(
        0
    ) and not ct.WeekMask.MON_FRI.is_working_weekday(5)

    with pytest.raises(ValueError):
        ct.WeekMask.from_spec("FooDay")
    with pytest.raises(ValueError):
        ct.WeekMask.MON_FRI.is_working_weekday(7)

    prov = ct.CalendarProvenance(
        source="ICE Futures Europe Holiday Schedule",
        source_version="2026-r1",
        published_at=ct.UTCTimestamp.from_iso("2025-11-15T12:00:00Z"),
        effective_as_of=date(2026, 1, 1),
        authority="ICE",
        notes=("Official PDF extract",),
    )
    assert prov.authority == "ICE"


def test_semantic_dates_preserve_contractual_distinction_and_reject_datetime_subclasses():
    d = date(2026, 3, 18)
    trade = ct.TradeDate(d, calendar_id="ICE_IFEU", session_name="electronic")
    delivery = ct.DeliveryDate(d, calendar_id="ICE_IFEU", location="NBP")
    settlement = ct.SettlementDate(d, calendar_id="TARGET2", currency="EUR")
    business = ct.BusinessDate(d, calendar_id="ICE_IFEU")
    fixing = ct.FixingDate(d, calendar_id="ICE_IFEU", benchmark="Dated Brent")
    pub = ct.PublicationDate(d, calendar_id="EIA", agency="EIA")
    cal_d = ct.CalendarDate(d, calendar_id="ICE_IFEU")

    # Identical Gregorian date must NOT compare equal across distinct contractual concepts
    distinct = (trade, delivery, settlement, business, fixing, pub, cal_d)
    for i, a in enumerate(distinct):
        assert a.to_date() == d
        assert a.year == 2026 and a.month == 3 and a.day == 18
        assert a.isoformat() == "2026-03-18"
        assert not hasattr(a, "__dict__")
        for j, b in enumerate(distinct):
            if i != j:
                assert a != b
                with pytest.raises(TypeError):
                    _ = a < b  # type: ignore[operator]

    # Same semantic type orders chronologically on the same calendar, rejects cross-calendar ordering
    assert ct.TradeDate(date(2026, 3, 17), "ICE_IFEU") < trade
    with pytest.raises(ValueError, match="different calendars"):
        _ = ct.TradeDate(date(2026, 3, 17), "CME_NYMEX") < trade

    # Reject datetime instances even though datetime subclasses date in Python stdlib
    with pytest.raises(TypeError):
        ct.TradeDate(datetime(2026, 3, 18, 0, 0))  # type: ignore[arg-type]


def test_utc_and_local_timestamps_and_dst_transitions():
    with pytest.raises(ValueError, match="timezone-aware"):
        ct.UTCTimestamp(datetime(2026, 6, 1, 12, 0))

    ny_dt = datetime(2026, 1, 15, 9, 30, tzinfo=ZoneInfo("America/New_York"))
    utc_ts = ct.UTCTimestamp(ny_dt)
    assert utc_ts.isoformat() == "2026-01-15T14:30:00Z"
    assert (utc_ts + timedelta(hours=2)) - utc_ts == timedelta(hours=2)
    assert ct.UTCTimestamp.from_epoch_seconds(utc_ts.epoch_seconds()) == utc_ts
    assert utc_ts.to_local("America/New_York").naive == datetime(2026, 1, 15, 9, 30)

    # UK spring-forward gap: 2026-03-29 01:30 Europe/London does not exist
    spring_gap = ct.LocalTimestamp(datetime(2026, 3, 29, 1, 30), "Europe/London")
    assert spring_gap.is_nonexistent()
    assert not spring_gap.is_ambiguous()
    with pytest.raises(ValueError, match="Nonexistent"):
        spring_gap.to_utc(strict_dst=True)

    # UK fall-back fold: 2026-10-25 01:30 Europe/London occurs twice (BST fold=0, GMT fold=1)
    fall_0 = ct.LocalTimestamp(datetime(2026, 10, 25, 1, 30), "Europe/London", fold=0)
    fall_1 = ct.LocalTimestamp(datetime(2026, 10, 25, 1, 30), "Europe/London", fold=1)
    assert fall_0.is_ambiguous() and fall_1.is_ambiguous()
    assert fall_1.to_utc() - fall_0.to_utc() == timedelta(hours=1)
    with pytest.raises(ValueError, match="Ambiguous"):
        fall_0.to_utc(reject_ambiguous=True)


def test_date_range_half_open_algebra_and_all_required_methods():
    jan = ct.DateRange(date(2026, 1, 1), date(2026, 2, 1))
    feb = ct.DateRange(date(2026, 2, 1), date(2026, 3, 1))
    mid = ct.DateRange(date(2026, 1, 15), date(2026, 2, 15))
    empty = ct.DateRange.empty(date(2026, 1, 1))

    assert empty.is_empty() and empty.calendar_days() == 0
    assert not jan.is_empty() and jan.calendar_days() == 31
    assert feb.calendar_days() == 28

    # Half-open boundary semantics: start included, end excluded; no boundary double-counting
    assert jan.contains(date(2026, 1, 1))
    assert jan.contains(ct.DeliveryDate(date(2026, 1, 31)))
    assert not jan.contains(date(2026, 2, 1))
    assert not jan.overlaps(feb)
    assert jan.is_adjacent(feb)
    assert jan.intersection(feb).is_empty()

    jan_feb = jan.union(feb)
    assert jan_feb == ct.DateRange(date(2026, 1, 1), date(2026, 3, 1))
    assert jan_feb.calendar_days() == jan.calendar_days() + feb.calendar_days()
    assert jan_feb.contains(jan) and jan_feb.contains(empty)

    # Overlap, intersection, difference (1-piece and 2-piece), split, shift, iter_dates, business_days
    assert jan.overlaps(mid)
    assert jan.intersection(mid) == ct.DateRange(date(2026, 1, 15), date(2026, 2, 1))
    assert jan.difference(mid) == (ct.DateRange(date(2026, 1, 1), date(2026, 1, 15)),)

    hole = jan_feb.difference(ct.DateRange(date(2026, 1, 20), date(2026, 2, 10)))
    assert hole == (
        ct.DateRange(date(2026, 1, 1), date(2026, 1, 20)),
        ct.DateRange(date(2026, 2, 10), date(2026, 3, 1)),
    )

    parts = jan_feb.split(date(2026, 2, 1))
    assert parts == (jan, feb)
    assert jan.shift(ct.CalendarDayOffset(10)).start == date(2026, 1, 11)
    assert len(list(jan.iter_dates())) == 31

    # Business days in Jan 2026 (22 Mon-Fri weekdays minus Jan 1 New Year's Day = 21)
    bdays = jan.business_days(holidays={date(2026, 1, 1)})
    assert len(bdays) == 21
    assert date(2026, 1, 1) not in bdays

    with pytest.raises(ValueError):
        ct.DateRange(date(2026, 2, 1), date(2026, 1, 1))
    with pytest.raises(ValueError, match="IntervalSet"):
        jan.union(ct.DateRange(date(2026, 3, 1), date(2026, 4, 1)))


def test_time_interval_interval_set_and_dst_delivery_periods():
    # UK power delivery day across spring DST (23h) and autumn DST (25h)
    spring_dp = ct.DeliveryPeriod(
        ct.DateRange(date(2026, 3, 29), date(2026, 3, 30)),
        commodity="UK_POWER",
        timezone="Europe/London",
    )
    autumn_dp = ct.DeliveryPeriod(
        ct.DateRange(date(2026, 10, 25), date(2026, 10, 26)),
        commodity="UK_POWER",
        timezone="Europe/London",
    )
    assert spring_dp.to_utc_time_interval().duration_hours() == 23.0
    assert autumn_dp.to_utc_time_interval().duration_hours() == 25.0

    # IntervalSet normalization merges overlapping & adjacent segments automatically
    r1 = ct.DateRange(date(2026, 1, 1), date(2026, 1, 10))
    r2 = ct.DateRange(date(2026, 1, 10), date(2026, 1, 20))
    r3 = ct.DateRange(date(2026, 2, 1), date(2026, 2, 5))
    iset = ct.IntervalSet([r3, ct.DateRange.empty(), r1, r2])
    assert len(iset) == 2
    assert iset.intervals[0] == ct.DateRange(date(2026, 1, 1), date(2026, 1, 20))
    assert iset.calendar_days() == 19 + 4
    assert iset.span() == ct.DateRange(date(2026, 1, 1), date(2026, 2, 5))

    cut_set = iset - ct.DateRange(date(2026, 1, 5), date(2026, 1, 15))
    assert cut_set.calendar_days() == 23 - 10


def test_year_month_quarter_season_and_contract_tenors():
    ym = ct.YearMonth.from_str("2026-02")
    assert ym.to_date_range() == ct.DateRange(date(2026, 2, 1), date(2026, 3, 1))
    assert ym.last_calendar_day == date(2026, 2, 28)
    assert ym.shift_months(11) == ct.YearMonth(2027, 1)
    assert ym.quarter == ct.YearQuarter(2026, 1)

    yq = ct.YearQuarter.from_str("2026-Q4")
    assert yq.to_date_range() == ct.DateRange(date(2026, 10, 1), date(2027, 1, 1))
    assert yq.shift_quarters(2) == ct.YearQuarter(2027, 2)

    winter = ct.YearSeason.european_gas_winter(2026)
    assert len(winter.months) == 6
    assert winter.to_date_range() == ct.DateRange(date(2026, 10, 1), date(2027, 4, 1))

    summer = ct.YearSeason.european_gas_summer(2026)
    assert summer.to_date_range().is_adjacent(winter.to_date_range())

    tenor = ct.ContractTenor.from_year_month("2026-06")
    ev = ct.ContractEvent(
        "last_trade", date(2026, 4, 30), tenor=tenor, calendar_id="ICE_IFEU"
    )
    assert ev.tenor == tenor and tenor.to_date_range().calendar_days() == 30


def test_overnight_sessions_pricing_periods_offsets_and_date_rules():
    # CME Globex overnight session: opens Sunday 18:00 America/Chicago for Monday TradeDate
    tmpl = ct.SessionTemplate(
        name="CME_Globex",
        open_local=time(18, 0),
        close_local=time(17, 0),
        open_day_offset=-1,
        close_day_offset=0,
    )
    td = ct.TradeDate(
        date(2026, 1, 5), calendar_id="CME_NYMEX", session_name="CME_Globex"
    )
    seg = tmpl.instantiate_interval(td, "America/Chicago")
    session = ct.TradingSession(td, "CME_NYMEX", (seg,))
    assert session.open_time == ct.UTCTimestamp.from_iso("2026-01-05T00:00:00Z")
    assert session.close_time == ct.UTCTimestamp.from_iso("2026-01-05T23:00:00Z")
    assert session.contains(ct.UTCTimestamp.from_iso("2026-01-05T15:00:00Z"))

    pp = ct.PricingPeriod(
        ct.DateRange(date(2026, 5, 1), date(2026, 6, 1)),
        calendar_id="PLATTS_LON",
        fixing_dates=(ct.FixingDate(date(2026, 5, 5)), ct.FixingDate(date(2026, 5, 6))),
    )
    assert len(pp.fixing_dates) == 2

    b_off = ct.BusinessDayOffset(3, roll_convention="following", calendar_id="ICE_IFEU")
    assert (-b_off) == ct.BusinessDayOffset(
        -3, roll_convention="preceding", calendar_id="ICE_IFEU"
    )

    wti_rule = ct.DateRule(
        name="NYMEX_WTI_Expiry",
        anchor="day_of_month",
        month_offset=-1,
        day_of_month=25,
        business_day_offset=-3,
        roll_convention="preceding",
    )
    assert wti_rule.day_of_month == 25


def test_calendar_definition_holiday_rules_point_in_time_snapshots_and_queries():
    good_friday = ct.HolidayRule(
        name="Good Friday", easter_offset_days=-2, holiday_type="religious"
    )
    easter_monday = ct.HolidayRule(
        name="Easter Monday", easter_offset_days=1, holiday_type="national"
    )
    new_year = ct.HolidayRule(
        name="New Year's Day", month=1, day=1, observance="next_weekday"
    )
    memorial_day = ct.HolidayRule(
        name="Memorial Day", month=5, weekday=0, occurrence=-1
    )

    # Late emergency closure published on 2026-09-01 for 2026-09-14
    emergency_override = ct.CalendarOverride(
        effective_date=date(2026, 9, 14),
        reason="Emergency Exchange Closure",
        override_type="closure",
        published_at=ct.UTCTimestamp.from_iso("2026-09-01T08:00:00Z"),
        amendment_version="2026.2",
    )

    cal = ct.CalendarDefinition(
        calendar_id="ICE_IFEU",
        name="ICE Futures Europe",
        calendar_type=ct.CalendarType.TRADING,
        timezone="Europe/London",
        weekmask=ct.WeekMask.MON_FRI,
        holiday_rules=(new_year, good_friday, easter_monday, memorial_day),
        session_templates=(),
        overrides=(emergency_override,),
        valid_from=date(2010, 1, 1),
        valid_to=None,
        version="2026.2",
        provenance=ct.CalendarProvenance(
            source="ICE Schedule",
            status="confirmed",
            verification_status="official_reference_verified",
        ),
    )

    # Western Easter 2026 is Sunday 2026-04-05 -> Good Friday 2026-04-03, Easter Monday 2026-04-06
    assert cal.is_holiday(date(2026, 4, 3))
    assert not cal.is_business_day(date(2026, 4, 3))
    assert not cal.is_business_day(date(2026, 4, 6))
    assert not cal.is_business_day(date(2026, 5, 25))  # Last Monday in May 2026

    # Point-in-time snapshot BEFORE 2026-09-01 does NOT see the emergency closure!
    snap_before = cal.snapshot(ct.UTCTimestamp.from_iso("2026-08-01T00:00:00Z"))
    snap_after = cal.snapshot(ct.UTCTimestamp.from_iso("2026-09-02T00:00:00Z"))
    assert snap_before.is_business_day(date(2026, 9, 14))
    assert not snap_after.is_business_day(date(2026, 9, 14))
    assert snap_before.snapshot_hash != snap_after.snapshot_hash

    q = ct.CalendarQuery(
        calendar_id="ICE_IFEU",
        operation="business_days",
        date_range=ct.DateRange(date(2026, 4, 1), date(2026, 4, 10)),
        parameters={"include_half_days": True},
    )
    with pytest.raises(TypeError):
        q.parameters["extra"] = False  # type: ignore[index]

    res = ct.CalendarResult(
        value=ct.DateRange(date(2026, 4, 1), date(2026, 4, 10)).business_days(cal),
        query=q,
        calendar_id=cal.calendar_id,
        calendar_version=cal.version,
        definition_hash=cal.definition_hash(),
        timezone=cal.timezone,
    )
    assert date(2026, 4, 3) not in res.value
    assert date(2026, 4, 2) in res.value
