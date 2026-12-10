"""Calendar measures feed dimensional unit conversions without financial conventions."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import commodex.core.units as units
from commodex.core.calendar.durations import (
    business_day_count,
    calendar_day_count,
    delivery_day_count,
    delivery_duration,
    elapsed_hours,
    trading_day_count,
)
from commodex.core.calendar.intervals import monthly_date_ranges, partition
from commodex.core.calendar.types import DateRange, TimeInterval


START = date(2026, 1, 5)
END = date(2026, 1, 12)


def test_calendar_counts_and_elapsed_duration_convert_as_dimensional_inputs():
    calendar = SimpleNamespace(
        is_business_day=lambda day: day.weekday() < 5,
        is_trading_day=lambda day: day.weekday() in {0, 2, 4},
        is_delivery_day=lambda day: True,
    )
    dates = DateRange(START, END)

    assert (units.Q_(1, "bbl/day") * units.Q_(calendar_day_count(dates), "day")).to("bbl").magnitude == 7
    assert (units.Q_(2, "MWh_e/day") * units.Q_(business_day_count(dates, calendar=calendar), "day")).to("MWh_e").magnitude == 10
    assert (units.Q_(1, "MWh_e/day") * units.Q_(trading_day_count(dates, calendar=calendar), "day")).to("MWh_e").magnitude == 3
    assert (units.Q_(1, "bbl/day") * units.Q_(delivery_day_count(dates, calendar=calendar), "day")).to("bbl").magnitude == 7

    start = datetime(2026, 1, 5, tzinfo=timezone.utc)
    elapsed = elapsed_hours(start, start + timedelta(hours=5, minutes=30))
    assert (units.Q_(2, "MW_e") * units.Q_(elapsed, "hour")).to("MWh_e").magnitude == 11


def test_month_and_remaining_period_counts_apply_daily_capacity():
    span = DateRange(date(2026, 1, 15), date(2026, 3, 1))
    months = monthly_date_ranges(span)
    assert months == (
        DateRange(date(2026, 1, 15), date(2026, 2, 1)),
        DateRange(date(2026, 2, 1), date(2026, 3, 1)),
    )
    daily_capacity = units.Q_(3, "MWh_e/day")
    monthly_outputs = tuple(
        (daily_capacity * units.Q_(calendar_day_count(month), "day")).to("MWh_e").magnitude
        for month in months
    )
    assert monthly_outputs == (51, 84)

    remaining = DateRange(date(2026, 2, 1), date(2026, 3, 1))
    assert (daily_capacity * units.Q_(calendar_day_count(remaining), "day")).to("MWh_e").magnitude == 84


def test_eligible_delivery_time_and_subdivision_conserve_energy():
    start = datetime(2026, 1, 5, tzinfo=timezone.utc)
    domain = TimeInterval(start, start + timedelta(hours=6))
    eligible = TimeInterval(start + timedelta(hours=1), start + timedelta(hours=5))
    delivered_hours = delivery_duration(domain, intervals=[eligible]).total_seconds() / 3600
    assert (units.Q_(2, "MW_e") * units.Q_(delivered_hours, "hour")).to("MWh_e").magnitude == 8

    pieces = partition(domain, timedelta(hours=2))
    allocated = sum((
        (units.Q_(2, "MW_e") * units.Q_(elapsed_hours(piece), "hour")).to("MWh_e")
        for piece in pieces
    ), units.Q_(0, "MWh_e"))
    assert len(pieces) == 3
    assert allocated.to("MWh_e").magnitude == 12
