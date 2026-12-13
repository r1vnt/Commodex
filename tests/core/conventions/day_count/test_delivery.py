from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar.delivery_periods import delivery_schedule
from commodex.core.calendar.periods.arithmetic import clip_period
from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.physical import gas_days, power_delivery as power
from commodex.core.calendar.tenors import SeasonDefinition
from commodex.core.calendar.types import DateRange, DeliveryPeriod, TimeInterval, UTCTimestamp
from commodex.core.conventions import day_count as dc

KNOWN = UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC))
CONTEXT = PricingPeriodContext(KNOWN, KNOWN, strict=False)
META = dict(published_at=KNOWN, recorded_at=KNOWN, effective_from=date(2026, 1, 1))
START = datetime(2027, 1, 4, tzinfo=UTC)


def span(a, b):
    return TimeInterval(START + timedelta(hours=a), START + timedelta(hours=b))


def test_peak_and_offpeak_from_calendar():
    market = power.create_power_convention("test", timezone="UTC", **META)
    load = power.load_product(
        "weekday", kind="on_peak", weekdays=(0, 1, 2, 3, 4),
        time_windows=((time(8), time(20)),),
    )
    base, peak, off = [
        power.power_delivery("2027-W01", profile, context=CONTEXT)
        for profile in (market, power.with_load_product(market, load),
                        power.offpeak_complement(market, load))
    ]
    assert dc.count_delivery_hours(base) == 168
    assert dc.count_delivery_days(peak) == 5
    assert dc.count_delivery_hours(peak) == 60
    assert dc.count_delivery_hours(off) == 108
    assert dc.calculate_delivery_fraction(base, peak) == Decimal(60) / 168
    assert dc.calculate_delivery_fraction(base, off) == Decimal(108) / 168
    assert dc.count_delivery_hours(delivery_schedule(peak.period)) == 60


def test_weekend_weekday_and_explicit_holiday_mask():
    market = power.gb_settlement_convention(**META)
    period = power.power_delivery("2027-W01", market, context=CONTEXT).period
    weekend = delivery_schedule(period, weekdays=(5, 6))
    weekday = delivery_schedule(period, weekdays=(0, 1, 2, 3, 4))
    assert dc.count_delivery_days(weekend) == 2
    assert dc.count_delivery_hours(weekday) == 120
    assert dc.count_delivery_days(weekday, eligible=span(24, 48)) == 1
    assert dc.count_delivery_hours(weekend, eligible=span(24, 48)) == 0


def test_dst_slots_and_operational_dates():
    market = power.gb_settlement_convention(**META)
    spring = power.power_delivery("2027-03-28", market, context=CONTEXT)
    assert dc.count_delivery_intervals(spring) == 46
    assert dc.count_delivery_intervals(spring.period, resolution=timedelta(hours=1)) == 23
    assert dc.count_delivery_minutes(spring) == 1380
    assert dc.count_delivery_days(spring) == 1
    gas = gas_days.gas_day(date(2027, 10, 30), gas_days.uk_gas_convention(**META), context=CONTEXT)
    assert dc.count_delivery_days(gas) == 1
    assert dc.count_delivery_hours(gas) == 25
    raw = DeliveryPeriod(DateRange(date(2027, 10, 30), date(2027, 11, 1)), timezone="Europe/London")
    assert dc.count_delivery_days(raw) == 2
    assert dc.count_delivery_hours(raw) == 49


def test_calendar_season_and_clipped_delivery_period():
    season = SeasonDefinition("test.summer", "SUMMER", 4, 1, 9, 30, False)
    convention = gas_days.uk_gas_convention(seasons=(season,), **META)
    full = gas_days.gas_season(2027, "SUMMER", convention, context=CONTEXT)
    cutoff = full.start + timedelta(hours=36)
    partial = clip_period(full, full.start, cutoff)
    assert dc.count_delivery_days(full) == 183
    assert dc.count_delivery_hours(partial) == 36
    expected = Decimal(36) / (183 * 24)
    assert dc.calculate_delivery_fraction(full, partial) == expected
    assert dc.calculate_delivery_fraction(full, window=TimeInterval(full.start, cutoff)) == expected
    assert dc.calculate_elapsed_delivery_fraction(full, cutoff) == expected


def test_interruptions_and_partial_progress():
    contract = DeliveryPeriod(span(0, 10))
    masks = dict(interruptions=[span(3, 4), span(3.5, 5)])
    assert dc.count_delivery_hours(contract, **masks) == 8
    assert dc.count_delivery_minutes(contract, window=span(2.5, 5.25), **masks) == 45
    assert dc.calculate_delivery_fraction(contract, window=span(-1, 4), **masks) == Decimal("0.375")
    for hour, elapsed in [(-1, 0), (3, 3), (4, 3), (5, 3), (8, 6), (12, 8)]:
        instant = START + timedelta(hours=hour)
        assert dc.calculate_elapsed_delivery_fraction(contract, instant, **masks) == Decimal(elapsed) / 8
        assert dc.calculate_remaining_delivery_fraction(contract, instant, **masks) == Decimal(8-elapsed) / 8
    with pytest.raises(ValueError, match="positive"):
        dc.calculate_elapsed_delivery_fraction(contract, START, eligible=[])


def test_shape_clips_within_slots_and_preserves_weights():
    market = power.gb_settlement_convention(**META)
    schedule = power.power_delivery("2027-01-04", market, context=CONTEXT)
    filters = dict(window=span(0, 1), interruptions=span(0.125, 0.25))
    assert dc.count_delivery_intervals(schedule, **filters) == 2
    weighted = dc.calculate_weighted_delivery_exposure
    assert weighted(schedule, [2, 4] + [0] * 46, **filters) == Decimal("2.75")
    assert weighted(schedule, {span(0.5, 1): 4, span(0, 0.5): 2}, **filters) == Decimal("2.75")
    with pytest.raises(ValueError, match="cover"):
        weighted(schedule, {span(0, 0.5): 1}, **filters)
    with pytest.raises(ValueError, match="Overlapping"):
        weighted(schedule, {span(0, 1): 2, span(0.5, 1): 1})
    with pytest.raises(ValueError):
        weighted(schedule, [1])
    with pytest.raises(ValueError):
        weighted(schedule, [-1] * 48)
