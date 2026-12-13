from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar import pricing_periods as pricing
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.composite_calendars import (
    CalendarComponent, CalendarDateBasis, combine_calendars,
)
from commodex.core.calendar.exceptions import IncompatibleIntervalError
from commodex.core.calendar.physical import gas_days, power_delivery as power
from commodex.core.calendar.types import DateRange, DeliveryPeriod, TimeInterval, UTCTimestamp
from commodex.core.conventions import day_count as dc

MON = date(2027, 1, 4)
TUE = date(2027, 1, 5)
WED = date(2027, 1, 6)
KNOWN = UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC))
META = dict(published_at=KNOWN, recorded_at=KNOWN, effective_from=date(2026, 1, 1))
CTX = pricing.PricingPeriodContext(KNOWN, KNOWN, strict=False)


def at(hour):
    return datetime.combine(MON, time(hour), UTC)


def span(start, end):
    return TimeInterval(at(start), at(end))


def test_joint_business_schedules():
    a = BusinessDayCalendar(holidays={MON})
    b = BusinessDayCalendar(holidays={TUE})
    joint = combine_calendars(
        "joint", [CalendarComponent("A", "1", a), CalendarComponent("B", "1", b)],
        date_basis=CalendarDateBasis("UTC"),
    )
    end = MON + timedelta(days=7)
    combined = dc.business_day_schedule(MON, end, calendar=joint)
    first = dc.business_day_schedule(MON, end, calendar=a)
    second = dc.business_day_schedule(MON, end, calendar=b)
    assert dc.intersect_schedules(first, second) == combined
    assert dc.aggregate_schedule(combined, unit="days") == 3
    assert dc.aggregate_schedule(dc.union_schedules(first, second), unit="days") == 5


def test_peak_hours_without_local_holiday():
    market = power.create_power_convention("power", timezone="Europe/London", **META)
    peak = power.load_product(
        "peak", kind="on_peak", weekdays=(0, 1, 2, 3, 4), time_windows=((time(8), time(20)),)
    )
    schedule = power.power_delivery("2027-W01", power.with_load_product(market, peak), context=CTX)
    holiday = dc.date_schedule([TUE], timezone="Europe/London")
    active = dc.exclude_schedule(schedule, holiday)
    assert dc.aggregate_schedule(active, unit="hours") == 48
    with pytest.raises(IncompatibleIntervalError):
        dc.exclude_schedule(schedule, dc.date_schedule([TUE]))


def test_assessment_intersection_uses_assessment_not_release_date():
    profile = pricing.PricingPeriodProfile("test", "UTC", **META)
    context = pricing.PricingPeriodContext(KNOWN, KNOWN, strict=False, period_profile=profile)
    period = pricing.resolve_pricing_period("2027-01-04", context=context)
    observations = dc.assessment_exposure(
        [dc.ScheduledAssessment("A", MON), dc.ScheduledAssessment("A", TUE)],
        [dc.AssessmentPublication("A", MON, WED), dc.AssessmentPublication("A", TUE, WED)],
        as_of=WED,
    )
    result = dc.intersect_schedules(observations, dc.period_date_schedule(period))
    assert result == dc.date_schedule([MON])


def test_maintenance_holes_segments_and_weights():
    operations = dc.operational_exposure(MON, TUE, basis="terminal", permitted_dates=[MON])
    shifts = dc.union_schedules(span(8, 14), span(12, 17))
    eligible = dc.exclude_schedule(dc.intersect_schedules(operations, shifts), span(11, 12))
    assert dc.aggregate_schedule(eligible, unit="hours") == 8
    cuts = [at(10), at(11), at(12)]
    assert dc.segment_schedule(eligible, cuts) == (span(8, 10), span(10, 11), span(12, 17))
    assert dc.weight_schedule(eligible, [1, 0.5, 2], boundaries=cuts, unit="hours") == Decimal("12.5")
    with pytest.raises(ValueError):
        dc.weight_schedule(eligible, [1], unit="hours")
    with pytest.raises(ValueError):
        dc.weight_schedule(eligible, [1, -1], unit="hours")


def test_gas_contract_clips_without_relabelling():
    day = date(2027, 3, 27)
    period = gas_days.gas_day(day, gas_days.uk_gas_convention(**META), context=CTX)
    flow = dc.flow_from_schedule(period, convention="gas")
    contract = DeliveryPeriod(TimeInterval(period.end - timedelta(hours=2), period.end))
    result = dc.restrict_flow(flow, contract)
    assert result.delivery_dates == (day,)
    assert result.delivery_hours == 2
    assert dc.restrict_flow(flow, DateRange(day, day + timedelta(days=1))).delivery_hours == 23
    assert dc.restrict_flow(flow, DateRange(MON, WED)).delivery_days == 0


def test_date_segments_and_overlapping_aggregate():
    full = DateRange(MON, WED)
    assert dc.aggregate_schedule([full, full], unit="days") == 2
    assert dc.weight_schedule(full, [1, 2], unit="days", boundaries=TUE) == 3
    with pytest.raises(ValueError):
        dc.aggregate_schedule(full, unit="hours")


def test_segmented_schedule_retains_adjacent_rate_changes():
    segments = dc.segment_schedule(span(8, 16), at(10))
    assert dc.weight_schedule(segments, [1, 2], unit="hours") == 14
    with pytest.raises(ValueError, match="disjoint"):
        dc.weight_schedule([span(8, 12), span(10, 16)], [1, 2], unit="hours")
