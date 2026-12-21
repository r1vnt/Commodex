from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest

from commodex.core.calendar.types import TimeInterval
from commodex.core.units.assays.metals.precious_metals import BullionAssay
from commodex.instruments.spot import SpotValidationError
from commodex.instruments.spot.quantities import (
    MeasurementPolicy, PayableQuantityRule, QuantityReferenceConditions, QuantityStage, QuantityToleranceRule,
    SpotTolerance, correct_measurement, energy_from_heating_value, fine_metal, grain_weight, mass_from_volume,
    modify_contracted_quantity, nominate_quantity, payable_metal, power_to_energy, reconcile_measurements,
    record_quantity, remaining_quantity, transport_loss,
)

NOW = datetime(2027, 1, 8, tzinfo=UTC)
LATER = NOW + timedelta(days=1)


def record(value, unit="bbl", **options):
    fields = dict(stage="delivered", record_id="A", source="A", observed_at=NOW,
                  method="tank_gauging", basis="gross")
    return record_quantity(value, unit, **{**fields, **options})


def test_tolerance_is_not_an_election():
    contracted = record(100000, stage="contracted")
    rule = QuantityToleranceRule.symmetric_percentage(D(".05"), option_holder="buyer")
    tolerance = SpotTolerance(rule=rule)
    minimum, maximum = tolerance.bounds(contracted)
    assert (minimum.value, maximum.value) == (95000, 105000)
    assert minimum.quantity_stage == QuantityStage.MINIMUM
    assert tolerance.evaluate(contracted, record(106000)).excess_above_max == 1000
    assert tolerance.evaluate(contracted, record(93000)).shortfall_below_min == 2000
    inputs = dict(record_id="N", source="notice", observed_at=LATER)
    with pytest.raises(SpotValidationError):
        nominate_quantity(contracted, 100000, tolerance=tolerance, by="buyer", **inputs)
    grant = SpotTolerance(rule=rule, election_holder="buyer")
    assert nominate_quantity(contracted, 95000, tolerance=grant, by="buyer", **inputs).value == 95000
    for amount, holder in ((95000, "seller"), (105001, "buyer")):
        with pytest.raises(SpotValidationError):
            nominate_quantity(contracted, amount, tolerance=grant, by=holder, **inputs)
    with pytest.raises(SpotValidationError):
        SpotTolerance(rule=rule, operational=True, election_holder="buyer")
    revised = modify_contracted_quantity(contracted, 120000, agreement_reference="AGR", agreed_at=LATER)
    assert revised.value == 120000 and contracted.value == 100000


def test_absolute_election_and_balance():
    rule = QuantityToleranceRule.absolute(under_quantity=100, over_quantity=200,
                                          quantity_unit="kg", option_holder="seller")
    limit = SpotTolerance(rule=rule, election_holder="seller")
    contract = record(1, "tonne", stage="contracted")
    assert tuple(x.value for x in limit.bounds(contract)) == (900, 1200)
    assert nominate_quantity(contract, "1.1", by="seller", tolerance=limit,
                             record_id="B", source="SELLER", observed_at=LATER).value == D("1.1")
    assert remaining_quantity(contract, record(900, "kg", stage="accepted")).value == D(".1")
    assert remaining_quantity(contract, record(1100, "kg")).value == 0
    assert transport_loss(record(100, stage="loaded"), record(97, stage="discharged")).value == 3


def test_disputes():
    a = record(1, "tonne", method="weighbridge")
    b = record(990, "kg", method="surveyor_report", record_id="B", source="B")
    for records in ((a,b), (b,a)):
        result = reconcile_measurements(records, unit="kg", as_of=NOW)
        assert result.disputed and result.selected is None and result.spread == 10
        assert reconcile_measurements(records, unit="kg", as_of=NOW,
                                      policy=MeasurementPolicy(on_conflict="prefer")).selected is None
        precedence = MeasurementPolicy(methods=["surveyor_report"], on_conflict="prefer")
        assert reconcile_measurements(records, unit="kg", as_of=NOW, policy=precedence).selected == b
        precedence = MeasurementPolicy(sources=["A"], tolerance=10)
        assert reconcile_measurements(records, unit="kg", as_of=NOW, policy=precedence).selected == a
    with pytest.raises(SpotValidationError):
        reconcile_measurements([a,b], unit="kg", as_of=NOW, policy=MeasurementPolicy(on_conflict="error"))
    with pytest.raises(SpotValidationError):
        reconcile_measurements([a,record(1,"tonne",basis="dry",record_id="D")], unit="kg", as_of=NOW)


def test_history_and_estimates():
    original = record(100)
    correction = correct_measurement(original, 99, revision_id="R", revised_at=LATER, reason="calibration")
    history = (correction, original)
    assert reconcile_measurements(history, unit="bbl", as_of=NOW).selected == original
    assert reconcile_measurements(history, unit="bbl", as_of=LATER).selected == correction
    assert original.value == 100 and correction.value == 99
    estimate = record(42, estimated=True)
    assert reconcile_measurements([estimate], unit="bbl", as_of=LATER).selected is None
    assert reconcile_measurements([estimate], unit="bbl", as_of=LATER,
                                  policy=MeasurementPolicy(allow_estimates=True)).selected == estimate


def test_payable_price():
    from commodex.instruments.spot.pricing import fixed_price, resolve_spot_price

    accepted = record(99, stage="accepted")
    rule = PayableQuantityRule(source_stage="accepted", unit="bbl", minimum=95, maximum=98,
                               rule_reference="PAY")
    payable = rule.apply(accepted)
    assert accepted.value == 99 and payable.value == 98
    assert rule.apply(record(90, stage="accepted")).value == 95
    price = fixed_price("75", currency="USD", quotation_unit="USD/bbl")
    result = resolve_spot_price(price, as_of=NOW, payable_quantity=payable)
    assert result.consideration.amount == 7350 and result.payable_record_id == "A/PAY"
    with pytest.raises(SpotValidationError):
        rule.apply(record(100))
    with pytest.raises(SpotValidationError):
        resolve_spot_price(price, as_of=NOW, payable_quantity=accepted)
    for invalid in (record(100, stage="accepted", estimated=True), record(100,stage="accepted",published_at=LATER)):
        assert not resolve_spot_price(price, as_of=NOW, payable_quantity=rule.apply(invalid)).is_resolved


@pytest.mark.parametrize("month,day,energy", [(3,28,2300), (4,1,2400), (10,31,2500)])
def test_power(month, day, energy):
    start = datetime(2027, month, day, tzinfo=ZoneInfo("Europe/London"))
    period = TimeInterval(start, start + timedelta(days=1))
    result = power_to_energy(record(100,"MW",method="electricity_interval"), period=period, target_unit="MWh")
    assert result.value == energy and result.quantity_stage == QuantityStage.PAYABLE


def test_gas_and_oil():
    options = dict(energy_unit="MJ", target_unit="MJ", calorific_basis="gcv_hhv")
    lng = record(100, "kg", basis="mass")
    assert energy_from_heating_value(lng, heating_value=54, per_unit="kg", **options).value == 5400
    gas = record(100, "m^3", basis="standard_conditions", method="gas_energy")
    with pytest.raises(SpotValidationError):
        energy_from_heating_value(gas, heating_value=38, per_unit="m^3", **options)
    standard = record(100, "m^3", basis="standard_conditions",
                      conditions=QuantityReferenceConditions(standard_id="EXAMPLE"))
    assert energy_from_heating_value(standard, heating_value=38, per_unit="m^3", **options).value == 3800
    assert energy_from_heating_value(standard, heating_value=38, per_unit="m^3", **options).reference_conditions.standard_id == "EXAMPLE"
    assert energy_from_heating_value(record(10, "scf"), heating_value=1000, energy_unit="Btu", per_unit="scf",
                                     calorific_basis="gcv_hhv", target_unit="MMBtu").value == D("0.01")
    oil = mass_from_volume(record(10,"m^3"), density=800, density_unit="kg/m^3", target_unit="kg")
    assert oil.value == 8000 and oil.reference_conditions.density == 800


def test_agriculture_and_metals():
    grain = grain_weight(record(900, "kg"), actual_moisture_pct=20, base_moisture_pct=10,
                         allow_moisture_gain=False, target_unit="kg")
    assert grain.value == 800
    copper = payable_metal(record(100, "dmt", basis="dry", method="assay"), grade_pct=30,
                           payable_fraction=D(".95"), target_unit="tonne")
    assert copper.value == D("28.5")
    assay = BullionAssay(name="Example", primary_metal="Au", fineness=D(".99"), payable_factor=D(".98"))
    assert fine_metal(record(100,"ozt"), assay=assay, target_unit="ozt").value == D("97.02")


def test_physical_cargo_through_pricing():
    from commodex.instruments.spot import (
        CommodityReference, QuantityTerms, SpecificationReference, SpotDeliveryTerms, SpotInstrument,
        SpotSettlementTerms,
    )
    from commodex.instruments.spot.pricing import fixed_price
    from commodex.instruments.spot.quantities import contracted_quantity

    instrument = SpotInstrument(
        instrument_id="OIL.CARGO", specification=SpecificationReference(specification_id="OIL"),
        commodity=CommodityReference(commodity_id="CRUDE"), contract_type="physical", trade_date=NOW.date(),
        quantity_terms=QuantityTerms(quantity=100000, unit="bbl", basis="fixed"),
        pricing_terms=fixed_price(75, currency="USD", quotation_unit="USD/bbl"),
        delivery_terms=SpotDeliveryTerms(delivery_mechanism="cargo"),
        settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery"),
    )
    original = contracted_quantity(instrument, source="AGR", observed_at=NOW, basis="gross")
    accepted = record(98000, stage="accepted", commodity="CRUDE", record_id="SURVEY")
    rule = PayableQuantityRule(source_stage="accepted", unit="bbl", maximum=97500, rule_reference="CAP")
    payable = rule.apply(accepted)
    assert remaining_quantity(original, accepted).value == 2000
    assert instrument.resolve_price(as_of=NOW, payable_quantity=payable).consideration.amount == 7312500
    assert original.value == 100000 and accepted.value == 98000
