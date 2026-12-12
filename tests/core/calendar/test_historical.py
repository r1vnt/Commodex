"""Comprehensive tests for historical and point-in-time calendar arithmetic."""

from __future__ import annotations

from datetime import UTC, date, datetime, time

import pytest

from commodex.core.calendar import adjustments as adj
from commodex.core.calendar import business_days as bd
from commodex.core.calendar import cache as ccache
from commodex.core.calendar import counting as cnt
from commodex.core.calendar import date_rules as dr
from commodex.core.calendar import ordinals as ord_mod
from commodex.core.calendar import recurrence as rec
from commodex.core.calendar import trading_days as td
from commodex.core.calendar import versioning as cver
from commodex.core.calendar.enums import (
    CalendarStatus,
    CalendarType,
    OverrideType,
    SessionState,
)
from commodex.core.calendar.exceptions import (
    HistoricalDataUnavailableError,
    UnconfirmedCalendarError,
)
from commodex.core.calendar.historical import (
    HistoricalArithmeticResult,
)
from commodex.core.calendar.registry import CalendarRegistry
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionOverride,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarOverride,
    CalendarProvenance,
    DateRange,
    HolidayRule,
    UTCTimestamp,
    WeekMask,
    YearMonth,
)

T0 = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
DEC_01 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
DEC_05 = datetime(2026, 12, 5, 18, 0, tzinfo=UTC)
DEC_10 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
DEC_12 = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)


def _prov(
    published_at=T0, status=CalendarStatus.CONFIRMED, version="1.0"
) -> CalendarProvenance:
    return CalendarProvenance(
        source="Exchange Official Notice",
        source_version=version,
        published_at=None if published_at is None else UTCTimestamp(published_at),
        status=status,
    )


def _definition(
    calendar_id: str = "BUSINESS.TEST",
    *,
    version: str = "1.0",
    weekmask: WeekMask = WeekMask.MON_FRI,
    holiday_rules: tuple[HolidayRule, ...] = (),
    overrides: tuple[CalendarOverride, ...] = (),
    session_templates: tuple[SessionTemplate, ...] = (),
    valid_from: date = date(2020, 1, 1),
    valid_to: date | None = None,
    published_at: datetime | None = T0,
    status: CalendarStatus = CalendarStatus.CONFIRMED,
) -> CalendarDefinition:
    return CalendarDefinition(
        calendar_id=calendar_id,
        name=calendar_id,
        calendar_type=CalendarType.TRADING
        if session_templates
        else CalendarType.BUSINESS,
        timezone="UTC",
        weekmask=weekmask,
        holiday_rules=holiday_rules,
        session_templates=session_templates,
        overrides=overrides,
        valid_from=valid_from,
        valid_to=valid_to,
        version=version,
        provenance=_prov(published_at=published_at, status=status, version=version),
    )


def test_explicit_keyword_signature_and_date_alias():
    registry = CalendarRegistry()
    registry.register_calendar(
        bd.BusinessDayCalendar(holidays=frozenset({date(2026, 12, 25)})),
        calendar_id="BUSINESS.GB",
        version="2026.1",
        published_at=DEC_01,
    )
    registry.register_override(
        "BUSINESS.GB",
        CalendarOverride(
            effective_date=date(2026, 12, 24),
            reason="Late Christmas Eve closure",
            override_type=OverrideType.CLOSURE,
            published_at=UTCTimestamp(DEC_10),
        ),
        version="2026.1",
    )

    reference_date = date(2026, 12, 21)  # Monday
    # Exact canonical keyword invocation from specification:
    res_dec05 = bd.add_business_days(
        date=reference_date,
        days=5,
        calendar="BUSINESS.GB",
        registry=registry,
        as_of=DEC_05,
    )
    res_dec12 = bd.add_business_days(
        date=reference_date,
        days=5,
        calendar="BUSINESS.GB",
        registry=registry,
        as_of=DEC_12,
    )
    # As of Dec 5: Dec 22 (1), 23 (2), 24 (3), 28 (4), 29 (5) -> 2026-12-29
    # As of Dec 12: Dec 24 is closed -> Dec 22 (1), 23 (2), 28 (3), 29 (4), 30 (5) -> 2026-12-30
    assert res_dec05 == date(2026, 12, 29)
    assert res_dec12 == date(2026, 12, 30)

    audited = bd.add_business_days(
        date=reference_date,
        days=5,
        calendar="BUSINESS.GB",
        registry=registry,
        as_of=DEC_05,
        return_result=True,
    )
    assert isinstance(audited, HistoricalArithmeticResult)
    assert audited.value == date(2026, 12, 29)
    assert audited.as_of == UTCTimestamp(DEC_05)
    assert audited.calendar_versions == (("BUSINESS.GB", "2026.1"),)
    assert audited.registry_hash == registry.registry_hash()
    assert not audited.is_projected
    with pytest.raises(TypeError, match="value explicitly"):
        bool(audited)
    with pytest.raises(TypeError, match="not both"):
        bd.add_business_days(reference_date, 1, date=reference_date)


def test_scenario_1_historical_weekend_changes():
    """Scenario 1: Historical weekend changes apply the historically effective weekmask."""
    sun_thu = WeekMask.from_spec("1111001")  # Mon-Thu + Sun open; Fri-Sat weekend
    mon_fri = WeekMask.MON_FRI

    # 1a. BusinessDayCalendar with explicit weekmask_changes on 2022-01-01
    uae_cal = bd.BusinessDayCalendar(
        weekmask=sun_thu,
        weekmask_changes=((date(2022, 1, 1), mon_fri),),
    )
    # 2021-12-31 is Friday (closed under Sun-Thu); 2021-12-26 is Sunday (open under Sun-Thu)
    assert bd.is_business_day(date(2021, 12, 26), uae_cal) is True
    assert bd.is_business_day(date(2021, 12, 31), uae_cal) is False
    # Starting 2022-01-01: 2022-01-02 is Sunday (now weekend!), 2022-01-07 is Friday (now open!)
    assert bd.is_business_day(date(2022, 1, 2), uae_cal) is False
    assert bd.is_business_day(date(2022, 1, 7), uae_cal) is True

    # 1b. Versioned registry with reform announced 2021-12-07 effective 2022-01-01
    announced = datetime(2021, 12, 7, 8, 0, tzinfo=UTC)
    before_announcement = datetime(2021, 12, 1, 8, 0, tzinfo=UTC)
    after_announcement = datetime(2021, 12, 10, 8, 0, tzinfo=UTC)

    reg = CalendarRegistry()
    reg.register_calendar(
        _definition(
            "BUSINESS.AE",
            version="1.0",
            weekmask=sun_thu,
            published_at=datetime(2020, 1, 1, tzinfo=UTC),
        ),
        calendar_id="BUSINESS.AE",
        version="1.0",
        published_at=datetime(2020, 1, 1, tzinfo=UTC),
        effective_from=date(2020, 1, 1),
    )
    reg.register_calendar(
        _definition(
            "BUSINESS.AE",
            version="2.0",
            weekmask=mon_fri,
            valid_from=date(2022, 1, 1),
            published_at=announced,
        ),
        calendar_id="BUSINESS.AE",
        version="2.0",
        published_at=announced,
        effective_from=date(2022, 1, 1),
    )

    # Before announcement (2021-12-01): 2022-01-02 (Sunday) was still expected to be a business day
    assert bd.add_business_days(
        date=date(2021, 12, 30),
        days=1,
        calendar="BUSINESS.AE",
        registry=reg,
        as_of=before_announcement,
    ) == date(2022, 1, 2)
    # After announcement (2021-12-10): 2021 dates still use Sun-Thu (v1.0), 2022 dates use Mon-Fri (v2.0)!
    assert (
        bd.is_business_day(
            date=date(2021, 12, 26),
            calendar="BUSINESS.AE",
            registry=reg,
            as_of=after_announcement,
        )
        is True
    )
    assert bd.add_business_days(
        date=date(2021, 12, 30),
        days=1,
        calendar="BUSINESS.AE",
        registry=reg,
        as_of=after_announcement,
    ) == date(2022, 1, 3)
    assert adj.adjust_date(
        date=date(2022, 1, 2),
        algorithm="following",
        calendar="BUSINESS.AE",
        registry=reg,
        as_of=after_announcement,
    ) == date(2022, 1, 3)
    assert ord_mod.nth_business_day(
        YearMonth(2022, 1),
        1,
        calendar="BUSINESS.AE",
        registry=reg,
        as_of=after_announcement,
    ) == date(2022, 1, 3)


def test_scenario_2_and_3_historical_holiday_amendments_and_newly_announced_closures():
    """Scenarios 2 & 3: Historical holiday amendments & newly announced closures across all calculation families."""
    v1 = _definition(
        "BUSINESS.UK",
        version="2026.1",
        holiday_rules=(HolidayRule(name="Christmas", month=12, day=25),),
        published_at=DEC_01,
    )
    v2 = _definition(
        "BUSINESS.UK",
        version="2026.2",
        holiday_rules=(HolidayRule(name="Christmas", month=12, day=25),),
        overrides=(
            CalendarOverride(
                effective_date=date(2026, 12, 24),
                reason="Special Exchange Closure",
                override_type=OverrideType.CLOSURE,
                published_at=UTCTimestamp(DEC_10),
                amendment_version="2026.2",
            ),
        ),
        published_at=DEC_10,
    )
    history = (
        cver.CalendarVersionHistory("BUSINESS.UK")
        .append_version(v1, recorded_at=DEC_01, published_at=DEC_01)
        .append_version(v2, recorded_at=DEC_10, published_at=DEC_10)
    )

    # 1. Navigation (add_business_days / next_business_day)
    assert bd.next_business_day(
        date=date(2026, 12, 23), calendar=history, as_of=DEC_05
    ) == date(2026, 12, 24)
    assert bd.next_business_day(
        date=date(2026, 12, 23), calendar=history, as_of=DEC_12
    ) == date(2026, 12, 28)

    # 2. Adjustment (adjust_date)
    assert adj.adjust_date(
        date=date(2026, 12, 24), algorithm="following", calendar=history, as_of=DEC_05
    ) == date(2026, 12, 24)
    assert adj.adjust_date(
        date=date(2026, 12, 24), algorithm="following", calendar=history, as_of=DEC_12
    ) == date(2026, 12, 28)

    # 3. Range generation (business_date_range)
    span = DateRange(date(2026, 12, 23), date(2026, 12, 29))
    assert bd.business_date_range(span, calendar=history, as_of=DEC_05) == (
        date(2026, 12, 23),
        date(2026, 12, 24),
        date(2026, 12, 28),
    )
    assert bd.business_date_range(span, calendar=history, as_of=DEC_12) == (
        date(2026, 12, 23),
        date(2026, 12, 28),
    )

    # 4. Counting & signed distance
    assert (
        cnt.count_business_days(
            date(2026, 12, 23), date(2026, 12, 29), calendar=history, as_of=DEC_05
        )
        == 3
    )
    assert (
        cnt.count_business_days(
            date(2026, 12, 23), date(2026, 12, 29), calendar=history, as_of=DEC_12
        )
        == 2
    )
    assert (
        cnt.business_day_distance(
            date(2026, 12, 29), date(2026, 12, 23), calendar=history, as_of=DEC_12
        )
        == -2
    )

    # 5. Ordinal calculations (last business day / nth business day)
    assert ord_mod.nth_business_day(
        YearMonth(2026, 12), 18, calendar=history, as_of=DEC_05
    ) == date(2026, 12, 24)
    assert ord_mod.nth_business_day(
        YearMonth(2026, 12), 18, calendar=history, as_of=DEC_12
    ) == date(2026, 12, 28)

    # 6. Recurrence generation
    sched_05 = rec.generate_business_day_schedule(
        date(2026, 12, 23), date(2026, 12, 28), calendar=history, as_of=DEC_05
    )
    sched_12 = rec.generate_business_day_schedule(
        date(2026, 12, 23), date(2026, 12, 28), calendar=history, as_of=DEC_12
    )
    assert date(2026, 12, 24) in sched_05
    assert date(2026, 12, 24) not in sched_12


def test_scenario_4_revised_exchange_schedule_preserves_original_and_revised_versions():
    """Scenario 4: Revised exchange schedule preserves both original and revised versions."""
    regular = SessionSchedule(
        (
            SessionTemplate(
                "continuous", time(9, 0), time(17, 0), state=SessionState.TRADING
            ),
        ),
        version="1.0",
        provenance=_prov(published_at=DEC_01, version="1.0"),
    )
    closure_notice = SessionOverride(
        calendar_id="TRADING.ICE",
        trade_date=date(2026, 12, 24),
        closed=True,
        provenance=_prov(
            published_at=DEC_10, status=CalendarStatus.REVISED, version="1.1"
        ),
    )
    v1_cal = SessionCalendar("TRADING.ICE", "UTC", (regular,))
    v2_cal = SessionCalendar(
        "TRADING.ICE", "UTC", (regular,), overrides=(closure_notice,)
    )

    reg = CalendarRegistry()
    reg.register_calendar(
        v1_cal, calendar_id="TRADING.ICE", version="1.0", published_at=DEC_01
    )
    reg.register_calendar(
        v2_cal, calendar_id="TRADING.ICE", version="1.1", published_at=DEC_10
    )

    # Original version remains reproducible both via earlier as_of AND via explicit version='1.0'
    assert (
        td.is_trading_day(
            date=date(2026, 12, 24), calendar="TRADING.ICE", registry=reg, as_of=DEC_05
        )
        is True
    )
    assert (
        td.is_trading_day(
            date=date(2026, 12, 24),
            calendar="TRADING.ICE",
            registry=reg,
            version="1.0",
            as_of=DEC_12,
        )
        is True
    )
    # Revised version applies as of Dec 12
    assert (
        td.is_trading_day(
            date=date(2026, 12, 24), calendar="TRADING.ICE", registry=reg, as_of=DEC_12
        )
        is False
    )

    assert td.add_trading_days(
        date=date(2026, 12, 23),
        days=1,
        calendar="TRADING.ICE",
        registry=reg,
        as_of=DEC_05,
    ) == date(2026, 12, 24)
    assert td.add_trading_days(
        date=date(2026, 12, 23),
        days=1,
        calendar="TRADING.ICE",
        registry=reg,
        as_of=DEC_12,
    ) == date(2026, 12, 25)
    assert adj.adjust_trading_date(
        date=date(2026, 12, 24),
        algorithm="following",
        calendar="TRADING.ICE",
        registry=reg,
        as_of=DEC_12,
    ) == date(2026, 12, 25)
    assert ord_mod.nth_trading_day(
        DateRange(date(2026, 12, 23), date(2026, 12, 29)),
        2,
        calendar="TRADING.ICE",
        registry=reg,
        as_of=DEC_05,
    ) == date(2026, 12, 24)
    assert ord_mod.nth_trading_day(
        DateRange(date(2026, 12, 23), date(2026, 12, 29)),
        2,
        calendar="TRADING.ICE",
        registry=reg,
        as_of=DEC_12,
    ) == date(2026, 12, 25)

    ts = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
    assert td.trade_date_for_timestamp(
        ts, calendar="TRADING.ICE", registry=reg, as_of=DEC_05
    ) == date(2026, 12, 24)
    assert (
        td.trade_date_for_timestamp(
            ts, calendar="TRADING.ICE", registry=reg, as_of=DEC_12
        )
        is None
    )

    sched_old = rec.generate_trading_day_schedule(
        date(2026, 12, 23),
        date(2026, 12, 25),
        calendar="TRADING.ICE",
        registry=reg,
        as_of=DEC_05,
    )
    sched_new = rec.generate_trading_day_schedule(
        date(2026, 12, 23),
        date(2026, 12, 25),
        calendar="TRADING.ICE",
        registry=reg,
        as_of=DEC_12,
    )
    assert sched_old == (date(2026, 12, 23), date(2026, 12, 24), date(2026, 12, 25))
    assert sched_new == (date(2026, 12, 23), date(2026, 12, 25))


def test_scenario_5_future_unconfirmed_holiday_explicit_projected_status():
    """Scenario 5: Future unconfirmed holiday raises in strict mode and marks is_projected when authorised."""
    projected_def = _definition(
        "BUSINESS.FUTURE",
        version="2028-draft",
        holiday_rules=(HolidayRule(name="Draft Holiday", month=1, day=3),),
        published_at=DEC_01,
        status=CalendarStatus.PROJECTED,
    )
    reg = CalendarRegistry()
    reg.register_calendar(
        projected_def,
        calendar_id="BUSINESS.FUTURE",
        version="2028-draft",
        published_at=DEC_01,
    )

    target = date(2028, 1, 3)  # Monday
    # Strict default rejects projected status across every module
    with pytest.raises(UnconfirmedCalendarError):
        bd.add_business_days(
            date=target, days=1, calendar="BUSINESS.FUTURE", registry=reg, as_of=DEC_05
        )
    with pytest.raises(UnconfirmedCalendarError):
        adj.adjust_date(
            date=target, calendar="BUSINESS.FUTURE", registry=reg, as_of=DEC_05
        )
    with pytest.raises(UnconfirmedCalendarError):
        cnt.count_business_days(
            target,
            date(2028, 1, 6),
            calendar="BUSINESS.FUTURE",
            registry=reg,
            as_of=DEC_05,
        )
    with pytest.raises(UnconfirmedCalendarError):
        ord_mod.nth_business_day(
            YearMonth(2028, 1),
            1,
            calendar="BUSINESS.FUTURE",
            registry=reg,
            as_of=DEC_05,
        )
    with pytest.raises(UnconfirmedCalendarError):
        rec.generate_business_day_schedule(
            target,
            date(2028, 1, 5),
            calendar="BUSINESS.FUTURE",
            registry=reg,
            as_of=DEC_05,
        )

    # Explicit allow_projected=True succeeds and returns projected metadata envelopes
    nav_res = bd.add_business_days(
        date=target,
        days=1,
        calendar="BUSINESS.FUTURE",
        registry=reg,
        as_of=DEC_05,
        allow_projected=True,
    )
    assert (
        isinstance(nav_res, HistoricalArithmeticResult)
        and nav_res.is_projected
        and nav_res.value == date(2028, 1, 4)
    )

    adj_res = adj.adjust_date(
        date=target,
        algorithm="following",
        calendar="BUSINESS.FUTURE",
        registry=reg,
        as_of=DEC_05,
        allow_projected=True,
    )
    assert (
        isinstance(adj_res, adj.AdjustmentTrace)
        and adj_res.is_projected
        and adj_res.value == date(2028, 1, 4)
    )

    cnt_res = cnt.count_business_days(
        target,
        date(2028, 1, 6),
        calendar="BUSINESS.FUTURE",
        registry=reg,
        as_of=DEC_05,
        allow_projected=True,
    )
    assert (
        isinstance(cnt_res, cnt.CountResult)
        and cnt_res.is_projected
        and cnt_res.value == 2
    )

    ord_res = ord_mod.nth_business_day(
        YearMonth(2028, 1),
        1,
        calendar="BUSINESS.FUTURE",
        registry=reg,
        as_of=DEC_05,
        allow_projected=True,
    )
    assert (
        isinstance(ord_res, ord_mod.OrdinalResult)
        and ord_res.is_projected
        and ord_res.value == date(2028, 1, 4)
    )

    sched_res = rec.generate_business_day_schedule(
        target,
        date(2028, 1, 5),
        calendar="BUSINESS.FUTURE",
        registry=reg,
        as_of=DEC_05,
        allow_projected=True,
    )
    assert isinstance(sched_res, rec.GeneratedSchedule) and sched_res.is_projected
    assert sched_res.adjusted_dates == (date(2028, 1, 4), date(2028, 1, 5))


def test_scenario_6_missing_historical_data_raises_in_strict_mode():
    """Scenario 6: Missing historical data raises HistoricalDataUnavailableError in strict mode."""
    reg = CalendarRegistry()
    reg.register_calendar(
        _definition(
            "BUSINESS.LATE",
            version="1.0",
            valid_from=date(2026, 6, 1),
            published_at=DEC_10,
        ),
        calendar_id="BUSINESS.LATE",
        version="1.0",
        published_at=DEC_10,
        effective_from=date(2026, 6, 1),
    )

    # Queried before publication (DEC_05 < DEC_10) -> no silent fallback to current calendar
    with pytest.raises(HistoricalDataUnavailableError):
        bd.is_business_day(
            date=date(2026, 12, 15),
            calendar="BUSINESS.LATE",
            registry=reg,
            as_of=DEC_05,
        )
    with pytest.raises(HistoricalDataUnavailableError):
        adj.adjust_date(
            date=date(2026, 12, 15),
            calendar="BUSINESS.LATE",
            registry=reg,
            as_of=DEC_05,
        )
    with pytest.raises(HistoricalDataUnavailableError):
        cnt.count_business_days(
            date(2026, 12, 15),
            date(2026, 12, 18),
            calendar="BUSINESS.LATE",
            registry=reg,
            as_of=DEC_05,
        )
    with pytest.raises(HistoricalDataUnavailableError):
        ord_mod.nth_business_day(
            YearMonth(2026, 12), 1, calendar="BUSINESS.LATE", registry=reg, as_of=DEC_05
        )
    with pytest.raises(HistoricalDataUnavailableError):
        rec.generate_business_day_schedule(
            date(2026, 12, 15),
            date(2026, 12, 18),
            calendar="BUSINESS.LATE",
            registry=reg,
            as_of=DEC_05,
        )

    # Queried before effective_from (2026-03-02 < 2026-06-01) even after publication
    with pytest.raises(HistoricalDataUnavailableError):
        bd.add_business_days(
            date=date(2026, 3, 2),
            days=1,
            calendar="BUSINESS.LATE",
            registry=reg,
            as_of=DEC_12,
        )


def test_scenario_7_calendar_amendment_during_offset_evaluates_each_date():
    """Scenario 7: Calendar amendment effective mid-offset evaluates the appropriate version per candidate date."""
    # v1.0 covers January 2027 (Jan 28 closed, Feb 2 open)
    # v2.0 covers February 2027+ (Jan 28 open, Feb 2 closed!)
    v1 = _definition(
        "BUSINESS.CROSS",
        version="1.0",
        overrides=(
            CalendarOverride(
                date(2027, 1, 28), "Jan v1 closure", published_at=UTCTimestamp(DEC_01)
            ),
        ),
        valid_from=date(2027, 1, 1),
        published_at=DEC_01,
    )
    v2 = _definition(
        "BUSINESS.CROSS",
        version="2.0",
        overrides=(
            CalendarOverride(
                date(2027, 2, 2), "Feb v2 closure", published_at=UTCTimestamp(DEC_01)
            ),
        ),
        valid_from=date(2027, 2, 1),
        published_at=DEC_01,
    )
    reg = CalendarRegistry()
    reg.register_calendar(
        v1,
        calendar_id="BUSINESS.CROSS",
        version="1.0",
        published_at=DEC_01,
        effective_from=date(2027, 1, 1),
        effective_to=date(2027, 2, 1),
    )
    reg.register_calendar(
        v2,
        calendar_id="BUSINESS.CROSS",
        version="2.0",
        published_at=DEC_01,
        effective_from=date(2027, 2, 1),
    )

    # Start Wed 2027-01-27, add 4 business days:
    # - Thu Jan 28 -> evaluated against v1.0 -> CLOSED
    # - Fri Jan 29 -> evaluated against v1.0 -> day 1
    # - Sat/Sun Jan 30-31 -> weekend
    # - Mon Feb 1 -> evaluated against v2.0 -> day 2
    # - Tue Feb 2 -> evaluated against v2.0 -> CLOSED
    # - Wed Feb 3 -> evaluated against v2.0 -> day 3
    # - Thu Feb 4 -> evaluated against v2.0 -> day 4!
    res = bd.add_business_days(
        date=date(2027, 1, 27),
        days=4,
        calendar="BUSINESS.CROSS",
        registry=reg,
        as_of=DEC_05,
        return_result=True,
    )
    assert res.value == date(2027, 2, 4)
    assert res.calendar_versions == (
        ("BUSINESS.CROSS", "1.0"),
        ("BUSINESS.CROSS", "2.0"),
    )

    # Same verification via CalendarVersionHistory!
    v1_bounded = _definition(
        "BUSINESS.CROSS",
        version="1.0",
        overrides=(
            CalendarOverride(
                date(2027, 1, 28), "Jan v1 closure", published_at=UTCTimestamp(DEC_01)
            ),
        ),
        valid_from=date(2027, 1, 1),
        valid_to=date(2027, 1, 31),
        published_at=DEC_01,
    )
    history = (
        cver.CalendarVersionHistory("BUSINESS.CROSS")
        .append_version(v1_bounded, recorded_at=DEC_01, published_at=DEC_01)
        .append_version(
            v2, recorded_at=DEC_01, published_at=DEC_01, supersede_prior=False
        )
    )
    hist_res = bd.add_business_days(
        date=date(2027, 1, 27),
        days=4,
        calendar=history,
        as_of=DEC_05,
        return_result=True,
    )
    assert hist_res.value == date(2027, 2, 4)
    assert hist_res.calendar_versions == (
        ("BUSINESS.CROSS", "1.0"),
        ("BUSINESS.CROSS", "2.0"),
    )

    # Count & schedule across the boundary record both versions
    cnt_res = cnt.count_business_days(
        date(2027, 1, 27),
        date(2027, 2, 5),
        calendar="BUSINESS.CROSS",
        registry=reg,
        as_of=DEC_05,
        return_result=True,
    )
    # Eligible in [Jan 27, Feb 5): Jan 27, Jan 29, Feb 1, Feb 3, Feb 4 -> 5 days
    assert cnt_res.value == 5
    assert cnt_res.calendar_versions == (
        ("BUSINESS.CROSS", "1.0"),
        ("BUSINESS.CROSS", "2.0"),
    )

    sched = rec.generate_business_day_schedule(
        date(2027, 1, 27),
        date(2027, 2, 4),
        calendar="BUSINESS.CROSS",
        registry=reg,
        as_of=DEC_05,
        return_metadata=True,
    )
    assert sched.adjusted_dates == (
        date(2027, 1, 27),
        date(2027, 1, 29),
        date(2027, 2, 1),
        date(2027, 2, 3),
        date(2027, 2, 4),
    )
    assert {d.calendar_version for d in sched.dates} == {"1.0", "2.0"}


def test_scenario_8_cached_historical_calculation_never_substitutes_current_data():
    """Scenario 8: ScheduleCache strictly isolates historical as_of cutoffs from current calendar data."""
    reg = CalendarRegistry()
    reg.register_calendar(
        _definition(
            "BUSINESS.CACHE",
            version="1.0",
            valid_from=date(2026, 1, 1),
            published_at=DEC_01,
        ),
        calendar_id="BUSINESS.CACHE",
        version="1.0",
        published_at=DEC_01,
        effective_from=date(2026, 1, 1),
        effective_to=date(2027, 2, 1),
    )
    reg.register_calendar(
        _definition(
            "BUSINESS.CACHE",
            version="2.0",
            overrides=(
                CalendarOverride(
                    date(2027, 2, 2), "Feb closure", published_at=UTCTimestamp(DEC_10)
                ),
            ),
            valid_from=date(2027, 2, 1),
            published_at=DEC_01,
        ),
        calendar_id="BUSINESS.CACHE",
        version="2.0",
        published_at=DEC_01,
        effective_from=date(2027, 2, 1),
    )

    with ccache.ScheduleCache() as cache:
        # Warm cache with current calendar data (as_of=None) and later cutoff (DEC_12)
        idx_current = ccache.get_cached_business_day_index(
            "BUSINESS.CACHE",
            date(2027, 2, 1),
            date(2027, 2, 6),
            cache=cache,
            registry=reg,
        )
        idx_dec12 = ccache.get_cached_business_day_index(
            "BUSINESS.CACHE",
            date(2027, 2, 1),
            date(2027, 2, 6),
            cache=cache,
            registry=reg,
            as_of=DEC_12,
        )
        # Now query earlier historical cutoff DEC_05 — must NOT reuse current or DEC_12 cached data!
        idx_dec05 = ccache.get_cached_business_day_index(
            "BUSINESS.CACHE",
            date(2027, 2, 1),
            date(2027, 2, 6),
            cache=cache,
            registry=reg,
            as_of=DEC_05,
        )
        assert not idx_current.contains(date(2027, 2, 2))
        assert not idx_dec12.contains(date(2027, 2, 2))
        assert idx_dec05.contains(date(2027, 2, 2))

        # Cached date rule crossing the Jan -> Feb version boundary also isolates as_of AND switches versions per date
        rule = dr.BusinessDayOffsetRule(3)
        rule_current = ccache.get_cached_date_rule(
            "BUSINESS.CACHE", rule, date(2027, 1, 29), cache=cache, registry=reg
        )
        rule_dec05 = ccache.get_cached_date_rule(
            "BUSINESS.CACHE",
            rule,
            date(2027, 1, 29),
            cache=cache,
            registry=reg,
            as_of=DEC_05,
        )
        assert rule_current == date(2027, 2, 4)  # Feb 2 closed in current data
        assert rule_dec05 == date(2027, 2, 3)  # Feb 2 open as of DEC_05


def test_scenario_9_unknown_publication_timestamp_explicit_policy():
    """Scenario 9: Unknown publication timestamp enforces raise vs include_unpublished policy."""
    reg = CalendarRegistry()
    reg.register_calendar(
        _definition("BUSINESS.UNPUB", version="1.0", published_at=None),
        calendar_id="BUSINESS.UNPUB",
        version="1.0",
        published_at=None,
    )

    target = date(2026, 12, 21)
    # Default unknown_publication='raise' rejects undated historical sources
    with pytest.raises(HistoricalDataUnavailableError):
        bd.add_business_days(
            date=target, days=2, calendar="BUSINESS.UNPUB", registry=reg, as_of=DEC_05
        )
    with pytest.raises(HistoricalDataUnavailableError):
        adj.adjust_date(
            date=date(2026, 12, 20),
            calendar="BUSINESS.UNPUB",
            registry=reg,
            as_of=DEC_05,
        )
    with pytest.raises(HistoricalDataUnavailableError):
        cnt.count_business_days(
            target,
            date(2026, 12, 24),
            calendar="BUSINESS.UNPUB",
            registry=reg,
            as_of=DEC_05,
        )
    with pytest.raises(HistoricalDataUnavailableError):
        ord_mod.nth_business_day(
            YearMonth(2026, 12),
            1,
            calendar="BUSINESS.UNPUB",
            registry=reg,
            as_of=DEC_05,
        )
    with pytest.raises(HistoricalDataUnavailableError):
        rec.generate_business_day_schedule(
            target,
            date(2026, 12, 23),
            calendar="BUSINESS.UNPUB",
            registry=reg,
            as_of=DEC_05,
        )

    # Explicit unknown_publication='include_unpublished' includes and emits warning metadata
    nav_res = bd.add_business_days(
        date=target,
        days=2,
        calendar="BUSINESS.UNPUB",
        registry=reg,
        as_of=DEC_05,
        unknown_publication="include_unpublished",
    )
    assert isinstance(nav_res, HistoricalArithmeticResult)
    assert nav_res.value == date(2026, 12, 23)
    assert nav_res.unknown_publication == "include_unpublished"
    assert any("Unknown publication timestamp" in w for w in nav_res.warnings)

    adj_res = adj.adjust_date(
        date=date(2026, 12, 20),
        calendar="BUSINESS.UNPUB",
        registry=reg,
        as_of=DEC_05,
        unknown_publication="include_unpublished",
    )
    assert isinstance(adj_res, adj.AdjustmentTrace) and adj_res.value == date(
        2026, 12, 21
    )
    assert any("Unknown publication timestamp" in w for w in adj_res.warnings)

    cnt_res = cnt.count_business_days(
        target,
        date(2026, 12, 24),
        calendar="BUSINESS.UNPUB",
        registry=reg,
        as_of=DEC_05,
        unknown_publication="include_unpublished",
    )
    assert isinstance(cnt_res, cnt.CountResult) and cnt_res.value == 3
    assert any("Unknown publication timestamp" in w for w in cnt_res.warnings)

    ord_res = ord_mod.nth_business_day(
        YearMonth(2026, 12),
        1,
        calendar="BUSINESS.UNPUB",
        registry=reg,
        as_of=DEC_05,
        unknown_publication="include_unpublished",
    )
    assert isinstance(ord_res, ord_mod.OrdinalResult) and ord_res.value == date(
        2026, 12, 1
    )
    assert any("Unknown publication timestamp" in w for w in ord_res.warnings)

    sched_res = rec.generate_business_day_schedule(
        target,
        date(2026, 12, 23),
        calendar="BUSINESS.UNPUB",
        registry=reg,
        as_of=DEC_05,
        unknown_publication="include_unpublished",
    )
    assert isinstance(sched_res, rec.GeneratedSchedule)
    assert sched_res.adjusted_dates == (
        date(2026, 12, 21),
        date(2026, 12, 22),
        date(2026, 12, 23),
    )
    assert any("Unknown publication timestamp" in w for w in sched_res.warnings)
