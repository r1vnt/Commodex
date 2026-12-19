"""Offline synthetic contracts. Prices and limits here are illustrative inputs."""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from commodex.core.calendar.types import DateRange, DeliveryPeriod
from commodex.core.conventions.quantity import LotSizeRule
from commodex.instruments.base import (
    BaseInstrument, FixedQuantity, InstrumentConstraint,
    InstrumentLeg, InstrumentOptionality, InstrumentProviderProtocol,
    InstrumentTerms, RateQuantity, UnderlyingReference, resolve_contract_quantity,
)
from commodex.instruments.base.classification import classify_instrument
from commodex.instruments.base.composition import compose_instruments, get_leaf_instruments
from commodex.instruments.base.constraints import evaluate_constraint
from commodex.instruments.base.dependencies import resolve_dependency_batch
from commodex.instruments.base.fingerprinting import fingerprint_economic_definition
from commodex.instruments.base.legs import get_leg_exposure, get_legs
from commodex.instruments.base.notional import calculate_gross_notional, calculate_notional
from commodex.instruments.base.observations import get_required_observations, requirement_from_fixing
from commodex.instruments.base.optionality import get_optionality_types
from commodex.instruments.base.quantity import IndexMultiplierQuantity
from commodex.instruments.base.serialisation import from_json, to_json
from commodex.instruments.base.settlement import get_supported_settlement_outcomes
from commodex.instruments.base.types import ObservationRequirement, SettlementDefinition, SpecificationReference
from commodex.instruments.base.versioning import revise_instrument
from commodex.instruments.lifecycle.fixing.types import ScheduledFixingSlot
from commodex.instruments.specifications.base import ProductSpecification
from commodex.instruments.specifications.quotation.price_scale import US_CENTS

SPEC = SpecificationReference("S", "2")
OIL = UnderlyingReference(reference_id="oil", commodity_id="crude_oil")


def make(key, family="forward", refs=(), **terms):
    return BaseInstrument(instrument_id=key, version="1", instrument_type=family,
                          specification_reference=SPEC, underlying_references=refs,
                          terms=InstrumentTerms(**terms))


def test_fixed_lots_and_minor_units():
    lot = LotSizeRule(lot_size=Decimal(25), quantity_unit="tonne")
    item = make("metal", quantity=FixedQuantity.from_lot_rule(lot, lots=Decimal(4)))
    assert resolve_contract_quantity(item).amount == 100
    assert calculate_notional(item, currency="USD", quote_scale=US_CENTS,
                              reference_price=450).amount == 450


def test_crude_future_with_pinned_specification_and_taxonomy():
    product = ProductSpecification(
        specification_id="S", product_id="oil", version="2", name="Synthetic crude",
        commodity_id="crude_oil", instrument_type="future", market_type="exchange",
        quotation={"unit": "USD/bbl"}, quantity={"amount": 1000},
        settlement={"settlement_type": "cash"}, lifecycle={"expiry": "rule"},
    )
    future = make("oil-dec", "future", quantity=FixedQuantity(
        unit="bbl", amount=Decimal(product.quantity["amount"]), commodity_id=product.commodity_id))
    result = classify_instrument(future, specification=product)
    assert (result.commodity_sector, result.commodity_group) == ("energy", "crude_oil")
    inputs = {"specification": {"S": product}}
    a, b = resolve_dependency_batch([future, future], providers=inputs, snapshot_id="first")
    assert a is b and a.resolved[0].resolved_version == "2"
    changed, = resolve_dependency_batch([future], providers={"specification": {"S": {"version": "3"}}},
                                        snapshot_id="second")
    assert changed.incompatible


@pytest.mark.parametrize("month,day,hours", [(3, 28, 23), (6, 1, 24), (10, 31, 25)])
def test_power_calendar(month, day, hours):
    start = date(2027, month, day)
    period = DeliveryPeriod(interval=DateRange(start, date.fromordinal(start.toordinal() + 1)),
                            timezone="Europe/London", commodity="POWER")
    item = make("power", "physical", quantity=RateQuantity(
        rate_per_contract=Decimal(100), rate_unit="MW", unit="MWh", delivery_period=period))
    assert resolve_contract_quantity(item).amount == hours * 100


def test_gas_agreement():
    cap = InstrumentConstraint(constraint_type="maximum_quantity", constraint_id="cap",
                               target_reference="flow", unit="MWh", upper_bound=250)
    gas = make("gas", "physical", constraints=(cap,), quantity=RateQuantity(
        rate_per_contract=Decimal(10), rate_unit="MW", unit="MWh", duration_override=Decimal(24)))
    amount = resolve_contract_quantity(gas).amount
    assert evaluate_constraint(gas.terms.constraints[0], values={"flow": amount}).status == "satisfied"


def test_cash_forward_and_scheduled_fixing():
    slot = ScheduledFixingSlot(fixing_id="F", instrument_id="cash", benchmark_id="index",
                               fixing_date=date(2027, 6, 30), calendar_id="CAL")
    item = make("cash", observation_requirements=(requirement_from_fixing(slot),),
                settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="USD"))
    assert "cash_payment" in get_supported_settlement_outcomes(item)
    requirement, = get_required_observations(item)
    assert (requirement.requirement_id, requirement.reference_id, requirement.calendar_id) == ("F", "index", "CAL")


def test_swap():
    legs = tuple(InstrumentLeg(leg_id=role, role=role, direction=direction, currency="USD",
                               underlying_reference=OIL, quantity=FixedQuantity(amount=100, unit="bbl"))
                 for role, direction in [("fixed", "pay"), ("floating", "receive")])
    item = make("swap", "swap", legs=legs)
    assert [get_leg_exposure(leg)[0].quantity_amount for leg in get_legs(item)] == [-100, 100]


def test_futures_option():
    ref = UnderlyingReference(reference_id="dec", underlying_type="future", instrument_id="future", version="1")
    option = make("call", "option", (ref,), optionalities=(InstrumentOptionality(
        optionality_type="financial_exercise", exercise_rule_reference="exercise-window"),))
    assert "financial_exercise" in get_optionality_types(option)
    assert from_json(to_json(option)).underlying_references == (ref,)


def test_calendar_spread():
    legs = tuple(InstrumentLeg(leg_id=month, direction=direction, ratio=ratio,
                               underlying_reference=replace(OIL, reference_id=month),
                               quantity=FixedQuantity(amount=50, unit="bbl"))
                 for month, direction, ratio in [("jan", "long", 2), ("feb", "short", 1)])
    spread = make("spread", "spread", legs=legs)
    assert [get_leg_exposure(leg)[0].quantity_amount for leg in get_legs(spread)] == [100, -50]


def test_storage():
    item = make("tank", "storage", constraints=(InstrumentConstraint(
        constraint_id="capacity", constraint_type="inventory", target_reference="level",
        upper_bound=1000, unit="bbl"),))
    rule, = item.terms.constraints
    assert evaluate_constraint(rule, values={}).status == "indeterminate"
    assert evaluate_constraint(rule, values={"level": 1001}).status == "violated"


def test_freight():
    item = make("freight", "index_linked", quantity=IndexMultiplierQuantity(
        multiplier=Decimal(50), currency="USD", contract_count=Decimal(2)))
    assert calculate_notional(item, currency="USD", reference_price=12).amount == 1200


def test_environmental_transfer():
    outcomes = get_supported_settlement_outcomes(make("allowance", "entitlement"))
    assert "entitlement_transfer" in outcomes and "physical_delivery" not in outcomes


def test_weather():
    ref = UnderlyingReference(reference_id="rain", underlying_type="observation")
    item = make("rainfall", "index_linked", (ref,), observation_requirements=(ObservationRequirement(
        observation_type="weather_observation", reference_id="rain", requirement_id="monthly"),))
    assert get_required_observations(item)[0].reference_id == ref.reference_id


def test_multi_currency():
    item = make("cross", quantity=FixedQuantity(amount=10, unit="tonne"))
    parts = [calculate_notional(item, currency=ccy, reference_price=10) for ccy in ("USD", "EUR")]
    with pytest.raises(ValueError, match="incompatible currencies"):
        calculate_gross_notional(parts)
    assert calculate_gross_notional(parts, target_currency="USD", fx_rates={"EUR/USD": Decimal("1.1")}).amount == 210


def test_amended_otc():
    item = make("otc", maturity_date=date(2027, 4, 1))
    revised = revise_instrument(item, "2", terms=replace(item.terms, maturity_date=date(2027, 5, 1)))
    assert revised.specification_reference == item.specification_reference
    assert fingerprint_economic_definition(item) != fingerprint_economic_definition(revised)


def test_external_provider():
    class Provider:
        provider_id = "external"

        def get_instrument(self, instrument_id, *, context=None):
            return make(instrument_id)

    provider = Provider()
    assert isinstance(provider, InstrumentProviderProtocol)
    assert provider.get_instrument("custom").instrument_id == "custom"


def test_nested_composite():
    inner = compose_instruments([make("A"), make("B")], instrument_id="pair", specification_reference=SPEC)
    outer = compose_instruments([make("C"), inner], instrument_id="all", specification_reference=SPEC)
    restored = from_json(to_json(outer))
    assert [x.instrument_id for x in get_leaf_instruments(restored)] == ["C", "A", "B"]
    assert restored.fingerprint() == outer.fingerprint()
