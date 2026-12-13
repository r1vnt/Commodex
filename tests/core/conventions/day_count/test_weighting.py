from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.exceptions import UnconfirmedCalendarError
from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.physical import power_delivery as power
from commodex.core.calendar.sessions import SessionCalendar, SessionSchedule, SessionTemplate
from commodex.core.calendar.trading_days import TradingDayPolicy
from commodex.core.calendar.types import DateRange, UTCTimestamp
from commodex.core.conventions.day_count import (
    WeightingMethod, delivery_hour_weighted_average, exposure_weighted_average,
    exposure_weights, flow_exposure, normalise_weights, weighted_average,
)


def test_equal_and_raw_weights():
    assert weighted_average([-10, 20]) == 5
    assert weighted_average([-10, 20, 99], [1, 2, 0]) == 10
    assert normalise_weights([1, 3]) == (Decimal("0.25"), Decimal("0.75"))
    assert exposure_weighted_average([1, 3], [10, 300], "equal") == 2
    assert weighted_average([1, 5], [Fraction(1, 3), 1]) == 4


@pytest.mark.parametrize("method", [
    "market_volume", "physical_volume", "contractual_quantity", "flow_weighted", "custom",
])
def test_integrated_amounts(method):
    assert exposure_weighted_average([10, 30], [3, 1], method) == 15


def test_custom_measure():
    assert exposure_weighted_average(
        [20, 40], ["light", "heavy"], "custom", custom_measure={"light": 1, "heavy": 3}.get
    ) == 35


def test_calendar_business_and_trading_days():
    friday = date(2027, 1, 1)
    monday = date(2027, 1, 4)
    spans = [DateRange(friday, monday), DateRange(monday, date(2027, 1, 6))]
    business = BusinessDayCalendar(holidays={friday})
    exchange = SessionCalendar("test", "UTC", (SessionSchedule((
        SessionTemplate("am", time(8), time(10)), SessionTemplate("pm", time(12), time(16)),
    )),))
    assert exposure_weights(spans, WeightingMethod.CALENDAR_DAYS) == (3, 2)
    assert exposure_weights(spans, "business_days", calendar=business) == (0, 2)
    with pytest.raises(UnconfirmedCalendarError):
        exposure_weights(spans, "trading_days", calendar=exchange)
    policy = TradingDayPolicy(allow_projected=True)
    assert exposure_weights(spans, "trading_days", calendar=exchange, trading_policy=policy) == (1, 2)
    with pytest.raises(ValueError, match="calendar"):
        exposure_weights(spans, "business_days")


def test_flow_basis_is_explicit():
    days = [
        flow_exposure(d, d + timedelta(days=1), timezone="Europe/London", day_weights={d: w})
        for d, w in [(date(2027, 3, 27), 1), (date(2027, 3, 28), 3)]
    ]
    with pytest.raises(ValueError, match="flow_mode"):
        exposure_weights(days, "flow_weighted")
    assert exposure_weighted_average([0, 47], days, "flow_weighted", flow_mode="nominal") == Decimal("23.5")
    assert exposure_weighted_average([0, 47], days, "flow_weighted", flow_mode="elapsed") == 23
    assert exposure_weighted_average([0, 40], days, "flow_weighted", flow_mode="weighted") == 30
    assert exposure_weights(days, "delivery_hours") == (24, 23)


@pytest.mark.parametrize(("month", "transition", "hours"), [(3, 28, 23), (10, 31, 25)])
def test_constant_mw_monthly_power_price(month, transition, hours):
    known = UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC))
    context = PricingPeriodContext(known, known, strict=False)
    market = power.gb_settlement_convention(
        published_at=known, recorded_at=known, effective_from=date(2026, 1, 1)
    )
    schedule = power.power_delivery(f"2027-{month:02}", market, context=context)
    prices = {date(2027, month, d): 100 if d == transition else 0 for d in range(31, 0, -1)}
    expected = Decimal(100 * hours) / (30 * 24 + hours)
    assert delivery_hour_weighted_average(prices, schedule) == expected
    assert delivery_hour_weighted_average(prices, schedule.period) == expected
    assert weighted_average(prices.values()) != expected
    del prices[date(2027, month, transition)]
    with pytest.raises(ValueError, match="Missing price"):
        delivery_hour_weighted_average(prices, schedule)


@pytest.mark.parametrize("bad", [[0, 0], [1, -1], [1], [1, float("nan")], [1, True]])
def test_invalid_weights(bad):
    with pytest.raises((TypeError, ValueError)):
        weighted_average([2, 4], bad)
