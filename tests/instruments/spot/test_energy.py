"""Synthetic energy contracts using Calendar, Units and external measurements."""

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal as D

import pytest

from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.physical.gas_days import uk_gas_convention
from commodex.core.calendar.physical.load_profiles import LoadProfile, ProfilePoint
from commodex.core.calendar.physical.power_delivery import (
    gb_settlement_convention, load_product, offpeak_complement, with_load_product,
)
from commodex.core.calendar.types import TimeInterval, UTCTimestamp
from commodex.core.conventions.delivery.imbalance import ImbalanceConvention
from commodex.core.units import Q_
from commodex.instruments.observables.types import ObservationWindow
from commodex.instruments.specifications.quality.quality_differentials import QualityDifferential
from commodex.instruments.spot import (
    CommodityReference, GradeReference, LocationReference, MissingSpotInputError, PartyReference,
    QuantityTerms, SpecificationReference, SpotContract, SpotDeliveryTerms, SpotInstrument,
    SpotSettlementTerms, SpotValidationError,
)
from commodex.instruments.spot import energy as e
from commodex.instruments.spot.contracts import BilateralTerms, fixed_price
from commodex.instruments.spot.quantities import PayableQuantityRule, correct_measurement, record_quantity
from commodex.instruments.spot.references import ObligationReference

NOW = datetime(2026, 12, 10, tzinfo=UTC)
KNOWN = UTCTimestamp(NOW)
CONTEXT = PricingPeriodContext(KNOWN, KNOWN, strict=False)
META = dict(published_at=KNOWN, recorded_at=KNOWN, effective_from=date(2026, 1, 1))
HUB = LocationReference(location_id="HUB")
CARGO = e.CargoTerms(cargo_id="C1", destination=HUB)
HEAT = e.HeatingValue(measurement_reference="LAB", value=50, energy_unit="MJ", per_unit="kg", basis="gcv_hhv")


def contract(name, unit="kg", method="cargo", price=10):
    return SpotContract(
        instrument=SpotInstrument(
            instrument_id=name, contract_id="EXAMPLE", specification=SpecificationReference(specification_id="SPEC"),
            commodity=CommodityReference(commodity_id=name), contract_type="physical", trade_date=NOW.date(),
            quantity_terms=QuantityTerms(quantity=100, unit=unit, basis="fixed"),
            pricing_terms=fixed_price(price, currency="USD", quotation_unit=f"USD/{unit}"),
            delivery_terms=SpotDeliveryTerms(delivery_mechanism=method),
            settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery", settlement_currency="USD"),
        ),
        parties=BilateralTerms(buyer=PartyReference(party_id="BUY"), seller=PartyReference(party_id="SELL")),
    )


def measurement(stage, value, unit="kg", **options):
    return record_quantity(value, unit, stage=stage, record_id=stage, source="METER",
                           observed_at=NOW, method="fiscal_meter", basis="net", **options)


def power(day):
    return e.ElectricitySpot.from_calendar(
        contract=contract("POWER", "MWh", "grid", -20), market="day_ahead", pricing_point=HUB,
        location_type="zone", tenor=day, convention=gb_settlement_convention(**META), context=CONTEXT,
        resolution=timedelta(minutes=15),
    )


@pytest.mark.parametrize("day, hours", [("2027-03-28", 23), ("2027-03-29", 24), ("2027-10-31", 25)])
def test_power(day, hours):
    spot = power(day)
    total = spot.scheduled_energy(Q_(10, "MW"))
    assert len(spot.schedule.intervals) == 4 * hours
    assert total.magnitude == 10 * hours
    price = spot.resolve_price(payable_quantity=total.magnitude, quantity_unit="MWh")
    assert price.consideration.amount == -200 * hours


def test_power_profile_and_revisions():
    spot = power("2027-10-31")
    slots = spot.schedule.intervals
    profile = LoadProfile(profile_id="SHAPE", basis="rate", points=tuple(
        ProfilePoint(slot.interval, D(2 if i % 2 else 4), "MW", KNOWN, KNOWN)
        for i, slot in enumerate(slots)
    ))
    assert spot.scheduled_energy(profile).magnitude == 75
    assert spot.block(1, 2).scheduled_energy(Q_(10, "MW")).magnitude == D("2.5")
    assert spot.block(4, 12).scheduled_energy(Q_(10, "MW")).magnitude == 20
    window = ObservationWindow(start=slots[0].start.value, end=slots[0].end.value)
    first = measurement("metered", 2, "MWh", interval=window)
    later = NOW + timedelta(hours=1)
    revised = correct_measurement(first, 1, revision_id="REV", revised_at=later, reason="calibration")
    before = spot.resolve_metering([revised, first], as_of=NOW)
    assert before[0].selected == first and before[1].selected is None
    assert spot.resolve_metering([revised, first], as_of=later)[0].selected == revised


def test_contractual_peak_complement():
    convention = gb_settlement_convention(**META)
    peak = load_product("BLOCK", kind="peakload", weekdays=(0,), time_windows=((time(8), time(20)),))
    args = dict(tenor="2027-03-29", market="intraday", pricing_point=HUB, location_type="node",
                context=CONTEXT, resolution=timedelta(hours=1), contract=contract("POWER", "MWh", "grid"))
    first = e.ElectricitySpot.from_calendar(convention=with_load_product(convention, peak), **args)
    second = e.ElectricitySpot.from_calendar(convention=offpeak_complement(convention, peak), **args)
    assert first.scheduled_energy(Q_(10, "MW")).magnitude == 120
    assert second.scheduled_energy(Q_(10, "MW")).magnitude == 120


def test_gas_label_and_partial_day():
    gas = e.NaturalGasSpot(contract=contract("GAS", "MWh", "pipeline"), product="day_ahead",
                           convention=uk_gas_convention(**META), hub=HUB)
    day = date(2027, 3, 27)
    period = gas.period(day, context=CONTEXT)
    assert period.start.value.hour == 5
    options = dict(context=CONTEXT, target_unit="MWh")
    assert gas.scheduled_quantity(day, rate=Q_(10, "MW"), **options).magnitude == 230
    assert gas.scheduled_quantity(day, quantity_per_day=Q_(240, "MWh"), **options).magnitude == 240
    remainder = replace(gas, product="balance_of_day")
    window = TimeInterval(period.end.value - timedelta(hours=3), period.end)
    assert remainder.scheduled_quantity(day, window=window, rate=Q_(10, "MW"), **options).magnitude == 30
    with pytest.raises(SpotValidationError):
        remainder.period(day, context=CONTEXT)


def test_explicit_imbalance():
    obligation = e.BalanceObligation(reference=ObligationReference(obligation_id="IMB"),
                                      kind="imbalance", convention=ImbalanceConvention(), unit="MWh")
    assert obligation.evaluate(scheduled=Q_(10, "MWh"), delivered=Q_(9000, "kWh")).imbalance_quantity == -1
    assert power("2027-03-29").balance_obligation is None


def test_volume_gas_measurements():
    gas = e.NaturalGasSpot(contract=contract("GAS", "m^3", "pipeline"), product="within_day",
                           convention=uk_gas_convention(**META), hub=HUB, interruption_rule="INT")
    record = measurement("metered", 50, "m^3")
    result = gas.resolve_metering([record], unit="m^3", as_of=NOW)
    heat = replace(HEAT, per_unit="m^3", value=38)
    assert heat.payable_energy(result.selected, target_unit="MJ").value == 1900
    with pytest.raises(SpotValidationError):
        replace(gas, volume_unit="kg")


def test_cargo_handover_and_loss():
    loaded = measurement("loaded", 100)
    discharged = measurement("discharged", 98)
    cargo = e.CargoMeasurements(cargo_id="C1", loaded=loaded, discharged=discharged, boil_off=measurement("lost", 1))
    assert cargo.transport_loss().value == 2
    lng = e.LNGSpot(contract=contract("LNG", "MJ"), cargo=CARGO)
    payable = lng.payable_energy(cargo, stage="discharged", heating_value=HEAT, target_unit="MJ")
    assert payable.value == 4900 and cargo.loaded.value == 100
    with pytest.raises(MissingSpotInputError):
        lng.payable_energy(replace(cargo, discharged=None), stage="discharged", heating_value=HEAT, target_unit="MJ")
    lpg = e.LPGSpot(contract=contract("LPG"), cargo=CARGO)
    rule = PayableQuantityRule(source_stage="loaded", rule_reference="BOL", unit="kg")
    assert lpg.payable_mass(cargo, rule=rule).value == 100
    with pytest.raises(SpotValidationError):
        lpg.payable_mass(replace(cargo, cargo_id="OTHER"), rule=rule)
    with pytest.raises(SpotValidationError):
        e.LNGSpot(contract=lpg.contract, cargo=CARGO)


def test_externally_defined_grades():
    grades = [GradeReference(grade_id=g, commodity_id="OIL") for g in ("A", "B")]
    oil = e.CrudeOilSpot(contract=contract("OIL", "bbl"), cargo=CARGO, grades=grades)
    grades.clear()
    assert len(oil.grades) == 2
    adjusted = replace(oil, api_gravity_adjustment=QualityDifferential.fixed("API", D("0.75"), "USD/bbl"),
                       sulphur_adjustment=QualityDifferential.fixed("S", D("-0.25"), "USD/bbl"))
    with pytest.raises(MissingSpotInputError):
        adjusted.price_adjustments({"API": 35})
    changes = adjusted.price_adjustments({"API": 35, "S": D("0.3")})
    assert [item.amount for item in changes] == [D("0.75"), D("-0.25")]
    assert oil.resolve_price(payable_quantity=100, quantity_unit="bbl").consideration.amount == 1000
    with pytest.raises(SpotValidationError):
        replace(oil, grades=[GradeReference(grade_id="X", commodity_id="OTHER")])


def test_other_fuels():
    coal = e.CoalSpot(contract=contract("COAL"), coal_type="thermal", heating_value=HEAT)
    assert coal.adjusted_mass(measurement("delivered", 100), actual_moisture_pct=10,
                              base_moisture_pct=0, allow_moisture_gain=False, target_unit="kg").value == 90
    assert e.BiofuelSpot(contract=contract("BIO"), fuel="ethanol", feedstock="CORN").feedstock == "CORN"
    assert e.HydrogenSpot(contract=contract("H2"), heating_value=HEAT).heating_value == HEAT
    assert e.RefinedProductSpot(contract=contract("JET"), product="jet_fuel").product == "jet_fuel"
    with pytest.raises(MissingSpotInputError):
        e.AmmoniaSpot(contract=contract("NH3"), ammonia_type="low_emissions")
    material = SpecificationReference(specification_id="MAT", version="2")
    assert e.NuclearFuelSpot(contract=contract("U"), material="uranium",
                             material_specification=material).material_specification.version == "2"
