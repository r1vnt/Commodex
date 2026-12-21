from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from commodex.instruments.spot import (
    BenchmarkReference, CommodityReference, GradeReference, LocationReference, MarketReference,
    MissingSpotInputError, PartyReference, QuantityTerms, SpecificationReference, SpotContract,
    SpotDeliveryTerms, SpotInstrument, SpotSettlementTerms, SpotValidationError,
)
from commodex.instruments.spot.contracts import (
    AuctionResult, BilateralTerms, CertificateTransfer, DeliveryInstalment, DeliveryQuantityLimits,
    DeliveryReport, ElectronicTerms, ExchangeTerms, Money, NegotiatedTerms, OTCTerms, PhysicalTerms,
    TenderAward, WarehouseReceiptTransfer, cancel_contract, deferred_price, fixed_price, floating_price,
    novate_contract, partial_termination, provisional_price, record_replacement,
)
from commodex.instruments.spot.references import InstrumentReference

DAY = date(2027, 1, 8)
BUYER = PartyReference(party_id="BUYER")
SELLER = PartyReference(party_id="SELLER")
PARTIES = BilateralTerms(buyer=BUYER, seller=SELLER)
OIL = CommodityReference(commodity_id="OIL")
OTHER = CommodityReference(commodity_id="BLEND")
QUOTE = dict(currency="USD", quotation_unit="USD/bbl")


@pytest.fixture
def oil():
    return SpotInstrument(
        instrument_id="CRUDE", contract_id="C1", specification=SpecificationReference(specification_id="S1"),
        commodity=OIL, contract_type="physical", trade_date=DAY,
        quantity_terms=QuantityTerms(quantity=100, unit="bbl", basis="fixed"),
        pricing_terms=fixed_price("75.20", **QUOTE),
        delivery_terms=SpotDeliveryTerms(delivery_mechanism="cargo", delivery_start=DAY,
                                         delivery_end=date(2027, 1, 10), partial_delivery_permitted=True),
        settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery", settlement_currency="EUR"),
    )


def instalment(key, amount):
    return DeliveryInstalment(
        instalment_id=key, quantity=amount, delivery_date=DAY, grade=GradeReference(grade_id=key),
        location=LocationReference(location_id=key), acceptance_condition="LAB", eligible_substitutes=[OTHER],
    )


def report(item, key, amount):
    return DeliveryReport(record_id=key, instalment_id=item.instalment_id, quantity=amount, unit="bbl",
                          commodity=OIL, grade=item.grade, location=item.location)


def test_provisional_otc_cargo(oil):
    final = floating_price(BenchmarkReference(benchmark_id="OIL.INDEX"), differential="1.25", **QUOTE)
    terms = provisional_price("70", final_terms=final)
    delayed = deferred_price(replace(oil, pricing_terms=terms), determination_date=date(2027, 1, 15))
    contract = SpotContract(instrument=delayed, parties=PARTIES, otc=OTCTerms(confirmation_reference="CONF"),
                            negotiated=NegotiatedTerms(agreement_reference="AGR", document_references=["DOC"]))
    trade = contract.record_trade(trade_id="T1", direction="buy")
    assert trade.party == BUYER and trade.execution_price is None
    assert trade.instrument.delivery_terms.delivery_mechanism == "cargo"
    assert trade.instrument.dates.price_determination_date == date(2027, 1, 15)
    assert terms.parameters["provisional_unit_price"] == 70
    assert set(delayed.get_requirements().inputs) == {"final_price", "fx:USD/EUR"}
    assert delayed.get_required_observations()[0].reference_id == "OIL.INDEX"
    with pytest.raises(SpotValidationError):
        deferred_price(replace(oil, pricing_terms=terms), determination_date=date(2027, 1, 9))


def test_election_and_performance(oil):
    plan = PhysicalTerms(limits=DeliveryQuantityLimits("bbl", 90, 110), election_holder="buyer")
    contract = SpotContract(instrument=oil, parties=PARTIES, physical=plan)
    with pytest.raises(MissingSpotInputError):
        contract.record_trade(trade_id="T", direction="buy")
    for amount, holder in ((111, "buyer"), (89, "buyer"), (105, "seller")):
        with pytest.raises(SpotValidationError):
            contract.elect(amount, by=holder)
    a, b = instalment("A", 50), instalment("B", 55)
    elected = contract.elect(105, by="buyer", instalments=[a, b])
    assert contract.quantity is None
    assert elected.record_trade(trade_id="T", direction="sell").quantity == 105
    assert elected.as_base_contract().terms.quantity_definition.quantity == 105
    assert elected.as_base_contract().fingerprint() != contract.as_base_contract().fingerprint()
    half = replace(report(a, "1", 25), accepted=True, evidence_reference="TEST")
    rest = replace(half, record_id="2", commodity=OTHER)
    pending = report(b, "3", 55)
    partial = elected.fulfilment([half, rest, pending])
    assert (partial.accepted, partial.pending, partial.outstanding) == (50, 55, 55)
    assert elected.fulfilment([half, rest, replace(pending, accepted=True, evidence_reference="OK")]).complete
    assert elected.fulfilment([replace(pending, accepted=False)]).outstanding == 105
    for invalid in (half, replace(rest, quantity=26), replace(rest, unit="kg"),
                    replace(rest, evidence_reference=None), replace(rest, location=b.location),
                    replace(rest, commodity=CommodityReference(commodity_id="OTHER"))):
        with pytest.raises(SpotValidationError):
            elected.fulfilment([half, invalid])


@pytest.mark.parametrize("kind", ["auction", "procurement", "sales"])
def test_supplied_awards(oil, kind):
    fields = dict(award_id="A", instrument=InstrumentReference(instrument_id="CRUDE"),
                  winner=SELLER if kind == "procurement" else BUYER, quantity=100, unit="bbl",
                  price=D("75.20"), **QUOTE)
    award = (AuctionResult(auction_id="SOURCE", **fields) if kind == "auction" else
             TenderAward(tender_id="SOURCE", tender_type=kind, **fields))
    contract = SpotContract(instrument=oil, parties=PARTIES, award=award)
    trade = contract.record_trade(trade_id="T", direction="sell")
    assert trade.execution_method == ("auction" if kind == "auction" else "tender")
    assert trade.execution_price == D("75.20")
    for change in (dict(quantity=99), dict(currency="EUR"), dict(price=76), dict(winner=PartyReference(party_id="X"))):
        with pytest.raises(SpotValidationError):
            replace(contract, award=replace(award, **change))


def test_electronic_exchange(oil):
    market = MarketReference(market_id="M", venue_id="V", market_type="exchange")
    contract = SpotContract(instrument=replace(oil, market_reference=market), parties=PARTIES,
                            exchange=ExchangeTerms(venue_id="V", rulebook_reference="RULES"),
                            electronic=ElectronicTerms(platform_id="P", transaction_id="MATCH"))
    assert contract.record_trade(trade_id="T", direction="buy").transaction_id == "MATCH"
    assert contract.as_base_contract().market_type == "exchange"
    with pytest.raises(SpotValidationError):
        replace(contract, otc=OTCTerms(confirmation_reference="X"))


def test_title_and_registry(oil):
    receipt = WarehouseReceiptTransfer(warehouse=LocationReference(location_id="STORE"), receipt_id="W",
                                       title_reference="DOC")
    certificate = CertificateTransfer(registry_id="R", entitlement_reference="E", receiving_account="A")
    for kind, method, transfer in (("warehouse_receipt", "title_transfer", receipt),
                                   ("certificate", "registry_transfer", certificate)):
        instrument = replace(oil, contract_type=kind, delivery_terms=SpotDeliveryTerms(),
                             settlement_terms=SpotSettlementTerms(settlement_method=method))
        contract = SpotContract(instrument=instrument, parties=PARTIES, transfer=transfer)
        assert contract.transfer == transfer
        with pytest.raises(SpotValidationError):
            replace(contract, transfer=None)


def test_history(oil):
    original = SpotContract(instrument=oil, parties=PARTIES)
    revised = original.amend(new_version="2", effective_date=DAY, reason="waiver",
                             compensation=Money(amount=D(25), currency="USD"),
                             negotiated=NegotiatedTerms(agreement_reference="A", assignment_reference="B"))
    assert not original.revisions and original.compensation is None
    assert revised.revisions[0].from_version == "1"
    assert revised.compensation.amount == 25
    other = replace(revised, compensation=Money(amount=D(30), currency="USD"))
    assert revised.as_base_contract().fingerprint() != other.as_base_contract().fingerprint()
    state = original.termination_state()
    evidence = dict(record_id="1", source_id="PARTIES", occurred_at=DAY)
    cut = partial_termination(state, fraction=D("0.2"), agreement_reference="A", **evidence)
    assert cut.state.remaining_fraction == D("0.8")
    assert cancel_contract(state, rule_reference="RULE", **evidence).state.is_terminated
    successor = novate_contract(revised.as_base_contract(), formation_date=DAY, new_contract_id="C2",
                                new_party_references=(BUYER, PartyReference(party_id="NEW")))
    assert successor.replaces_contract_id == "C1"
    assert record_replacement(state, replacement_contract_id="C2", agreement_reference="N", **evidence).state.is_terminated
