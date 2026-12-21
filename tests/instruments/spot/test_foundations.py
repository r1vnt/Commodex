from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.instruments.base.enums import InstrumentType
from commodex.instruments.base.protocols import InstrumentProtocol, ObservableInstrument
from commodex.instruments.observables.types import ObservationSnapshot
from commodex.instruments.spot import (
    BenchmarkReference, CalendarReference, CommodityReference, DeliveryTiming, MarketReference,
    MissingSpotInputError, PartyReference, QuantityTerms, SpecificationReference, SpotContext,
    SpotConventions, SpotDeliveryTerms, SpotDependencies, SpotInstrumentProtocol, SpotPricingTerms,
    SpotProduct, SpotRequirements, SpotSettlementTerms, SpotTrade, SpotValidationError, classify_spot,
)


@pytest.fixture
def product():
    return SpotProduct(
        product_id="OIL", specification=SpecificationReference(specification_id="OIL.SPEC", version="2"),
        commodity=CommodityReference(commodity_id="CRUDE"), sector="energy", contract_type="physical",
        market_reference=MarketReference(market_id="HUB", market_type="otc"),
        conventions=SpotConventions(delivery_timing="next_day"),
    )


def contract(product, price="75", size="100"):
    return product.create_instrument(
        instrument_id=f"OIL.{size}", trade_date=date(2027, 1, 8),
        quantity_terms=QuantityTerms(quantity=Decimal(size), unit="bbl", basis="fixed"),
        pricing_terms=SpotPricingTerms(price_type="fixed", fixed_price=Decimal(price), currency="USD"),
        delivery_terms=SpotDeliveryTerms(delivery_mechanism="pipeline"),
        settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery", settlement_currency="USD"),
        payment_method="invoice",
    )


def trade(instrument, direction="buy"):
    return SpotTrade(
        trade_id=f"TRADE.{instrument.instrument_id}", instrument=instrument, direction=direction,
        execution_method="bilateral", quantity=instrument.quantity_terms.quantity,
        execution_price=instrument.pricing_terms.fixed_price,
        party=PartyReference(party_id="A"), counterparty=PartyReference(party_id="B"),
    )


def test_product_contract_and_execution(product):
    from commodex.instruments.spot import SpotProductProtocol, SpotPricingProtocol

    a = contract(product)
    assert isinstance(product, SpotProductProtocol)
    assert isinstance(a.pricing_terms, SpotPricingProtocol)
    b = contract(product, "78", "200")
    assert isinstance(a, InstrumentProtocol)
    assert isinstance(a, SpotInstrumentProtocol)
    assert isinstance(a, ObservableInstrument)
    assert a.instrument_type is InstrumentType.SPOT
    assert a.version == "1" and a.specification_reference.version == "2"
    assert a.get_terms().pricing.fixed_price == 75
    assert a.as_base_instrument().get_terms() == a.get_terms()
    assert a.get_dependencies()[0].version == "2"
    assert a.get_quantity_definition().physical_quantity.quantity.magnitude == 100
    first, second = trade(a), trade(b, "sell")
    assert first.instrument.product_id == second.instrument.product_id == product.product_id
    assert first.cashflow_direction == "pay"
    assert second.physical_direction == "deliver"
    assert second.execution_price == 78
    assert not hasattr(product, "execution_price")
    assert classify_spot(a).direction is None
    assert classify_spot(first).execution == "bilateral"
    assert classify_spot(first).market == "otc"
    assert classify_spot(first).delivery_timing == DeliveryTiming.NEXT_DAY
    with pytest.raises(FrozenInstanceError):
        first.quantity = Decimal(0)


def test_requirements_and_dependencies(product):
    a = replace(contract(product),
        pricing_terms=SpotPricingTerms(price_type="indexed", provisional_pricing=True, currency="EUR",
                                       benchmark_reference=BenchmarkReference(benchmark_id="HUB.PRICE")),
        quantity_terms=QuantityTerms(basis="metered", unit="bbl"),
        requirements=SpotRequirements(documents=["inspection"]),
        dependencies=SpotDependencies(pricing=("delivery",), delivery=("inspection",)),
    )
    assert a.get_required_observations()[0].reference_id == "HUB.PRICE"
    assert {dep.target_id for dep in a.get_dependencies()} == {"OIL.SPEC", "HUB.PRICE"}
    assert a.get_requirements().documents == ("inspection",)
    assert set(a.get_requirements().inputs) == {"metered_quantity", "final_price", "fx:EUR/USD"}
    assert a.dependencies.order() == ("inspection", "delivery", "pricing", "settlement")
    with pytest.raises(SpotValidationError):
        SpotDependencies(pricing=("settlement",))


def test_prompt_calendar(product):
    class Resolver:
        def resolve(self, calendar_id, *, version, effective_date, as_of):
            assert (calendar_id, version, effective_date) == ("HUB", "2", date(2027, 1, 8))
            return BusinessDayCalendar(holidays=(date(2027, 1, 11),))

    day = contract(product).trade_date
    assert product.conventions.delivery_date(day, SpotContext()) == date(2027, 1, 9)
    rules = SpotConventions(prompt_days=1, calendar_reference=CalendarReference(calendar_id="HUB", version="2"))
    with pytest.raises(MissingSpotInputError):
        rules.delivery_date(day, SpotContext())
    assert rules.delivery_date(day, SpotContext(calendar_resolver=Resolver())) == date(2027, 1, 12)


def test_invalid_execution(product):
    executed = trade(contract(product, "-5"))
    assert executed.execution_price == -5
    assert executed.cashflow_direction == "receive"
    assert trade(contract(product, "0")).cashflow_direction is None
    for changes in ({"quantity": -1}, {"quantity": 0}, {"execution_price": 0},
                    {"counterparty": executed.party}, {"execution_price": float("nan")}):
        with pytest.raises(SpotValidationError):
            replace(executed, **changes)
    with pytest.raises(SpotValidationError):
        replace(executed.instrument, pricing_terms=SpotPricingTerms(price_type="fixed"))


def test_industrial_sector(product):
    assert classify_spot(contract(replace(product, sector="industrial"))).sector == "industrial"


def test_snapshot_cutoff():
    cutoff = datetime(2027, 1, 15, tzinfo=UTC)
    snapshot = ObservationSnapshot(snapshot_id="EXAMPLE", as_of=cutoff, observations=())
    assert SpotContext(as_of=cutoff, observation_snapshot=snapshot).observation_snapshot is snapshot
    with pytest.raises(SpotValidationError):
        SpotContext(as_of=cutoff.replace(day=14), observation_snapshot=snapshot)
