"""Offline contractual definitions, independent execution evidence and resolution inputs."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.base import InstrumentLeg, InstrumentProtocol
from commodex.instruments.forwards import (
    BenchmarkReference, CommodityReference, ForwardContext, ForwardConventions, ForwardDeliveryTerms,
    ForwardFlexibilityTerms, ForwardInstrumentProtocol, ForwardLeg, ForwardPosition, ForwardPricingTerms,
    ForwardProduct, ForwardProvider, ForwardQuantityTerms, ForwardSettlementTerms, ForwardStrip, ForwardTrade,
    ForwardValidationError, InstrumentReference, PartyReference, ResolvedForward, SpecificationReference,
    forward_dependency_graph,
)
from commodex.instruments.observables.types import ObservationSnapshot

TRADE = date(2027, 1, 10)
START = date(2027, 2, 1)
END = date(2027, 3, 1)
NOW = datetime(2027, 1, 10, tzinfo=UTC)


@pytest.fixture
def product():
    return ForwardProduct(
        product_id="DEMO.GAS", specification=SpecificationReference(specification_id="SPEC", version="3"),
        commodity=CommodityReference(commodity_id="GAS"),
        conventions=ForwardConventions(clearing="centrally_cleared", execution="brokered"),
    )


@pytest.fixture
def forward(product):
    return product.create_instrument(
        instrument_id="FEB", trade_date=TRADE, contract_id="C1",
        quantity_terms=ForwardQuantityTerms(quantity=50, unit="MWh", basis="fixed"),
        pricing_terms=ForwardPricingTerms(price_type="fixed", fixed_price="-2.50", currency="USD",
                                          quotation_unit="USD/MWh"),
        delivery_terms=ForwardDeliveryTerms(delivery_start=START, delivery_end=END, delivery_mechanism="pipeline"),
        settlement_terms=ForwardSettlementTerms(settlement_method="physical", settlement_currency="USD"),
    )


def test_contract_and_execution(forward):
    assert isinstance(forward, InstrumentProtocol) and isinstance(forward, ForwardInstrumentProtocol)
    assert forward.as_base_instrument().instrument_type == "forward"
    assert forward.get_terms().settlement_definition.settlement_method == "physical"
    assert forward.get_quantity_definition().commodity_id == "GAS"
    trade = ForwardTrade(trade_id="TRADE", instrument=forward, direction="sell", quantity=10,
                         execution_method="brokered", execution_price="-2.50", executed_at=NOW,
                         party=PartyReference(party_id="A"), counterparty=PartyReference(party_id="B"))
    other = replace(trade, trade_id="SECOND", quantity=20)
    assert trade.instrument is other.instrument
    position = ForwardPosition(position_id="P", direction="short", quantity=30,
                               instrument_reference=InstrumentReference(instrument_id="FEB", version="1"))
    assert position.direction.sign * position.quantity == -30
    with pytest.raises(ForwardValidationError):
        replace(trade, quantity=-1)
    with pytest.raises(ForwardValidationError):
        replace(trade, counterparty=trade.party)
    with pytest.raises(FrozenInstanceError):
        forward.trade_date = END


def test_independent_dimensions_and_graph(forward):
    average = replace(forward, pricing_terms=ForwardPricingTerms(
        price_type="indexed", benchmark_reference=BenchmarkReference(benchmark_id="HUB", version="2"),
        averaging_convention_id="MEAN", currency="USD", quotation_unit="USD/MWh"),
        settlement_terms=ForwardSettlementTerms(settlement_method="physical", settlement_currency="EUR"),
        quantity_terms=ForwardQuantityTerms(unit="MWh", basis="nominated"),
        flexibility_terms=ForwardFlexibilityTerms(mode="elective", rule_reference="RIGHT"))
    c = average.classification
    assert (c.price_determination, c.execution, c.clearing) == ("average", "brokered", "centrally_cleared")
    assert (c.quantity, c.delivery, c.flexibility) == ("nominated", "interval", "elective")
    assert (c.currency, c.settlement) == ("foreign_currency", "physical")
    assert average.get_requirements().inputs == ("nominated_quantity", "RIGHT")
    assert {o.reference_id for o in average.get_required_observations()} == {"HUB", "USD/EUR"}
    assert ("HUB", "2") in {(d.target_id, d.version) for d in average.get_dependencies()}
    assert not forward_dependency_graph(average).cycles


@pytest.mark.parametrize("method", ["cash", "non_deliverable", "registry"])
def test_outcomes(forward, method):
    item = replace(forward, settlement_terms=ForwardSettlementTerms(settlement_method=method),
                   delivery_terms=ForwardDeliveryTerms(), maturity_date=END)
    if method == "registry":
        assert item.get_requirements().events == ("registry_transfer",)
    else:
        assert "settlement_price" in item.get_requirements().inputs
    result = ResolvedForward(instrument=item, as_of=NOW, settlement_price="12.25")
    assert result.settlement_price == Decimal("12.25")
    assert item.pricing_terms.fixed_price == Decimal("-2.50")


def test_legs_and_strip(forward):
    assert ForwardLeg is InstrumentLeg
    march = replace(forward, instrument_id="MAR", contract_id="C2",
                    delivery_terms=ForwardDeliveryTerms(delivery_start=END, delivery_end=date(2027, 4, 1)))
    periods = [forward, march]
    strip = ForwardStrip(strip_id="SPRING", forwards=periods)
    periods.clear()
    assert strip.forwards == (forward, march)
    with pytest.raises(ForwardValidationError):
        replace(strip, forwards=(march, forward))
    legs = [ForwardLeg(leg_id=f.instrument_id, ratio=1, direction=direction,
                       instrument_reference=InstrumentReference(instrument_id=f.instrument_id, version=f.version))
            for f, direction in zip(strip.forwards, ("long", "short"))]
    spread = replace(forward, instrument_id="SPREAD", contract_type="spread", legs=legs)
    assert spread.get_terms().legs == tuple(legs)
    assert {d.target_id for d in spread.get_dependencies() if d.dependency_type == "instrument"} == {"FEB", "MAR"}
    with pytest.raises(ForwardValidationError):
        replace(spread, legs=legs[:1] * 2)


def test_invalid_definitions(forward):
    with pytest.raises(ForwardValidationError):
        replace(forward, pricing_terms=replace(forward.pricing_terms, fixed_price=None))
    with pytest.raises(ForwardValidationError):
        replace(forward, quantity_terms=ForwardQuantityTerms(unit="MWh"))
    with pytest.raises(ForwardValidationError):
        replace(forward, effective_date=END)
    with pytest.raises(ForwardValidationError):
        replace(forward, conventions=ForwardConventions(effective_period=EffectivePeriod(end=TRADE)))


def test_external_provider_and_cutoff(forward):
    class Demo:
        def get_forward(self, instrument_id, *, context):
            return {forward.instrument_id: forward}[instrument_id]

    provider = Demo()
    snapshot = ObservationSnapshot(snapshot_id="SNAP", as_of=NOW, observations=())
    context = ForwardContext(as_of=NOW, observation_snapshot=snapshot)
    assert isinstance(provider, ForwardProvider)
    assert provider.get_forward("FEB", context=context) is forward
    with pytest.raises(ForwardValidationError):
        replace(context, as_of=NOW - timedelta(hours=1))


def test_market_observation_is_external(forward):
    from commodex.instruments.observables.types import ObservableReference, Observation, ObservationKey, ObservationValue

    quote = Observation(
        observation_id="QUOTE", observable_reference=ObservableReference(observable_id="GAS.FEB"),
        observation_key=ObservationKey(observation_date=TRADE), published_at=NOW, status="final",
        value=ObservationValue(value_type="decimal", value=Decimal("25"), currency="USD", unit="USD/MWh"),
    )
    snapshot = ObservationSnapshot(snapshot_id="MARKET", as_of=NOW, observations=(quote,))
    context = ForwardContext(as_of=NOW, observation_snapshot=snapshot)
    assert context.observation_snapshot.observations[0].value.value == 25
    assert forward.get_terms().pricing.fixed_price == Decimal("-2.50")
    assert not forward.get_required_observations()
