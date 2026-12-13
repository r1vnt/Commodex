from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.physical.gas_days import create_gas_convention
from commodex.core.calendar.physical.shipping_windows import resolve_shipping_window, shipping_window
from commodex.core.calendar.types import TimeInterval, UTCTimestamp
from commodex.core.conventions.day_count import (
    FlowExposure, FlowInterval, OperationalBasis, OperationalPolicy, count_operational_days,
    laytime_exposure, operational_exposure, operational_from_schedule,
)


SAT = date(2027, 1, 2)
SUN = date(2027, 1, 3)
MON = date(2027, 1, 4)
TUE = date(2027, 1, 5)


def span(start, end):
    midnight = datetime.combine(MON, time(), UTC)
    return TimeInterval(midnight + timedelta(hours=start), midnight + timedelta(hours=end))


@pytest.mark.parametrize("basis", list(OperationalBasis))
def test_operational_basis_respects_explicit_dates(basis):
    exposure = operational_exposure(SAT, TUE, basis=basis, permitted_dates=[SAT, MON])
    assert exposure.basis is basis
    assert exposure.operating_dates == (SAT, MON)
    assert exposure.operational_days == 2
    assert exposure.operating_hours == 48


def test_banking_holidays_and_exceptional_openings():
    calendar = BusinessDayCalendar(holidays={MON}, working_days={SAT})
    assert count_operational_days(SAT, TUE, basis="banking", calendar=calendar) == 1
    with pytest.raises(ValueError, match="calendar"):
        count_operational_days(SAT, TUE, basis="banking")


@pytest.mark.parametrize(("sundays", "holidays", "days"), [
    (True, True, 3), (True, False, 2), (False, True, 2), (False, False, 1),
])
def test_laytime_calendar_terms(sundays, holidays, days):
    policy = OperationalPolicy(include_sundays=sundays, include_holidays=holidays)
    result = laytime_exposure(SAT, TUE, policy=policy, holidays=[MON])
    assert result.operational_days == days
    assert result.operating_hours == 24 * days


@pytest.mark.parametrize(("mode", "expected"), [
    ("prorate", Decimal("0.625")), ("include", 1), ("exclude", 0),
])
def test_split_shifts_overlapping_reports_and_partial_policy(mode, expected):
    schedule = FlowExposure([FlowInterval(MON, span(8, 12)), FlowInterval(MON, span(13, 17))])
    result = operational_from_schedule(
        schedule, basis="loading", policy=OperationalPolicy(partial_days=mode),
        interruptions=[span(9, 11)], weather_interruptions=[span(10, 13)],
    )
    assert result.operating_hours == 5
    assert result.operational_days == expected
    assert result.days[0].scheduled_duration == timedelta(hours=8)
    assert result.days[0].eligible_intervals == (span(8, 9), span(13, 17))


def test_weather_and_partial_window():
    kwargs = dict(basis="weather_working", window=span(6, 18), weather_interruptions=[span(0, 9)])
    assert operational_exposure(MON, TUE, **kwargs).operating_hours == 9
    result = operational_exposure(MON, TUE, policy=OperationalPolicy(exclude_weather=False), **kwargs)
    assert result.operational_days == Decimal("0.5")
    assert result.operating_hours == 12
    assert laytime_exposure(MON, TUE, interruptions=[span(0, 24)]).operating_dates == ()


def test_calendar_shipping_window_and_fixed_24_hour_basis():
    known = UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC))
    metadata = dict(published_at=known, recorded_at=known, effective_from=date(2026, 1, 1))
    convention = create_gas_convention(
        "PORT", timezone="Europe/London", start_time=time(), system_id="PORT", **metadata
    )
    window = shipping_window(
        "cargo", kind="discharge", terminal_id="port", start_date=date(2027, 3, 28),
        end_date=date(2027, 3, 29), convention=convention, **metadata,
    )
    resolved = resolve_shipping_window(
        window, terminal_id="port", context=PricingPeriodContext(known, known, strict=False),
    )
    result = operational_from_schedule(resolved, basis="discharge")
    assert result.operational_days == 1
    assert result.operating_hours == 23
    fixed = operational_from_schedule(
        resolved, basis="laytime", policy=OperationalPolicy(standard_day=timedelta(days=1))
    )
    assert fixed.operational_days == Decimal(23) / 24


def test_invalid_terms():
    with pytest.raises(ValueError, match="holidays"):
        laytime_exposure(MON, TUE, policy=OperationalPolicy(include_holidays=False))
    with pytest.raises(ValueError, match="standard_day"):
        OperationalPolicy(standard_day=timedelta())
    with pytest.raises(ValueError, match="Interruptions"):
        laytime_exposure(MON, TUE, weather_interruptions=[span(4, 4)])
