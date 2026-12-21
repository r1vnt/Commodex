"""Synthetic supplied executions and award conversions."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from commodex.instruments.spot import (
    CommodityReference, MarketReference, PartyReference, QuantityTerms, SpecificationReference,
    SpotContract, SpotDeliveryTerms, SpotProduct, SpotSettlementTerms, SpotValidationError, markets as m,
)
from commodex.instruments.spot.contracts import BilateralTerms, ElectronicTerms, ExchangeTerms, OTCTerms, fixed_price
from commodex.instruments.spot.references import InstrumentReference

NOW = datetime(2027, 1, 1, 12, tzinfo=UTC)
OWNER = PartyReference(party_id="OWNER")
PRODUCT = SpotProduct(product_id="POWER", specification=SpecificationReference(specification_id="SPEC"),
                      commodity=CommodityReference(commodity_id="ELECTRICITY"), contract_type="physical")
TERMS = dict(trade_date=NOW.date(), delivery_terms=SpotDeliveryTerms(delivery_mechanism="grid"),
             settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery", settlement_currency="EUR"))
QUOTE = dict(currency="EUR", quotation_unit="EUR/MWh")


def allocation(key, *, price=-2, quantity=4, tender=None):
    winner = PartyReference(party_id=f"P{key}")
    fields = dict(award_id=key, winner=winner, instrument=InstrumentReference(instrument_id=f"I{key}"),
                  quantity=quantity, unit="MWh", price=price, **QUOTE)
    if tender:
        award = m.TenderAward(tender_id="T", tender_type=tender, **fields)
    else:
        award = m.AuctionResult(auction_id="A", **fields)
    buyer, seller = (OWNER, winner) if tender == "procurement" else (winner, OWNER)
    return m.AwardAllocation.from_product(
        product=PRODUCT, award=award, trade_id=f"TR{key}", contract_id=f"C{key}",
        parties=BilateralTerms(buyer=buyer, seller=seller), **TERMS,
    )


@pytest.mark.parametrize("style", ["ascending", "descending", "sealed_bid"])
def test_uniform_price_multi_lot_partial(style):
    lot = m.AwardLot(lot_id="L", quantity=10, unit="MWh", clearing_price=-2,
                     allocations=[allocation("1"), allocation("2", quantity="5.1")])
    other = replace(lot, lot_id="M", clearing_price=0, allocations=[allocation("3", price=0, quantity=10)])
    result = m.AuctionAwards(organiser=OWNER, direction="sell", auction_id="A", pricing="uniform_price",
                             lots=[lot, other], auction_format=style, rule_references=["RULES"])
    assert lot.remaining_quantity == Decimal(".9")
    assert other.remaining_quantity == 0
    trades = result.to_trades()
    assert [t.counterparty.party_id for t in trades] == ["P1", "P2", "P3"]
    assert [t.execution_price for t in trades] == [-2, -2, 0]
    assert [t.quantity for t in trades] == [4, Decimal("5.1"), 10]
    assert all(t.direction == "sell" and t.execution_method == "auction" for t in trades)
    assert trades == result.to_trades()


def test_partial_winner_in_fully_allocated_lot():
    first = replace(allocation("1"), requested_quantity=7)
    second = allocation("2", quantity=6)
    lot = m.AwardLot(lot_id="L", quantity=10, unit="MWh", allocations=(first, second))
    assert lot.remaining_quantity == 0
    assert first.is_partial is True and second.is_partial is None
    assert replace(second, requested_quantity=6).is_partial is False
    with pytest.raises(SpotValidationError):
        replace(first, requested_quantity=3)


def test_pay_as_bid_and_conflicts():
    lot = m.AwardLot(lot_id="L", quantity=10, unit="MWh",
                     allocations=[allocation("1"), allocation("2", price="2.30")])
    result = m.AuctionAwards(organiser=OWNER, direction="sell", auction_id="A", pricing="pay_as_bid",
                             lots=[lot], auction_format="sealed_bid")
    assert [trade.execution_price for trade in result.to_trades()] == [-2, Decimal("2.30")]
    with pytest.raises(SpotValidationError):
        replace(lot, quantity=7)
    with pytest.raises(SpotValidationError):
        replace(lot, unit="kWh")
    for changes in (dict(direction="buy"), dict(auction_id="B"), dict(lots=[lot, lot]),
                    dict(lots=[lot, replace(lot, lot_id="N")]),
                    dict(pricing="uniform_price", lots=[replace(lot, clearing_price=-2)])):
        with pytest.raises(SpotValidationError):
            replace(result, **changes)


@pytest.mark.parametrize("kind,side", [("procurement", "buy"), ("sales", "sell")])
def test_tenders(kind, side):
    lot = m.AwardLot(lot_id="L", quantity=10, unit="MWh", allocations=[
        allocation("1", tender=kind), allocation("2", tender=kind, price=5)])
    result = m.TenderAwards(organiser=OWNER, tender_id="T", tender_type=kind, lots=[lot])
    assert [t.direction for t in result.to_trades()] == [side, side]
    assert all(t.execution_method == "tender" and t.party == OWNER for t in result.to_trades())
    with pytest.raises(SpotValidationError):
        replace(result, tender_id="OTHER")


@pytest.fixture
def contract():
    instrument = PRODUCT.create_instrument(instrument_id="I", contract_id="C",
        pricing_terms=fixed_price(-2, **QUOTE), quantity_terms=QuantityTerms(quantity=4, unit="MWh"), **TERMS)
    return SpotContract(instrument=instrument, parties=BilateralTerms(buyer=OWNER, seller=PartyReference(party_id="S")))


def record(method, **rules):
    return m.ExecutionRecord(transaction_id="X", instrument=InstrumentReference(instrument_id="I"),
                             executed_at=NOW, source_id="SRC", convention=m.ExecutionConvention(method=method, **rules),
                             quantity=4, execution_price=-2)


def test_exchange_and_platform(contract):
    terms = ExchangeTerms(venue_id="V", rulebook_reference="RULE")
    contract = replace(contract, exchange=terms, electronic=ElectronicTerms(platform_id="P", transaction_id="X"))
    execution = m.ExchangeExecution(contract=contract, record=record("exchange", venue_id="V"))
    assert execution.to_trade(trade_id="TR", direction="buy").execution_method == "exchange"
    platform = m.ElectronicExecution(contract=contract, record=record("electronic_platform"))
    assert platform.to_trade(trade_id="TR", direction="sell").transaction_id == "X"
    for bad in (record("exchange", venue_id="Z"), replace(execution.record, transaction_id="Y"),
                replace(execution.record, quantity=3), replace(execution.record, execution_price=3),
                replace(execution.record, instrument=InstrumentReference(instrument_id="I", version="2"))):
        with pytest.raises(SpotValidationError):
            replace(execution, record=bad)


def test_private_and_physical(contract):
    direct = m.BilateralExecution(contract=contract, record=record("bilateral"))
    assert direct.to_trade(trade_id="T", direction="sell").execution_method == "bilateral"
    private = replace(contract, otc=OTCTerms(confirmation_reference="CONF"))
    otc = m.OTCExecution(contract=private, record=record("otc"))
    assert otc.to_trade(trade_id="T", direction="buy").execution_method == "otc"
    with pytest.raises(SpotValidationError):
        replace(otc, record=record("voice_broker"))
    brokered = replace(otc, record=record("voice_broker"), broker_reference="BROKER")
    assert brokered.to_trade(trade_id="T", direction="buy").execution_method == "voice_broker"
    physical = m.PhysicalMarket(contract=private, market=MarketReference(market_id="M", market_type="physical"),
                                rule_references=["GRID"])
    assert physical.conventions == PRODUCT.conventions
    assert physical.rule_references == ("GRID",)
