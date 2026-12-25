"""Futures trading: fills, blocks, TAS and TAM, exchanges for related positions, spread allocation and give-ups."""

from __future__ import annotations

import dataclasses
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from commodex.core.calendar.lifecycle.enums import (
    ContractEventType,
    EventApplicability,
    EventResolutionStatus,
    LifecycleCompleteness,
    SettlementMethod,
)
from commodex.core.calendar.lifecycle.types import (
    ContractEvent,
    ContractLifecycle,
    ContractReference,
)
from commodex.core.calendar.types import YearMonth
from commodex.instruments import futures as fu
from commodex.instruments.base.references import LocationReference, MarketReference
from commodex.instruments.base.types import InstrumentReference, PartyReference
from commodex.instruments.futures import contracts as fc
from commodex.instruments.futures import trading as ft
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.trading.block_trades import (
    BlockTradeSpecification,
)
from commodex.instruments.specifications.types import SpecificationReference

T0 = datetime(2027, 1, 5, 15, tzinfo=UTC)


def lifecycle(product, maturity):
    ltd = maturity.start - timedelta(days=10)
    contract = f"{product}-{maturity.name}"
    event = ContractEvent(contract_id=contract, event_type=ContractEventType.LTD, occurrence_index=0, value=ltd,
                          applicability=EventApplicability.REQUIRED, status=EventResolutionStatus.CONFIRMED,
                          rule_id="rule.LTD", rule_version="1")
    return ContractLifecycle(
        contract=ContractReference(contract_id=contract, product_id=product, tenor=YearMonth(2027, 3)),
        definition_version="1", events=(event,), windows=(), settlement_method=SettlementMethod.PHYSICAL, as_of=None,
        recorded_as_of=None, registry_hash="synthetic", completeness=LifecycleCompleteness.COMPLETE)


PRODUCT = fc.physical_product(
    product_id="CL", specification=SpecificationReference(specification_id="SYNTHETIC.WTI"),
    commodity=CommodityReference(commodity_id="WTI"),
    market_reference=MarketReference(market_id="SYNTHETIC.NYMEX", market_type="exchange"),
    economics=fu.ContractEconomics(contract_size=1000, size_unit="bbl", currency="USD", quotation_unit="USD/bbl",
                                   tick_size=D("0.01")),
    delivery_terms=fu.FuturesDeliveryTerms(delivery_style="single_window",
                                           locations=(LocationReference(location_id="SYNTHETIC.CUSHING"),)),
    assignment_method="pro_rata")


def wti(month):
    maturity = fu.FuturesMaturity.monthly(2027, month)
    return PRODUCT.create_instrument(maturity=maturity, lifecycle=lifecycle("CL", maturity))


def fill(fid, contracts, price, minutes=0):
    return ft.Fill(fill_id=fid, instrument=wti(3), side="buy", contracts=contracts, price=D(price),
                   executed_at=T0 + timedelta(minutes=minutes))


class TestExecutions:
    def test_partial_fills_corrections_and_busts_keep_history(self) -> None:
        order = ft.ExecutionRecord(order_id="O1", account_id="A1", ordered_contracts=10,
                                   fills=(fill("F1", 4, "70.10"), fill("F2", 3, "70.12", 1)))
        assert order.status() is ft.ExecutionStatus.PARTIALLY_FILLED and order.filled_contracts() == 7
        assert order.average_price() == (D("70.10") * 4 + D("70.12") * 3) / 7
        corrected = order.with_correction(ft.FillCorrection(
            correction_id="C1", fill_id="F2", recorded_at=T0 + timedelta(hours=1), price=D("70.02")))
        busted = corrected.with_bust(ft.FillBust(bust_id="B1", fill_id="F1", recorded_at=T0 + timedelta(hours=2)))
        trades = busted.trades()
        assert [(t.trade_id, t.price, t.contracts) for t in trades] == [("F2", D("70.02"), 3)]
        before = busted.trades(as_of=T0 + timedelta(minutes=30))  # as known before the correction and bust
        assert [(t.trade_id, t.price) for t in before] == [("F1", D("70.10")), ("F2", D("70.12"))]
        assert [v.price for v in busted.history("F2")] == [D("70.12"), D("70.02")]
        assert busted.history("F1")[-1].busted
        full = busted.with_fill(fill("F3", 7, "70.05", 5))
        assert full.status() is ft.ExecutionStatus.FILLED
        with pytest.raises(fu.InvalidFuturesQuantityError, match="exceed"):
            full.with_fill(fill("F4", 1, "70.05", 6))

    def test_trade_and_clearing_dates(self) -> None:
        late = ft.Fill(fill_id="F9", instrument=wti(3), side="sell", contracts=1, price=D("70.00"),
                       executed_at=T0, trade_date=date(2027, 1, 5), clearing_date=date(2027, 1, 6))
        trade = ft.ExecutionRecord(order_id="O2", account_id="A1", ordered_contracts=1, fills=(late,)).trades()[0]
        assert (trade.trade_date, trade.clearing_date) == (date(2027, 1, 5), date(2027, 1, 6))
        with pytest.raises(fu.FuturesValidationError, match="on or after its trade date"):
            fu.FuturesTrade(trade_id="X", instrument=wti(3), account_id="A", side="buy", contracts=1,
                            price=D(70), executed_at=T0, trade_date=date(2027, 1, 5), clearing_date=date(2027, 1, 4))


class TestBlocks:
    def test_checked_against_supplied_thresholds(self) -> None:
        threshold = ft.BlockThreshold.from_specification(
            BlockTradeSpecification(eligible=True, minimum=D(25)), product_id="CL",
            reporting_deadline=timedelta(minutes=15))
        trade = fu.FuturesTrade(trade_id="B1", instrument=wti(3), account_id="A1", side="buy", contracts=30,
                                price=D("70.00"), executed_at=T0)
        assert ft.check_block(ft.BlockTrade(trade=trade, agreed_at=T0, reported_at=T0 + timedelta(minutes=10)),
                              [threshold])
        late = ft.check_block(ft.BlockTrade(trade=trade, agreed_at=T0, reported_at=T0 + timedelta(minutes=20)),
                              [threshold])
        assert not late and "after the deadline" in late.reasons[0]
        pending = ft.check_block(ft.BlockTrade(trade=trade, agreed_at=T0), [threshold], as_of=T0 + timedelta(minutes=5))
        assert pending and pending.pending_report
        small = fu.FuturesTrade(trade_id="B2", instrument=wti(3), account_id="A1", side="buy", contracts=5,
                                price=D("70.00"), executed_at=T0)
        assert "below the block minimum" in ft.check_block(ft.BlockTrade(trade=small, agreed_at=T0),
                                                           [threshold]).reasons[0]
        assert "no block threshold" in ft.check_block(ft.BlockTrade(trade=trade, agreed_at=T0), []).reasons[0]


class TestTradeAtSettlement:
    def test_open_and_unpriced_until_settlement_is_published(self) -> None:
        tas = ft.SettlementRelativeTrade(trade_id="TAS1", instrument=wti(3), account_id="A1", side="buy", contracts=5,
                                         kind="settlement", differential=D("-0.02"), executed_at=T0,
                                         session_date=date(2027, 1, 5), max_ticks=10)
        assert tas.status() is ft.TradeAtStatus.UNPRICED and tas.price() is None and tas.priced_trade() is None
        settle = ft.PublishedReference(instrument_id=wti(3).instrument_id, session_date=date(2027, 1, 5),
                                       kind="settlement", price=D("70.155"),
                                       published_at=datetime(2027, 1, 5, 19, 45, tzinfo=UTC))
        assert tas.price(settle, as_of=datetime(2027, 1, 5, 19, tzinfo=UTC)) is None  # not yet published then
        priced = tas.priced_trade(settle)
        assert priced.price == D("70.135") and priced.off_tick  # settlement finer than the tick
        # Yesterday's settlement, or another contract's, can never price it.
        with pytest.raises(fu.InvalidFuturesPriceError, match="prices from the settlement"):
            tas.price(ft.PublishedReference(instrument_id=wti(3).instrument_id, session_date=date(2027, 1, 4),
                                            kind="settlement", price=D(70), published_at=T0))
        with pytest.raises(fu.InvalidFuturesPriceError, match="exceeds 10 ticks"):
            ft.SettlementRelativeTrade(trade_id="TAS2", instrument=wti(3), account_id="A1", side="buy", contracts=1,
                                       kind="settlement", differential=D("0.11"), executed_at=T0,
                                       session_date=date(2027, 1, 5), max_ticks=10)

    def test_trade_at_marker(self) -> None:
        tam = ft.SettlementRelativeTrade(trade_id="TAM1", instrument=wti(3), account_id="A1", side="sell",
                                         contracts=2, kind="marker", marker_id="LONDON.1630", differential=D("0.01"),
                                         executed_at=T0, session_date=date(2027, 1, 5))
        marker = ft.PublishedReference(instrument_id=wti(3).instrument_id, session_date=date(2027, 1, 5),
                                       kind="marker", marker_id="LONDON.1630", price=D("70.40"),
                                       published_at=datetime(2027, 1, 5, 17, tzinfo=UTC))
        assert tam.priced_trade(marker).price == D("70.41")
        with pytest.raises(fu.FuturesValidationError, match="names its marker"):
            ft.SettlementRelativeTrade(trade_id="TAM2", instrument=wti(3), account_id="A1", side="sell", contracts=1,
                                       kind="marker", differential=D(0), executed_at=T0,
                                       session_date=date(2027, 1, 5))


class TestExchangeForRelated:
    def test_futures_leg_linked_to_a_physical_leg(self) -> None:
        trade = fu.FuturesTrade(trade_id="E1", instrument=wti(3), account_id="A1", side="buy", contracts=10,
                                price=D("70.00"), executed_at=T0)
        physical = ft.RelatedLeg(leg_type="physical", reference=InstrumentReference(instrument_id="PHYS-778"),
                                 commodity=CommodityReference(commodity_id="WTI"), side="sell",
                                 quantity=D(420000), unit="gal")
        efp = ft.ExchangeForRelated(efr_id="EFP1", mechanism="exchange_for_physical", futures_trade=trade,
                                    related=physical, agreed_at=T0)
        assert efp.check_equivalence().related_quantity == 10000  # 420,000 gal = 10,000 bbl
        short = ft.ExchangeForRelated(efr_id="EFP2", mechanism="exchange_for_physical", futures_trade=trade,
                                      related=dataclasses.replace(physical, quantity=D(399000)),
                                      agreed_at=T0)
        assert not short.check_equivalence() and short.check_equivalence(D("0.05"))
        with pytest.raises(fu.FuturesValidationError, match="opposite directions"):
            ft.ExchangeForRelated(efr_id="EFP3", mechanism="exchange_for_physical", futures_trade=trade,
                                  related=ft.RelatedLeg(leg_type="physical", reference=physical.reference,
                                                        commodity=physical.commodity, side="buy", quantity=D(10000),
                                                        unit="bbl"), agreed_at=T0)
        with pytest.raises(fu.FuturesValidationError, match="cannot have a physical leg"):
            ft.ExchangeForRelated(efr_id="EFR1", mechanism="exchange_for_risk", futures_trade=trade,
                                  related=physical, agreed_at=T0)
        with pytest.raises(fu.InvalidFuturesQuantityError, match="stated conversion factor"):
            ft.ExchangeForRelated(efr_id="EFP4", mechanism="exchange_for_physical", futures_trade=trade,
                                  related=ft.RelatedLeg(leg_type="physical", reference=physical.reference,
                                                        commodity=physical.commodity, side="sell",
                                                        quantity=D(1360), unit="t"), agreed_at=T0)


class TestSpreads:
    def test_leg_prices_reproduce_the_package_exactly(self) -> None:
        march, april = wti(3), wti(4)
        spread = fu.FuturesStrategy(strategy_id="CL-H7J7", structure="spread", legs=(
            fu.StrategyLeg(instrument=march, ratio=1), fu.StrategyLeg(instrument=april, ratio=-1)))
        allocation = ft.allocate_legs(spread, D("-0.35"), {march.instrument_id: D("70.10")})
        assert allocation.prices == {march.instrument_id: D("70.10"), april.instrument_id: D("70.45")}
        assert spread.package_price(allocation.prices) == D("-0.35")
        execution = ft.SpreadExecution(execution_id="S1", strategy=spread, account_id="A1", side="sell", packages=3,
                                       package_price=D("-0.35"), executed_at=T0)
        legs = execution.leg_trades(allocation)
        assert [(t.instrument.instrument_id, t.side, t.contracts, t.price) for t in legs] == [
            (march.instrument_id, fu.TradeSide.SELL, 3, D("70.10")),
            (april.instrument_id, fu.TradeSide.BUY, 3, D("70.45"))]

    def test_balancing_leg_must_be_exact_and_on_tick(self) -> None:
        march, april, may = wti(3), wti(4), wti(5)
        fly = fu.FuturesStrategy(strategy_id="FLY", structure="multi_leg", legs=(
            fu.StrategyLeg(instrument=march, ratio=1), fu.StrategyLeg(instrument=april, ratio=-2),
            fu.StrategyLeg(instrument=may, ratio=1)))
        ok = ft.allocate_legs(fly, D("0.04"), {march.instrument_id: D("70.10"), may.instrument_id: D("70.60")})
        assert ok.prices[april.instrument_id] == D("70.33")
        with pytest.raises(fu.InvalidFuturesPriceError, match="off the tick grid"):
            ft.allocate_legs(fly, D("0.05"), {march.instrument_id: D("70.10"), may.instrument_id: D("70.60")})
        with pytest.raises(fu.InvalidFuturesStrategyError, match="except one"):
            ft.allocate_legs(fly, D("0.04"), {march.instrument_id: D("70.10")})


class TestGiveUps:
    def test_allocation_status_and_clearing(self) -> None:
        trade = fu.FuturesTrade(trade_id="T1", instrument=wti(3), account_id="EXEC-HOUSE", side="buy", contracts=10,
                                price=D("70.00"), executed_at=T0)
        executing, clearing = PartyReference(party_id="BROKER.EXEC"), PartyReference(party_id="BROKER.CLEAR")
        parts = ft.split_give_up(trade, {"CLIENT-1": 6, "CLIENT-2": 4}, executing_broker=executing,
                                 clearing_broker=clearing, requested_at=T0, deadline=T0 + timedelta(hours=4))
        first, second = parts
        assert first.status_at(T0 + timedelta(hours=1)) is ft.AllocationStatus.PENDING
        accepted = first.accept(T0 + timedelta(hours=1))
        cleared = accepted.cleared_trade(T0 + timedelta(hours=2))
        assert (cleared.account_id, cleared.contracts, cleared.cleared_with) == ("CLIENT-1", 6, clearing)
        assert second.status_at(T0 + timedelta(hours=5)) is ft.AllocationStatus.LAPSED
        assert second.cleared_trade(T0 + timedelta(hours=5)).cleared_with == executing  # stays with the executor
        rejected = second.reject(T0 + timedelta(hours=1), "unknown account")
        assert rejected.status_at(T0 + timedelta(hours=2)) is ft.AllocationStatus.REJECTED
        with pytest.raises(fu.FuturesValidationError, match="already accepted"):
            accepted.reject(T0 + timedelta(hours=2), "late")
        with pytest.raises(fu.InvalidFuturesQuantityError, match="total 9"):
            ft.split_give_up(trade, {"CLIENT-1": 9}, executing_broker=executing, clearing_broker=clearing,
                             requested_at=T0)
