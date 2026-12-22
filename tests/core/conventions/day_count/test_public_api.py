from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, localcontext

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.physical import power_delivery as power
from commodex.core.calendar.sessions import SessionCalendar, SessionSchedule, SessionTemplate
from commodex.core.calendar.types import TimeInterval, UTCTimestamp
from commodex.core.conventions.day_count import (
    CountBasis, DayCountContext, DayCountConvention, DayCountRegistry, DayCountResult,
    day_count, exposure, year_fraction,
)

START = date(2027, 1, 1)
END = date(2027, 2, 1)
KNOWN = UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC))
MARKET = power.gb_settlement_convention(
    published_at=KNOWN, recorded_at=KNOWN, effective_from=date(2026, 1, 1), version="3",
)


def test_public_fraction_and_numerators():
    assert year_fraction(start=START, end=END, convention="ACT/360") == Decimal(31) / 360
    assert year_fraction(START, END, denominator="act/365f") == Decimal(31) / 365
    assert day_count(START, END) == 31
    result = exposure(START, END, convention="30E/360")
    assert result == DayCountResult("30E/360", START, END, actual_days=31,
                                   convention_days=30, year_fraction=Decimal(30) / 360)
    with localcontext() as ctx:
        ctx.prec = 1
        assert day_count(END, START, "30E/360") == -30
    assert day_count(date(2024, 2, 28), date(2024, 3, 1), "NL/365") == 1


def test_coupon_context_and_registered_names():
    ctx = DayCountContext(frequency=2, reference_start=START, reference_end=date(2027, 7, 1))
    assert year_fraction(START, date(2027, 7, 1), "ACT/ACT ICMA", context=ctx) == Decimal("0.5")
    for convention in DayCountRegistry().list_conventions():
        name = convention.convention_id
        options = {}
        if name.endswith("/N"):
            options["denominator"] = 368
        if name == "ACT/365L":
            options["frequency"] = 2
        if name == "ACT/ACT ICMA":
            options["context"] = ctx
        if name.startswith("BUS/"):
            options["calendar"] = BusinessDayCalendar()
        result = exposure(START, END, convention=name, **options)
        assert result.convention_days == day_count(START, END, name, **options)
        assert result.year_fraction == year_fraction(START, END, name, **options)


def test_registry_isolation_and_alias_collisions():
    registry = DayCountRegistry()
    custom = DayCountConvention("client:365", lambda a, b: Decimal((b - a).days) / 365)
    registry.register(custom, aliases=("desk",))
    assert registry.get("DESK") is custom
    assert year_fraction(START, END, "desk", registry=registry) == Decimal(31) / 365
    with pytest.raises(ValueError):
        registry.register(custom, aliases=("unregistered",))
    with pytest.raises(ValueError):
        registry.get("unregistered")
    with pytest.raises(ValueError):
        year_fraction(START, END, "desk")


@pytest.mark.parametrize("day, hours", [
    (date(2027, 3, 28), 23), (START, 24), (date(2027, 10, 31), 25),
])
def test_power_hours_and_resolved_schedule(day, hours):
    end = day + timedelta(days=1)
    profile = power.load_product("base", kind="baseload", weekdays=tuple(range(7)))
    result = exposure(start=day, end=end, basis="POWER_HOURS", calendar=MARKET, profile=profile)
    assert result.hours == hours
    assert result.elapsed_seconds == hours * 3600
    assert result.eligible_days == 1
    assert result.calendar_id == MARKET.convention_id
    assert result.calendar_version == "3"
    assert result.year_fraction is result.convention_days is result.weighted_exposure is None
    schedule = power.power_delivery(day.isoformat(), MARKET,
                                    context=PricingPeriodContext(KNOWN, KNOWN, strict=False))
    assert exposure(day, end, CountBasis.POWER_HOURS, calendar=schedule) == result


def test_profile_clipping_and_weights():
    start = datetime(2027, 1, 4, 7, tzinfo=UTC)
    end = start + timedelta(hours=3)
    peak = power.load_product("peak", kind="on_peak", weekdays=(0, 1, 2, 3, 4),
                              time_windows=((time(8), time(20)),))
    context = DayCountContext(calendar=MARKET, profile=peak)
    result = exposure(start, end, "POWER_HOURS", context=context,
                      weights={TimeInterval(start, end): 3})
    assert result.hours == 2
    assert result.weighted_exposure == 6
    assert exposure(start, end, "ELAPSED_HOURS").hours == 3
    schedule = power.power_delivery("2027-W01", MARKET,
                                    context=PricingPeriodContext(KNOWN, KNOWN, strict=False))
    assert exposure(start, end, "POWER_HOURS", calendar=schedule, profile=peak).hours == 2


def test_date_bases_and_session_hours():
    monday = date(2027, 1, 4)
    end = monday + timedelta(days=7)
    business = BusinessDayCalendar(holidays=frozenset({monday}))
    assert exposure(monday, end, "CALENDAR_DAYS").actual_days == 7
    assert exposure(monday, end, "BUSINESS_DAYS", calendar=business).eligible_days == 4
    slot = SessionTemplate("test", time(8), time(12))
    calendar = SessionCalendar("test", "UTC", (SessionSchedule((slot,)),))
    result = exposure(monday, monday + timedelta(days=1), "TRADING_HOURS", calendar=calendar)
    assert result.eligible_days == 1
    assert result.hours == 4
    assert result.calendar_id == "test"


def test_invalid_inputs():
    with pytest.raises(ValueError):
        exposure(START, END, "POWER_HOURS")
    with pytest.raises(ValueError):
        exposure(START, END, "GAS_FLOW_DAYS", calendar=MARKET)
    with pytest.raises(ValueError):
        exposure(START, END, "CALENDAR_DAYS", convention="ACT/360")
    with pytest.raises(ValueError):
        year_fraction(START, END, "ACT/360", denominator=365)
