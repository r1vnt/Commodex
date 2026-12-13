import json
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.physical import power_delivery as power
from commodex.core.calendar.types import UTCTimestamp
from commodex.core.units import Q_
from commodex.instruments import specifications as sp
from commodex.instruments.specifications import quantity as q


KNOWN = UTCTimestamp(datetime(2026, 1, 1, tzinfo=UTC))
CONTEXT = PricingPeriodContext(KNOWN, KNOWN, strict=False)
META = dict(published_at=KNOWN, recorded_at=KNOWN, effective_from=date(2026, 1, 1))


def delivery(day):
    return power.power_delivery(day, power.gb_settlement_convention(**META), context=CONTEXT)


def copper(**terms):
    return q.QuantitySpecification(q.LotSizeSpecification("fixed_quantity", 25, "tonne"), **terms)


def test_quantity_domain_separation():
    definition = q.ContractSizeSpecification(
        lots_per_contract=2, delivery_unit="tonne", display_unit="kg",
        settlement_unit="lb", measurement_unit="gram",
    )
    spec = copper(contract_size=definition)
    assert q.calculate_lot_size(spec.lot_size).magnitude == 25
    assert spec.quantity().magnitude == 50
    assert spec.quantity(contracts=3, measure="display").magnitude == 150000
    assert spec.quantity(measure="measurement").magnitude == 50000000
    assert q.calculate_notional(spec, 10, contracts=3) == 1500
    assert q.calculate_notional(spec, D(".01"), contracts=3, quantity_unit="kg") == 1500
    assert q.calculate_notional(spec, reference_price=-10, contracts=-3) == 1500
    assert q.calculate_notional(spec, 10, contracts=-3, gross=True) == 1500
    assert q.calculate_notional(spec, 10, currency="USD", target_currency="GBP",
                                fx_rates={"USD/GBP": D(".8")}) == 400
    assert q.calculate_value_change(spec, D(".5"), contracts=-2) == -50


@pytest.mark.parametrize("day,hours", [("2027-03-28", 23), ("2027-10-31", 25), ("2027-01-01", 24)])
def test_rate_and_daily_contracts(day, hours):
    from commodex.instruments.specifications import quotation

    schedule = delivery(day)
    lot = q.LotSizeSpecification("delivery_rate", 100, "MW", "MWh")
    spec = q.QuantitySpecification(lot, multiplier=q.ContractMultiplierSpecification("rate_duration"))
    assert spec.quantity(schedule=schedule).magnitude == 100 * hours
    assert q.calculate_notional(spec, 3, contracts=2, schedule=schedule) == 600 * hours
    assert q.calculate_value_change(spec, D(".01"), schedule=schedule) == hours
    grid = quotation.TickSizeSpecification(D(".01"), "GBP/MWh", "GBP")
    assert quotation.calculate_tick_value(grid, spec.quantity(schedule=schedule)) == hours
    daily = q.LotSizeSpecification("delivery_rate", 240, "bbl/day", "bbl")
    assert daily.resolve(schedule=schedule).magnitude == 10 * hours
    fixed = replace(daily, fixed_daily_allocation=True)
    assert fixed.resolve(schedule=schedule).magnitude == 240


def test_profiles_and_interval_alignment():
    schedule = delivery("2027-03-28")
    profile = q.QuantityProfile("swing", minimum=10, maximum=25)
    lot = q.LotSizeSpecification("profiled_rate", unit="MW", output_unit="MWh", profile=profile)
    values = [10, 20] * 23
    assert lot.resolve(schedule=schedule, values=values).magnitude == 345
    with pytest.raises(ValueError, match="interval"):
        lot.resolve(schedule=schedule, values=values[:-1])
    with pytest.raises(ValueError, match="limit"):
        lot.resolve(schedule=schedule, values=[26] * 46)
    metered = replace(lot, profile=q.QuantityProfile("metered", interval_amounts=True), unit="MWh")
    assert metered.resolve(schedule=schedule, values=values).magnitude == 690
    readings = {slot.interval: value for slot, value in zip(schedule.intervals, values, strict=True)}
    assert metered.resolve(schedule=schedule, values=readings).magnitude == 690
    for kind in ("shaped", "nomination_based", "custom"):
        assert q.calculate_profile_quantity(q.QuantityProfile(kind), schedule, values,
                                            unit="MW", output_unit="MWh").magnitude == 345


def test_calendar_product_selection():
    market = power.example_peakload_convention(timezone="UTC", **META)
    schedule = power.power_delivery("2027-W01", market, context=CONTEXT)
    profile = q.QuantityProfile("peakload")
    lot = q.LotSizeSpecification("delivery_rate", 2, "MW", "MWh", profile)
    assert lot.resolve(schedule=schedule).magnitude == 120
    with pytest.raises(ValueError, match="peakload"):
        lot.resolve(schedule=delivery("2027-01-01"))


def test_seasonal_rate_bands_cover_calendar_period():
    from datetime import timedelta

    from commodex.core.calendar.physical import gas_days
    from commodex.core.calendar.tenors import SeasonDefinition
    from commodex.core.calendar.types import TimeInterval

    season = SeasonDefinition("test.summer", "SUMMER", 4, 1, 9, 30, False)
    market = gas_days.uk_gas_convention(seasons=(season,), **META)
    period = gas_days.gas_season(2027, "SUMMER", market, context=CONTEXT)
    split = period.start + timedelta(hours=36)
    bands = {TimeInterval(period.start, split): 10, TimeInterval(split, period.end): 20}
    profile = q.QuantityProfile("seasonal")
    lot = q.LotSizeSpecification("profiled_rate", unit="MW", output_unit="MWh", profile=profile)
    assert lot.resolve(schedule=period, values=bands).magnitude == 360 + (183 * 24 - 36) * 20
    bands.pop(TimeInterval(period.start, split))
    with pytest.raises(ValueError, match="cover"):
        lot.resolve(schedule=period, values=bands)


def test_resolved_weekend_and_offpeak():
    from datetime import time

    from commodex.core.calendar.delivery_periods import delivery_schedule

    market = power.gb_settlement_convention(**META)
    base = power.power_delivery("2027-W01", market, context=CONTEXT).period
    weekend = power.load_product("wknd", kind="weekend", weekdays=(5, 6))
    schedule = delivery_schedule(base, profile=weekend)
    profile = q.QuantityProfile("weekend", calendar_profile_id="wknd")
    lot = q.LotSizeSpecification("delivery_rate", 1, "MW", "MWh", profile)
    assert lot.resolve(schedule=schedule).magnitude == 48
    peak = power.load_product("peak", kind="peakload", weekdays=(0, 1, 2, 3, 4),
                              time_windows=((time(8), time(20)),))
    offpeak = power.offpeak_complement(market, peak)
    off = power.power_delivery("2027-W01", offpeak, context=CONTEXT)
    assert replace(lot, profile=q.QuantityProfile("off_peak")).resolve(schedule=off).magnitude == 108


def test_variable_custom_index_and_entitlement():
    for model in ("custom", "variable_quantity"):
        spec = q.LotSizeSpecification(model, unit="kg", variable=q.VariableQuantity("input", 0, 50))
        assert spec.resolve(inputs={"input": 42}).magnitude == 42
        for inputs in (None, {"input": -1}, {"input": 51}):
            with pytest.raises(ValueError):
                spec.resolve(inputs=inputs)
    index = q.QuantitySpecification(q.LotSizeSpecification("index_multiplier", 10, "USD"))
    assert q.calculate_value_change(index, 5, contracts=3) == 150
    assert q.calculate_notional(index, 5, target_currency="EUR", fx_rates={"USD/EUR": D(".9")}) == 45
    certificates = q.LotSizeSpecification("entitlement", 10, "renewable_energy_certificate")
    assert certificates.resolve().magnitude == 10


def test_multiplier_and_formula():
    for kind in ("fixed_quantity", "monetary", "index_point"):
        spec = copper(multiplier=q.ContractMultiplierSpecification(kind, 25))
        assert q.calculate_notional(spec, 10) == 250
    percentage = q.ContractMultiplierSpecification("percentage", 10, includes_contract_size=False)
    assert q.calculate_notional(copper(multiplier=percentage), 10) == 25
    formula = q.ContractMultiplierSpecification("formula", formula=q.VariableQuantity("adjusted"))
    assert q.calculate_notional(copper(multiplier=formula), 10, inputs={"adjusted": 20}) == 200
    with pytest.raises(ValueError):
        copper(multiplier=q.ContractMultiplierSpecification("rate_duration"))


def test_basket_and_leg_notionals():
    a = q.BasketComponent("metal", 3, "tonne")
    b = q.BasketComponent("power", 2, "MWh")
    basket = q.LotSizeSpecification("basket", basket=[a, b])
    spec = q.QuantitySpecification(basket, multiplier=q.ContractMultiplierSpecification("basket"))
    prices = {"metal": 10, "power": -5}
    assert q.calculate_notional(spec, prices) == 20
    assert q.calculate_notional(spec, prices, gross=True) == 40
    assert q.calculate_value_change(spec, prices, contracts=-2) == -40
    with pytest.raises(ValueError):
        q.calculate_notional(spec, 10)
    legs = [q.NotionalLeg("A", 100, "USD"), q.NotionalLeg("B", -60, "EUR")]
    fx = dict(target_currency="EUR", fx_rates={"USD/EUR": D(".9")})
    assert q.leg_notionals(legs, **fx) == {"A": 90, "B": -60}
    assert q.aggregate_notional(legs, **fx) == 30
    assert q.aggregate_notional(legs, gross=True, **fx) == 150


def test_trade_size_and_nomination():
    trades = q.TradeSizeSpecification(
        minimum=D(".25"), maximum=10, increment=D(".25"), whole_lots=False,
        minimum_block=5, minimum_spread=2, market_id="A",
    )
    spec = copper(trade_size=trades)
    spec.validate_trade(D(".75"), market_id="A")
    for size, options in [(11, {}), (D(".1"), {}), (D(".3"), {}), (4, {"block": True}),
                          (1, {"spread": True})]:
        with pytest.raises(ValueError):
            spec.validate_trade(size, market_id="A", **options)
    with pytest.raises(ValueError):
        spec.validate_trade(2, market_id="B")
    with pytest.raises(ValueError, match="Whole"):
        replace(trades, whole_lots=True).validate(D(".5"), market_id="A")
    replace(trades, whole_lots=True).validate(D(".5"), lots_per_contract=2, market_id="A")
    limits = q.DeliveryQuantityLimits("tonne", 10, 100)
    limits.validate(Q_(10000, "kg"), previously_nominated=90)
    with pytest.raises(ValueError):
        limits.validate(11, previously_nominated=90)
    with pytest.raises(ValueError):
        limits.validate(9)


def test_cargo_tolerance_and_adjustment():
    rule = q.QuantityToleranceRule.symmetric_percentage(D(".05"), quantity_unit="tonne",
                                                       option_holder="buyer")
    tolerance = q.QuantityToleranceSpecification(rule, "cargo")
    result = tolerance.bounds(50000)
    assert (result.min_quantity, result.max_quantity) == (47500, 52500)
    assert result.option_holder == q.QuantityToleranceOptionHolder.BUYER
    assert tolerance.evaluate(50000, 47500).within_tolerance
    assert not tolerance.evaluate(50000, 52501).within_tolerance
    adjusted = replace(tolerance, quality_factor=q.VariableQuantity("quality"))
    assert adjusted.bounds(50000, inputs={"quality": D(".9")}).nominal_quantity == 45000
    for scope in q.ToleranceScope:
        rule = q.QuantityToleranceRule.absolute(under_quantity=2, over_quantity=3, option_holder="mutual")
        result = q.QuantityToleranceSpecification(rule, scope).bounds(100)
        assert (result.min_quantity, result.max_quantity) == (98, 103)


def test_product_roundtrip_and_override():
    qty = copper(
        measurement_basis=q.MeasurementBasisConvention("net", "tonne"),
        tolerances=[q.QuantityToleranceSpecification(q.QuantityToleranceRule.absolute(under_quantity=1))],
        delivery_limits=q.DeliveryQuantityLimits("tonne", 1, 100),
    )
    spec = sp.ProductSpecification(
        specification_id="copper", product_id="forward", version="1", commodity_id="copper",
        instrument_type="forward", name="Copper", market_type="otc", quantity=qty,
        quotation={"unit": "USD/tonne"}, settlement={"type": "cash"}, lifecycle={"term": "month"},
    )
    decoded = sp.ProductSpecification.from_dict(json.loads(json.dumps(spec.to_dict())))
    assert decoded == spec
    assert decoded.fingerprint() == spec.fingerprint()
    override = sp.SpecificationOverride(spec.reference, "test", {"quantity": copper()}, "terms")
    assert spec.with_override(override).quantity == copper()
    assert spec.quantity == qty
