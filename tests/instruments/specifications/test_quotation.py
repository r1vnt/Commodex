from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from commodex.core.conventions import EffectivePeriod
from commodex.instruments.specifications import quotation as q


def tick(step="0.01", **options):
    return q.TickSizeSpecification(D(step) if step else None, "USD/bbl", "USD", **options)


def table():
    return q.TickTable([
        q.TickBand(tick(), upper=0),
        q.TickBand(tick("0.005"), 0, 10),
        q.TickBand(tick(), 10, 100),
        q.TickBand(tick("0.05"), 100),
    ])


def test_fixed_offset_and_unrestricted():
    grid = tick("0.1", grid_origin=D("0.025"))
    assert q.price_to_ticks(D("-0.075"), grid) == -1
    assert q.round_to_tick(D("0.075"), grid) == D("0.125")
    assert q.round_to_tick(D("0.075"), grid, mode="half_even") == D("0.025")
    assert q.ticks_to_price(-2, grid) == D("-0.175")
    assert q.floor_to_tick(0, grid) == D("-0.075")
    assert q.ceil_to_tick(0, grid) == D("0.025")
    with pytest.raises(ValueError):
        q.price_to_ticks(0, grid)
    free = tick(None)
    assert q.is_valid_tick_price(D("0.000001"), free)
    assert q.round_to_tick(D("12.3"), free) == D("12.3")
    assert q.get_tick_size(free) is None
    for operation in (q.next_valid_price, q.previous_valid_price, q.price_to_ticks):
        with pytest.raises(ValueError):
            operation(1, free)
    for bad in ["0", "-1", "NaN", "Infinity"]:
        with pytest.raises(ValueError):
            tick(bad)


def test_variable_tick_grid_in_both_directions():
    grid = table()
    q.validate_tick_grid(grid)
    assert q.get_tick_size(grid, 0) == D(".005")
    assert q.get_tick_size(grid, 10) == D(".01")
    assert q.get_tick_size(grid, 100) == D(".05")
    assert q.previous_valid_price(0, grid) == D("-.01")
    assert q.previous_valid_price(10, grid) == D("9.995")
    assert q.next_valid_price(100, grid) == D("100.05")
    assert q.round_to_tick(D("9.998"), grid) == 10
    assert q.round_to_tick(D("-.005"), grid) == D("-.01")
    for i in (-10**8, -2, -1, 0, 1, 1999, 2000, 2001, 10999, 11000, 11001, 10**8):
        p = q.ticks_to_price(i, grid)
        assert q.price_to_ticks(p, grid) == i
        assert q.price_to_ticks(q.next_valid_price(p, grid), grid) == i + 1
        assert q.price_to_ticks(q.previous_valid_price(p, grid), grid) == i - 1


def test_inclusivity_non_aligned_and_uncovered_bands():
    left = q.TickBand(tick("0.3"), 0, 1, include_upper=True)
    right = q.TickBand(tick("0.4"), 1, 2, include_lower=False)
    grid = q.TickTable([right, left])
    assert q.floor_to_tick(D("1.1"), grid) == D(".9")
    assert q.ceil_to_tick(1, grid) == D("1.2")
    assert q.round_to_tick(D("1.1"), grid) == D("1.2")
    assert q.ticks_to_price(4, grid) == D("1.2")
    with pytest.raises(ValueError, match="overlapping"):
        q.TickTable([left, replace(right, include_lower=True)])
    with pytest.raises(ValueError, match="outside"):
        q.get_tick_size(grid, 2)
    with pytest.raises(ValueError):
        q.next_valid_price(D("1.6"), grid)
    with pytest.raises(ValueError):
        q.TickBand(tick("1"), D(".1"), D(".2"))
    with pytest.raises(ValueError):
        q.TickTable([left, replace(right, lower=D("0.7"))])


def test_context_and_amendments():
    date1 = date(2027, 1, 1)
    selectors = dict(maturity_period=EffectivePeriod(start=date1), session="night",
                     order_type="limit", contract_id="dec")
    rules = [tick(effective_to=date1, **selectors), tick("0.02", effective_from=date1, **selectors)]
    for i, purpose in enumerate(("spread", "settlement", "option_premium", "block_trade", "strike")):
        rules.append(tick(str(i + 1), applies_to=(purpose,)))
    grid = q.TickTable(q.TickBand(item) for item in rules)
    ctx = q.TickContext(maturity=date1, effective_date=date1, session="night",
                        order_type="limit", contract_id="dec")
    assert q.get_tick_size(grid, context=ctx) == D(".02")
    assert q.get_tick_size(grid, context=replace(ctx, effective_date=date(2026, 12, 31))) == D(".01")
    assert q.get_strike_tick(grid, 31) == 5
    for i, purpose in enumerate(("spread", "settlement", "option_premium", "block_trade")):
        assert q.get_tick_size(grid, context=q.TickContext(purpose=purpose)) == i + 1
    for option in ("effective_date", "maturity", "session", "order_type", "contract_id"):
        with pytest.raises(ValueError):
            q.get_tick_size(grid, context=replace(ctx, **{option: None}))
    with pytest.raises(ValueError):
        q.TickTable([q.TickBand(tick()), q.TickBand(rules[0])])
    custom = tick(None, custom_id="dealer")
    with pytest.raises(ValueError):
        q.get_tick_size(custom)
    assert q.get_tick_size(custom, context=q.TickContext(custom_increments={"dealer": 2})) == 2


@pytest.mark.parametrize("label, currency", [
    ("USD/bbl", "USD"), ("USD/tonne", "USD"), ("USD/gallon", "USD"),
    ("USD/MMBtu", "USD"), ("EUR/MWh", "EUR"), ("GBp/therm", "GBP"),
    ("EUR/MW/month", "EUR"), ("GBP/kW/year", "GBP"), ("USD/lb", "USD"),
    ("USD/troy ounce", "USD"), ("USD/gram", "USD"), ("Cents/bushel", "USD"),
    ("Cents/lb", "USD"), ("USD/cwt", "USD"), ("EUR/tCO₂e", "EUR"),
    ("GBP/allowance", "GBP"), ("EUR/certificate", "EUR"), ("USD/day", "USD"),
    ("index points", "USD"), ("USD/index point", "USD"), ("USD/lb U₃O₈", "USD"),
    ("USD/SWU", "USD"), ("EUR/kg", "EUR"), ("USD/m³", "USD"), ("USD/acre-foot", "USD"),
])
def test_price_units(label, currency):
    assert q.PriceUnit(label, currency).unit is not None


def test_scales_basis_and_display():
    for scale, amount, result in (
        (q.US_CENTS, 450, D("4.5")), (q.GB_PENCE, 100, 1),
        (q.BASIS_POINTS, 250, D(".025")), (q.PriceScale.dimensionless("points", factor=5), 1250, 6250),
    ):
        assert q.normalise_price(amount, scale) == result
        assert q.denormalise_price(result, scale) == amount
    with pytest.raises(ValueError):
        q.PriceUnit("EUR/MWh", "USD")
    with pytest.raises(ValueError):
        q.QuotationBasisSpecification("differential")
    with pytest.raises(ValueError):
        q.QuotationBasisSpecification("differential", "index", "contractual")
    basis = q.QuotationBasisSpecification("differential", "index", "additive")
    assert basis.relationship == q.DifferentialRelationship.ADDITIVE


def test_monetary_changes():
    from commodex.core.units import Q_

    assert q.calculate_tick_value(tick(), 1000) == 10
    assert q.calculate_tick_value(tick(), Q_(1000, "bbl"), contracts=2, multiplier=3) == 60
    assert q.calculate_tick_value(table(), 1000, price=10, direction=-1) == 5
    assert q.calculate_tick_value(table(), 1000, price=100) == 50
    cents = q.TickSizeSpecification(D(".25"), "Cents/bushel", "USD")
    assert q.calculate_tick_value(cents, 5000) == D("12.5")
    points = q.TickSizeSpecification(1, "index points", "USD")
    with pytest.raises(ValueError, match="multiplier"):
        q.calculate_tick_value(points, 1)
    assert q.calculate_tick_value(points, 2, multiplier=25) == 50
    copper = q.TickSizeSpecification(D("0.5"), "USD/tonne", "USD")
    assert q.calculate_tick_value(copper, Q_(25000, "kg")) == D("12.5")
    assert q.calculate_tick_value(tick(), 1000, target_currency="EUR",
                                  fx_rates={"USD/EUR": D(".9")}) == 9
    legs = [q.TickValueLeg(10, "USD", 1), q.TickValueLeg(2, "EUR", -2)]
    assert q.multi_leg_tick_value(legs, target_currency="EUR", fx_rates={"USD/EUR": D(".9")}) == 5


def test_actual_delivery_duration():
    from commodex.core.calendar.types import DateRange, DeliveryPeriod
    from commodex.core.units import Q_

    power = q.TickSizeSpecification(D(".01"), "GBP/MWh", "GBP")
    for month, day, hours in [(3, 28, 23), (10, 31, 25)]:
        start = date(2027, month, day)
        period = DeliveryPeriod(DateRange(start, start + timedelta(days=1)), timezone="Europe/London")
        assert q.calculate_tick_value(power, rate=Q_(100, "MW"), delivery_period=period) == hours
    with pytest.raises(ValueError):
        q.calculate_tick_value(power, 100, rate=100, hours=24)


def test_bounds_and_product_roundtrip():
    from commodex.instruments.specifications import ProductSpecification, SpecificationOverride

    date1 = date(2027, 1, 1)
    date2 = date(2027, 2, 1)
    ordinary = q.PriceLimit(downside=D(".1"), upside=D(".1"))
    amended = q.PriceLimit(q.PriceBounds("allowed", min_price=-50, max_price=50))
    change = q.PriceLimitAmendment(EffectivePeriod(date1, date2), amended)
    bounds = q.PriceBoundsSpecification(
        absolute=q.PriceBounds("allowed", min_price=-40, max_price=90, allow_zero=False),
        order_entry=ordinary, settlement=q.PriceLimit(q.PriceBounds(max_price=20)),
        amendments=[change],
    )
    ctx = q.TickContext(effective_date=date1)
    bounds.validate(-40, context=ctx)
    for bad in (-41, 0, 51):
        with pytest.raises(ValueError):
            bounds.validate(bad, context=ctx)
    with pytest.raises(ValueError):
        bounds.validate(21, context=replace(ctx, purpose="settlement"))
    with pytest.raises(ValueError):
        replace(bounds, amendments=[change, change])
    ctx = replace(ctx, effective_date=date2)
    bounds.validate(-11, context=ctx, reference_price=-10)
    with pytest.raises(ValueError):
        bounds.validate(-12, context=ctx, reference_price=-10)
    with pytest.raises(ValueError):
        bounds.validate(10, context=ctx)
    spec = q.QuotationSpecification(table(), bounds=bounds, display=q.QuotationFormat(2))
    spec.validate(D("9.995"), context=ctx, reference_price=10)
    with pytest.raises(ValueError):
        spec.validate(D("9.996"), context=ctx, reference_price=10)
    product = ProductSpecification(
        specification_id="test", product_id="oil", commodity_id="crude_oil", name="Oil",
        version="1", market_type="otc", instrument_type="forward", quotation=spec,
        quantity={"unit": "bbl"}, settlement={"type": "cash"}, lifecycle={"term": "month"},
    )
    restored = ProductSpecification.from_dict(product.to_dict())
    assert restored == product
    assert restored.fingerprint() == product.fingerprint()
    override = SpecificationOverride(product.reference, "contract", {
        "quotation": replace(spec, tick_size=tick("0.25"))
    }, "Contractual increment")
    assert q.get_tick_size(product.with_override(override).quotation.tick_size) == D(".25")
    assert product.quotation == spec


def test_navigation_matches_enumerated_shifted_grids():
    for step in ("0.04", "0.07", "0.11"):
        grid = q.TickTable([
            q.TickBand(tick(step, grid_origin=D(".01")), -1, D("-.09")),
            q.TickBand(tick("0.03"), D("-.09"), D(".12")),
            q.TickBand(tick("0.07", grid_origin=D(".05")), D(".12"), 1),
        ])
        prices = [D(k) / 100 for k in range(-100, 100)]
        valid = [p for p in prices if q.is_valid_tick_price(p, grid)]
        for i, p in enumerate(valid):
            index = i - valid.index(0)
            assert q.price_to_ticks(p, grid) == index
            assert q.ticks_to_price(index, grid) == p
        for p in prices:
            if valid[0] <= p <= valid[-1]:
                assert q.floor_to_tick(p, grid) == max(v for v in valid if v <= p)
                assert q.ceil_to_tick(p, grid) == min(v for v in valid if v >= p)
