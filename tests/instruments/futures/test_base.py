"""Futures base: product, listed contract, trade, holding and strategy kept separate."""

from __future__ import annotations

import dataclasses
import re
from datetime import UTC, date, datetime, time
from decimal import Decimal as D
from pathlib import Path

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
from commodex.instruments.base.enums import InstrumentType
from commodex.instruments.base.references import LocationReference, MarketReference
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference

T = fu.ListingStatus
EVENING = datetime(2027, 2, 10, 23, 30, tzinfo=UTC)  # 17:30 in Chicago


def lifecycle(product="ZC", contract="ZC-2027-03", **events) -> ContractLifecycle:
    def event(kind, day, index=0):
        return ContractEvent(contract_id=contract, event_type=ContractEventType(kind), occurrence_index=index,
                             value=day, applicability=EventApplicability.REQUIRED,
                             status=EventResolutionStatus.CONFIRMED, rule_id=f"rule.{kind}", rule_version="1")

    return ContractLifecycle(
        contract=ContractReference(contract_id=contract, product_id=product, tenor=YearMonth(2027, 3)),
        definition_version="1", events=tuple(event(k, d) for k, d in events.items()), windows=(),
        settlement_method=SettlementMethod.PHYSICAL, as_of=None, recorded_as_of=None,
        registry_hash="synthetic", completeness=LifecycleCompleteness.COMPLETE)


CORN_EVENTS = {"ANN": date(2025, 12, 1), "FTD": date(2025, 12, 15), "FND": date(2027, 2, 26),
               "LTD": date(2027, 3, 12), "FSD": date(2027, 3, 12), "LDD": date(2027, 3, 16)}


def corn_economics():
    return fu.ContractEconomics(contract_size=5000, size_unit="bu", currency="usd", quotation_unit="USc/bu",
                                price_scale=D("0.01"), tick_size=D("0.25"))


def corn_product(**changes):
    terms = {
        "product_id": "ZC",
        "specification": SpecificationReference(specification_id="SYNTHETIC.CORN"),
        "commodity": CommodityReference(commodity_id="CORN"),
        "market_reference": MarketReference(market_id="SYNTHETIC.CBOT", market_type="exchange"),
        "economics": corn_economics(),
        "settlement_terms": fu.FuturesSettlementTerms(
            final_settlement="physical", final_price=fu.FinalPriceTerms(source="exchange_settlement")),
        "delivery_terms": fu.FuturesDeliveryTerms(delivery_style="single_window",
                                               locations=(LocationReference(location_id="SYNTHETIC.ILLINOIS"),)),
        "price_limits": fu.FuturesPriceLimits(absolute_move=D(30), expansions=(D(45),)),
        "conventions": fu.FuturesConventions(timezone="America/Chicago", trading_day_close=time(13, 20)),
    }
    return fu.FuturesProduct(**{**terms, **changes})


def corn(month=3, **events):
    return corn_product().create_instrument(
        maturity=fu.FuturesMaturity.monthly(2027, month),
        lifecycle=lifecycle(contract=f"ZC-2027-{month:02d}", **(events or CORN_EVENTS)))


def cash_product():
    return corn_product(
        product_id="BRN", settlement_terms=fu.FuturesSettlementTerms(
            final_settlement="cash", final_price=fu.FinalPriceTerms(source="index_fixing",
                                                                    observable_id="SYNTHETIC.BRENT.INDEX")),
        delivery_terms=None, economics=fu.ContractEconomics(contract_size=1000, size_unit="bbl", currency="USD",
                                                            quotation_unit="USD/bbl", tick_size=D("0.01")))


def brent(month=3):
    return cash_product().create_instrument(maturity=fu.FuturesMaturity.monthly(2027, month),
                                            lifecycle=lifecycle(product="BRN", contract=f"BRN-2027-{month:02d}",
                                                                FTD=date(2025, 1, 2), LTD=date(2027, 1, 29)))


def trade(instrument, side, contracts, price, when=datetime(2027, 2, 10, 15, tzinfo=UTC), tid="T1", account="A1"):
    return fu.FuturesTrade(trade_id=tid, instrument=instrument, account_id=account, side=side, contracts=contracts,
                           price=D(price), executed_at=when)


class TestEconomics:
    def test_cents_are_converted_before_any_amount(self) -> None:
        economics = corn_economics()
        assert economics.point_value == D("50.00") and economics.tick_value == D("12.5000")
        # A 10 cent rise on 3 contracts is 3 x 5,000 bu x 0.10 USD = 1,500 USD, not 150,000.
        assert economics.value_of_move(D(10), 3) == D("1500.00")
        assert economics.notional(D("450.25"), -2) == D("-45025.0000")
        with pytest.raises(fu.FuturesValidationError, match="does not equal"):
            dataclasses.replace(economics, tick_value=D(1250))

    def test_price_limits_from_prior_settlement(self) -> None:
        limits = fu.FuturesPriceLimits(absolute_move=D("0.30"), fraction=D("0.07"), expansions=(D("0.45"),),
                                       floor=D(0))
        assert limits.band(D("4.50")) == (D("4.20"), D("4.80"))  # 0.30 is narrower than 7% (0.315)
        assert limits.band(D("4.50"), stage=1) == (D("4.05"), D("4.95"))
        assert limits.band(D("0.20")) == (D("0.1860"), D("0.2140"))  # 7% of a low price is the narrower move
        floored = fu.FuturesPriceLimits(absolute_move=D("0.30"), floor=D(0))
        assert floored.band(D("0.20")) == (D(0), D("0.50"))  # negative prices barred by the floor
        assert not limits.within(D("4.81"), D("4.50"))
        with pytest.raises(fu.FuturesValidationError, match="widen"):
            fu.FuturesPriceLimits(absolute_move=D("0.30"), expansions=(D("0.20"),))


class TestInstrument:
    def test_listed_contract_has_no_price_or_side(self) -> None:
        names = {f.name for f in dataclasses.fields(fu.FuturesInstrument)}
        assert not names & {"price", "contract_price", "direction", "side", "quantity"}

    def test_product_creates_listed_contracts_and_base_instrument(self) -> None:
        march = corn()
        assert march.instrument_id == "ZC-2027-03" and march.maturity.code == "H27"
        base = march.as_base_instrument()
        assert base.instrument_type is InstrumentType.FUTURE and base.terms.currency == "USD"
        assert base.terms.quantity_definition.quantity == D(5000) and base.terms.maturity_date == date(2027, 3, 12)
        assert march.get_settlement_definition().settlement_method == "physical"
        assert (march.first_notice_date, march.last_trading_date) == (date(2027, 2, 26), date(2027, 3, 12))

    def test_inconsistent_definitions_are_rejected(self) -> None:
        with pytest.raises(fu.InvalidFuturesContractError, match="needs delivery terms"):
            corn_product(delivery_terms=None)
        with pytest.raises(fu.InvalidFuturesContractError, match="no delivery terms"):
            dataclasses.replace(cash_product(), delivery_terms=corn_product().delivery_terms)
        with pytest.raises(fu.InvalidFuturesContractError, match="belongs to product BRN"):
            corn_product().create_instrument(maturity=fu.FuturesMaturity.monthly(2027, 3),
                                             lifecycle=lifecycle(product="BRN"))
        with pytest.raises(fu.InvalidFuturesContractError, match="lists monthly"):
            corn_product().create_instrument(maturity=fu.FuturesMaturity.daily(date(2027, 3, 3)),
                                             lifecycle=lifecycle())
        with pytest.raises(fu.InvalidFuturesMaturityError, match="whole calendar month"):
            fu.FuturesMaturity(maturity_type="monthly", start=date(2027, 3, 2), end=date(2027, 3, 31))

    def test_classification_comes_from_terms_and_listing_from_events(self) -> None:
        march = corn(SUSP=date(2026, 6, 1), RESUME=date(2026, 6, 3), **CORN_EVENTS)
        c = march.classify(on=date(2026, 6, 2))
        assert (c.final_settlement, c.delivery, c.maturity, c.size, c.listing) == (
            "physical", "single_window", "monthly", "standard", T.SUSPENDED)
        status = {day: march.classify(on=day).listing for day in
                  (date(2025, 11, 1), date(2025, 12, 5), date(2026, 1, 5), date(2027, 3, 13))}
        assert list(status.values()) == [T.PROJECTED, T.LISTED, T.TRADING, T.EXPIRED]
        assert brent().classification.delivery is None and brent().classification.final_price == "index_fixing"

    def test_requirements_follow_settlement_style(self) -> None:
        physical = corn().get_requirements()
        notices = {r.event_type: r.due for r in physical.of_kind("notice")}
        assert notices[ContractEventType.FND] == date(2027, 2, 26)
        assert physical.undated  # intention and assignment dates are not in this lifecycle: visible, not hidden
        cash = brent().get_requirements()
        assert not cash.of_kind("notice") and cash.of_kind("price")[1].observable_id == "SYNTHETIC.BRENT.INDEX"


class TestTradesAndHoldings:
    def test_trades_are_on_tick_and_dated_by_convention(self) -> None:
        march = corn()
        assert trade(march, "buy", 2, "450.25").trade_date == date(2027, 2, 10)
        assert trade(march, "buy", 2, "450.25", when=EVENING).trade_date == date(2027, 2, 11)  # after the close
        friday_evening = datetime(2027, 2, 12, 22, tzinfo=UTC)
        assert trade(march, "buy", 1, "450", when=friday_evening).trade_date == date(2027, 2, 15)
        with pytest.raises(fu.InvalidFuturesPriceError, match="tick size"):
            trade(march, "buy", 1, "450.10")
        with pytest.raises(fu.FuturesValidationError, match="stopped trading"):
            trade(march, "buy", 1, "450", when=datetime(2027, 3, 15, 15, tzinfo=UTC))
        with pytest.raises(fu.InvalidFuturesQuantityError):
            trade(march, "buy", 0, "450")

    def test_holding_nets_offsets_or_keeps_gross(self) -> None:
        march = corn()
        trades = [trade(march, "buy", 5, "450", tid="T1"),
                  trade(march, "sell", 3, "455", tid="T2", when=datetime(2027, 2, 11, 15, tzinfo=UTC)),
                  trade(march, "sell", 4, "452", tid="T3", when=datetime(2027, 2, 12, 15, tzinfo=UTC))]
        as_of = datetime(2027, 2, 13, tzinfo=UTC)
        net = fu.FuturesHolding.from_trades(holding_id="H1", account_id="A1", instrument=march, trades=trades,
                                            as_of=as_of)
        assert (net.long_contracts, net.short_contracts, net.net_contracts) == (0, 2, -2)
        gross = fu.FuturesHolding.from_trades(holding_id="H1", account_id="A1", instrument=march, trades=trades,
                                              as_of=as_of, gross=True)
        assert (gross.long_contracts, gross.short_contracts, gross.net_contracts) == (5, 7, -2)
        with pytest.raises(fu.FuturesHoldingError, match="another account"):
            fu.FuturesHolding.from_trades(holding_id="H1", account_id="A2", instrument=march, trades=trades,
                                          as_of=as_of)

    def test_holdings_close_at_expiry(self) -> None:
        when = datetime(2027, 1, 30, tzinfo=UTC)
        cash = fu.FuturesHolding(holding_id="H", account_id="A", instrument=brent(), as_of=when, long_contracts=4)
        closed = cash.at_expiry(when)
        assert closed.status is fu.HoldingStatus.EXPIRED and closed.net_contracts == 0
        assert closed.expired_contracts == 4 and not closed.is_open
        physical = fu.FuturesHolding(holding_id="H", account_id="A", instrument=corn(), as_of=when, short_contracts=2)
        assert physical.at_expiry(when).status is fu.HoldingStatus.IN_DELIVERY
        with pytest.raises(fu.FuturesHoldingError, match="no open contracts"):
            fu.FuturesHolding(holding_id="H", account_id="A", instrument=brent(), as_of=when, long_contracts=1,
                              status="expired")
        elective = dataclasses.replace(cash_product(), settlement_terms=fu.FuturesSettlementTerms(
            final_settlement="elective", elective_default="cash",
            final_price=fu.FinalPriceTerms(source="exchange_settlement")),
            delivery_terms=corn_product().delivery_terms)
        holding = fu.FuturesHolding(
            holding_id="H", account_id="A", as_of=when, long_contracts=1,
            instrument=elective.create_instrument(maturity=fu.FuturesMaturity.monthly(2027, 3),
                                                  lifecycle=lifecycle(product="BRN")))
        assert holding.at_expiry(when).status is fu.HoldingStatus.EXPIRED  # follows the elective default


class TestStrategies:
    def test_spread_strip_and_package_price(self) -> None:
        march, may, july = corn(3), corn(5), corn(7)
        spread = fu.FuturesStrategy(strategy_id="S1", structure="spread",
                                    legs=(fu.StrategyLeg(instrument=march, ratio=1),
                                          fu.StrategyLeg(instrument=may, ratio=-1)))
        assert spread.package_price({"ZC-2027-03": "450.25", "ZC-2027-05": "458.50"}) == D("-8.25")
        assert spread.contracts_for(-3) == {"ZC-2027-03": -3, "ZC-2027-05": 3}
        with pytest.raises(fu.InvalidFuturesStrategyError, match="opposite sign"):
            fu.FuturesStrategy(strategy_id="S2", structure="spread", legs=(fu.StrategyLeg(instrument=march, ratio=1),
                                                                          fu.StrategyLeg(instrument=may, ratio=1)))
        with pytest.raises(fu.InvalidFuturesStrategyError, match="consecutive"):
            fu.FuturesStrategy(strategy_id="S3", structure="strip", legs=(fu.StrategyLeg(instrument=march, ratio=1),
                                                                         fu.StrategyLeg(instrument=july, ratio=1)))
        april = corn(4)
        strip = fu.FuturesStrategy(strategy_id="S4", structure="strip", legs=(
            fu.StrategyLeg(instrument=march, ratio=1), fu.StrategyLeg(instrument=april, ratio=1)))
        assert strip.classification.structure is fu.FuturesStructure.STRIP


class TestBoundaries:
    def test_futures_never_imports_forwards_or_spot(self) -> None:
        package = Path(fu.__file__).parent
        pattern = re.compile(r"^\s*(from|import)\s+[.\w]*\b(forwards|spot)\b", re.MULTILINE)
        offenders = [str(p.relative_to(package)) for p in package.rglob("*.py")
                     if pattern.search(p.read_text(encoding="utf-8"))]
        assert offenders == []

    def test_forwards_and_spot_never_import_futures(self) -> None:
        root = Path(fu.__file__).parent.parent
        pattern = re.compile(r"^\s*(from|import)\s+[.\w]*\bfutures\b", re.MULTILINE)
        offenders = [str(p.relative_to(root)) for family in ("forwards", "spot")
                     for p in (root / family).rglob("*.py") if pattern.search(p.read_text(encoding="utf-8"))]
        assert offenders == []

    def test_context_and_conventions(self) -> None:
        context = fu.FuturesContext(as_of=datetime(2027, 3, 1, tzinfo=UTC))
        assert context.effective_at == context.cutoff and context.knows(datetime(2027, 2, 28, tzinfo=UTC))
        with pytest.raises(fu.FuturesValidationError, match="after the knowledge cutoff"):
            fu.FuturesContext(as_of=datetime(2027, 3, 1, tzinfo=UTC), effective_at=datetime(2027, 3, 2, tzinfo=UTC))
        with pytest.raises(fu.FuturesValidationError, match="time zone"):
            fu.FuturesConventions(trading_day_close=time(17))
