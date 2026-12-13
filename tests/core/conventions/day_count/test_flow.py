from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.delivery_periods import delivery_schedule
from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.physical import gas_days, power_delivery
from commodex.core.calendar.types import TimeInterval, UTCTimestamp
from commodex.core.conventions.day_count import (
    FlowConvention, FlowExposure, FlowInterval, flow_exposure, flow_from_schedule,
)
from commodex.core.units import Q_
from commodex.core.units.temporal import (
    daily_flow_to_volume, monthly_quantity_to_total, power_to_energy,
)

KNOWN = UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC))
CONTEXT = PricingPeriodContext(KNOWN, KNOWN, strict=False)
META = dict(published_at=KNOWN, recorded_at=KNOWN, effective_from=date(2026, 1, 1))
DAY = date(2027, 3, 28)
NEXT = DAY + timedelta(days=1)


def slot(a, b):
    return FlowInterval(DAY, TimeInterval(
        datetime.combine(DAY, time(a), UTC), datetime.combine(DAY, time(b), UTC)
    ))


@pytest.mark.parametrize(("day", "hours"), [
    (date(2027, 3, 27), 23), (date(2027, 10, 30), 25),
])
def test_gas_day_and_units(day, hours):
    market = gas_days.european_gas_convention(**META)
    period = gas_days.gas_day(day, market, context=CONTEXT)
    result = flow_from_schedule(period, convention="gas")
    assert result.delivery_dates == (day,)
    assert result.flow_days("nominal") == 1
    assert result.flow_days("elapsed") == Decimal(hours) / 24
    assert result.elapsed_seconds == hours * 3600
    for unit in ("bbl", "MMBtu"):
        rate = Q_(24, unit + "/day")
        fixed = daily_flow_to_volume(rate, result, flow_basis="fixed_daily_allocation", target_unit=unit)
        constant = daily_flow_to_volume(rate, result, flow_basis="constant_flow_rate", target_unit=unit)
        assert fixed.magnitude == pytest.approx(24)
        assert constant.magnitude == pytest.approx(hours)


def test_end_label_is_preserved_across_midnight_and_dst():
    market = gas_days.north_american_gas_convention(
        "example", timezone="America/New_York", start_time=time(9), day_label="end", **META
    )
    label = date(2027, 3, 14)
    period = gas_days.gas_day(label, market, context=CONTEXT)
    result = flow_from_schedule(period, convention="gas", day_weights={label: 1})
    assert result.delivery_dates == (label,)
    assert result.delivery_hours == 23
    assert result.intervals[0].start.value.date() == label - timedelta(days=1)


def test_whole_operating_days_and_explicit_weighted_allocation():
    profile = flow_exposure(
        DAY, NEXT, convention="pipeline", permitted_dates=[DAY],
        day_start=time(6), day_weights={DAY: Decimal("0.75")},
    )
    assert profile.intervals[0].start.value.hour == 6
    assert daily_flow_to_volume(
        Q_(100, "bbl/day"), flow_basis="fixed_daily_allocation",
        delivery_days=profile.flow_days("weighted"), target_unit="bbl",
    ).magnitude == pytest.approx(75)


def test_power_schedule_preserves_settlement_slots():
    market = power_delivery.gb_settlement_convention(**META)
    schedule = power_delivery.power_delivery(DAY.isoformat(), market, context=CONTEXT)
    result = flow_from_schedule(schedule, interval_weights=[Fraction(1, 48)] * 46)
    assert result.convention is FlowConvention.POWER
    assert result.delivery_days == 1
    assert len(result.intervals) == 46
    assert result.flow_days("weighted") == Decimal(46) / 48
    assert power_to_energy(2, result).magnitude == 46
    with pytest.raises(ValueError, match="conflicts"):
        flow_from_schedule(schedule, convention="gas")


def test_labelled_month_and_charging_basis():
    market = gas_days.uk_gas_convention(**META)
    period = gas_days.gas_month(2027, 3, market, context=CONTEXT)
    result = flow_from_schedule(delivery_schedule(period), convention="gas")
    assert result.delivery_days == 31
    assert result.delivery_hours == 743
    assert result.charging_months == 1
    assert monthly_quantity_to_total(Q_(100, "t/month"), result, target_unit="t").magnitude == 100


def test_calendar_business_and_contract_eligibility():
    end = NEXT + timedelta(days=2)
    all_days = flow_exposure(DAY, end, timezone="Europe/London")
    assert all_days.nominal_flow_days == 3
    assert all_days.delivery_hours == 71
    calendar = BusinessDayCalendar(holidays={NEXT})
    business = flow_exposure(DAY, end, convention="business", calendar=calendar)
    assert business.delivery_dates == (NEXT + timedelta(days=1),)
    contract = flow_exposure(DAY, end, convention="contract", permitted_dates=[DAY, DAY, end])
    assert contract.delivery_dates == (DAY,)
    assert contract.charging_months is None
    with pytest.raises(ValueError):
        contract.flow_days("weighted")


@pytest.mark.parametrize("kind", [
    "production", "injection", "withdrawal", "pipeline", "loading", "discharge", "custom",
])
def test_split_operations_weights_and_rates(kind):
    records = [slot(1, 3), slot(5, 6)]
    result = FlowExposure(records, convention=kind, day_weights={DAY: Decimal("0.8")})
    assert result.nominal_flow_days == 1
    assert result.weighted_flow_days == Decimal("0.8")
    assert result.elapsed_day_equivalent == Decimal("0.125")
    assert result.elapsed_seconds == 10800
    assert daily_flow_to_volume(
        Q_(2, "t/hour"), result, flow_basis="constant_flow_rate", target_unit="t"
    ).magnitude == pytest.approx(6)
    assert daily_flow_to_volume(
        Q_(1, "m^3/second"), result, flow_basis="constant_flow_rate", target_unit="m^3"
    ).magnitude == pytest.approx(10800)


def test_invalid_or_missing_schedule_and_weights():
    with pytest.raises(ValueError, match="non-overlapping"):
        FlowExposure([slot(1, 4), slot(3, 5)])
    for kwargs in (dict(day_weights={}), dict(interval_weights=[]),
                   dict(interval_weights=[-1]), dict(charging_months=float("nan")),
                   dict(day_weights={DAY: 1}, interval_weights=[1])):
        with pytest.raises(ValueError):
            FlowExposure([slot(1, 2)], **kwargs)
    for kind in ("business", "contract", "gas", "power", "injection"):
        with pytest.raises(ValueError):
            flow_exposure(DAY, NEXT, convention=kind)
