"""Section 20: pricing interfaces, plus the bundle, calendar and related-holding changes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal as D

import pytest

from commodex.instruments import futures as fu
from commodex.instruments.futures import contracts as fc
from commodex.instruments.futures import market_data as md
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import settlement as fs
from commodex.instruments.futures.references import CalendarReference
from commodex.instruments.futures.resolution import (
    FuturesResolutionInputs,
    resolve_future,
)
from commodex.instruments.observables.types import CommodityReference

from .test_expiry import (
    BRENT,
    CCP,
    HOLDER,
    MARKET,
    final,
    listed,
    session,
    spec,
    trade,
    utc,
)
from .test_generation import Fixings, holding_at, inputs
from .test_resolution import PRICES, ctx

IID = str(BRENT.instrument_id)


class TestPriceFields:
    def test_fields_never_stand_in_for_each_other(self) -> None:
        t = trade(BRENT, "T1", "A1", "buy", 1, "70.10", utc(2027, 1, 28, 15))
        prices = md.FuturesPriceSet.of([
            md.from_trade(t),
            md.last_price(IID, "70.40", traded_at=utc(2027, 1, 28, 18), received_at=utc(2027, 1, 28, 18),
                          source="SYNTHETIC"),
            *md.from_settlement_book(PRICES, IID),
        ])
        at = utc(2027, 1, 28, 22)
        assert prices.get(IID, "daily_settlement", known_at=at).value == D("69.80")
        assert prices.get(IID, "prior_settlement", known_at=at).value == D("70.50")
        assert prices.get(IID, "trade_price", known_at=at).value == D("70.10")
        assert prices.get(IID, "final_settlement", known_at=at) is None  # not replaced by anything
        early = utc(2027, 1, 28, 19)  # the 28th's price is received at 20:00
        assert prices.get(IID, "daily_settlement", known_at=early).observed_on == date(2027, 1, 27)
        assert prices.get(IID, "prior_settlement", known_at=early) is None  # nothing before the 27th
        assert prices.get(IID, "daily_settlement", known_at=at, on=date(2027, 1, 27)).value == D("70.50")
        assert md.FuturesPriceField.LAST_PRICE not in prices.fields(IID, known_at=utc(2027, 1, 28, 16))

    def test_prior_settlement_is_worked_out_at_each_query(self) -> None:
        prices = md.FuturesPriceSet.of(md.from_settlement_book(PRICES, IID))
        assert not any(p.field is md.FuturesPriceField.PRIOR_SETTLEMENT for p in prices.prices)
        latest = max(p.observed_on for p in prices.prices)
        later = utc(latest.year, latest.month, latest.day, 23)
        prior = prices.get(IID, "prior_settlement", known_at=later)
        daily = prices.get(IID, "daily_settlement", known_at=later)
        assert prior.observed_on < daily.observed_on == latest  # the prior moves on once a newer price arrives

    def test_final_delivery_and_continuous_prices(self) -> None:
        cash = md.from_final(final(BRENT, "71.20"))
        assert cash.field is md.FuturesPriceField.FINAL_SETTLEMENT and not cash.provisional
        estimate = md.from_final(final(BRENT, "71.20", status="estimate"))
        assert estimate.provisional
        delivery = md.from_final(final(BRENT, "455.25", kind="physical_delivery"))
        assert delivery.field is md.FuturesPriceField.DELIVERY_SETTLEMENT
        assert not md.FuturesPriceField.CONTINUOUS_PRICE.tradable and md.FuturesPriceField.DAILY_SETTLEMENT.official
        with pytest.raises(fu.FuturesValidationError, match="has a value"):
            md.FuturesPrice(subject_id=IID, field="last_price", value=None, observed_on=date(2027, 1, 28),
                            observed_at=utc(2027, 1, 28), received_at=utc(2027, 1, 28), source="X")


class TestRequirements:
    def test_curves_declare_their_kind_and_valuation_needs_follow_variation_treatment(self) -> None:
        with pytest.raises(TypeError):
            md.CurveDeclaration(curve_id="C", commodity_id="BRENT", currency="USD")  # kind is required
        stm = {r.role: r for r in md.market_data_requirements(BRENT, valuation_currency="EUR")}
        assert not stm["discount"].required and stm["fx"].subject_id == "USD/EUR"
        ctm = {r.role: r for r in md.market_data_requirements(CTM)}
        assert ctm["discount"].required and "fx" not in ctm

    def test_cost_of_carry_is_for_storable_commodities_only(self) -> None:
        roles = [r.role for r in md.carry_model_requirements(BRENT, storable=True, basis="tank storage")]
        assert roles == ["spot", "financing_rate", "storage_cost", "convenience_yield", "time_to_delivery"]
        with pytest.raises(fu.FuturesValidationError, match="storable commodities only"):
            md.carry_model_requirements(POWER, storable=True, basis="declared anyway")
        with pytest.raises(fu.FuturesValidationError, match="storable commodities only"):
            md.carry_model_requirements(BRENT, storable=False, basis="")


def product(pid, unit="bbl", **settlement):
    return fc.cash_settled_product(
        product_id=pid, specification=spec(pid), commodity=CommodityReference(commodity_id=pid),
        market_reference=MARKET, settlement_options=settlement or None,
        economics=fu.ContractEconomics(contract_size=1000, size_unit=unit, currency="USD",
                                       quotation_unit=f"USD/{unit}", tick_size=D("0.01")))


CTM = listed(product("BCT", variation="collateralised_to_market"), fu.FuturesMaturity.monthly(2027, 3),
             FTD=date(2026, 1, 5), LTD=date(2027, 1, 29), FSD=date(2027, 1, 29), PAY=date(2027, 2, 1))
POWER = listed(product("PWR", unit="MWh"), fu.FuturesMaturity.monthly(2027, 3), FTD=date(2026, 1, 5),
               LTD=date(2027, 2, 26))


class TestValuation:
    def test_settled_to_market_is_worth_only_the_move_since_settlement(self) -> None:
        holding = holding_at(utc(2027, 1, 28, 22))
        quote = md.last_price(IID, "70.30", traded_at=utc(2027, 1, 28, 21), received_at=utc(2027, 1, 28, 21),
                              source="SYNTHETIC")
        values = md.valuation_inputs(holding, ctx(utc(2027, 1, 28, 22)), inputs(), market_price=quote)
        assert values.variation_exchanged == D(-2000)  # already realised: not part of the value
        assert values.unsettled_move == D(10) * 1000 * (D("70.30") - D("69.80")) == D(5000)
        assert values.amount_at_stake == D(5000) and values.discount_to == date(2027, 1, 30)

    def test_collateralised_holding_keeps_the_gain_since_entry_open(self) -> None:
        ledger = fp.PositionLedger.with_accounts({"A1": "net"}).record_trade(
            trade(CTM, "T1", "A1", "buy", 10, "70.00", utc(2027, 1, 27, 15)))
        prices = fs.SettlementPriceBook.of([
            fs.SettlementPrice(instrument_id=CTM.instrument_id, session=date(2027, 1, d), price=D(v),
                               published_at=utc(2027, 1, d, 19, 45), received_at=utc(2027, 1, d, 20),
                               source="SYNTHETIC") for d, v in ((27, "70.50"), (28, "69.80"))])
        run = FuturesResolutionInputs(holder=HOLDER, clearing_house=CCP, ledger=ledger, prices=prices,
                                      sessions=[session(27), session(28)])
        curve = md.CurveDeclaration(curve_id="FUT", kind="futures_prices", commodity_id="BCT", currency="USD")
        point = md.CurvePoint(curve=curve, instrument_id=str(CTM.instrument_id), value=D("70.30"),
                              as_of=utc(2027, 1, 28, 21), received_at=utc(2027, 1, 28, 21))
        values = md.valuation_inputs(ledger.holding("A1", CTM, utc(2027, 1, 28, 22)), ctx(utc(2027, 1, 28, 22)),
                                     run, market_price=point)
        assert values.amount_at_stake == D(-2000) + D(5000) == D(10) * 1000 * (D("70.30") - D(70))
        assert values.discount_to == date(2027, 2, 1) and values.market_source == "curve:FUT"

    def test_forward_curves_and_wrong_fields_are_refused(self) -> None:
        holding = holding_at(utc(2027, 1, 28, 22))
        forward = md.CurveDeclaration(curve_id="FWD", kind="forward_prices", commodity_id="BRENT", currency="USD")
        point = md.CurvePoint(curve=forward, instrument_id=IID, value=D(70), as_of=utc(2027, 1, 28),
                              received_at=utc(2027, 1, 28))
        with pytest.raises(fu.FuturesValidationError, match="forward prices"):
            md.valuation_inputs(holding, ctx(utc(2027, 1, 28, 22)), inputs(), market_price=point)
        adjusted = md.CurvePoint(curve=md.CurveDeclaration(curve_id="FWD", kind="forward_prices",
                                                           commodity_id="BRENT", currency="USD",
                                                           convexity_adjustment="supplied model M1"),
                                 instrument_id=IID, value=D(70), as_of=utc(2027, 1, 28), received_at=utc(2027, 1, 28))
        assert md.valuation_inputs(holding, ctx(utc(2027, 1, 28, 22)), inputs(), market_price=adjusted).complete
        trade_price = md.from_trade(trade(BRENT, "T1", "A1", "buy", 1, "70", utc(2027, 1, 28, 15)))
        with pytest.raises(fu.FuturesValidationError, match="not a current market price"):
            md.valuation_inputs(holding, ctx(utc(2027, 1, 28, 22)), inputs(), market_price=trade_price)


# ------------------------------------------------------------------------------- recommended changes


@dataclass
class Holidays:
    closed: frozenset

    def resolve(self, calendar_id, *, version=None, effective_date=None, as_of=None):
        return self

    def is_business_day(self, day):
        return day.weekday() < 5 and day not in self.closed


class TestChanges:
    def test_generate_all_uses_one_resolution(self) -> None:
        outputs = holding_at(utc(2027, 1, 28, 22)).generate_all(ctx(utc(2027, 1, 28, 22)), inputs())
        assert [f.signed_amount for f in outputs.cashflows] == [D(5000), D(-7000)]
        assert outputs.settlements is outputs.resolved.settlement and outputs.payoff.contract_count == 10

    def test_related_holdings_count_in_limits(self) -> None:
        mini = listed(product("BZM"), fu.FuturesMaturity.monthly(2027, 3), FTD=date(2026, 1, 5),
                      LTD=date(2027, 1, 29))
        mini_book = fp.PositionLedger.with_accounts({"A1": "net"}).record_trade(
            trade(mini, "M1", "A1", "buy", 6, "70", utc(2027, 1, 27, 15)))
        level = fp.PositionLimitLevel(rule_id="R", rule_version="1", scope="single_month",
                                      members=(fp.AggregationMember(product_id="BZ"),
                                               fp.AggregationMember(product_id="BZM", ratio=D("0.5"))),
                                      limit=D(12))
        result = resolve_future(BRENT, ctx(utc(2027, 1, 28, 22)), inputs(
            account_id="A1", limit_levels=[level],
            related_holdings=[mini_book.holding("A1", mini, utc(2027, 1, 28, 22))]))
        (breach,) = result.limits.breaches
        assert breach.position == D(13)  # 10 standard + 6 minis at 0.5

    def test_fixing_days_follow_the_settlement_calendar(self) -> None:
        avg = fc.average_price_product(
            product_id="BAC", specification=spec("BAC"), market_reference=MARKET,
            commodity=CommodityReference(commodity_id="BRENT"), observable_id="SYNTHETIC.BRENT", precision=2,
            economics=fu.ContractEconomics(contract_size=1000, size_unit="bbl", currency="USD",
                                           quotation_unit="USD/bbl", tick_size=D("0.01")),
            conventions=fu.FuturesConventions(settlement_calendar=CalendarReference(calendar_id="SYNTHETIC.CAL")))
        feb = listed(avg, fu.FuturesMaturity.monthly(2027, 2), FTD=date(2026, 6, 1), FSD=date(2027, 3, 1),
                     LTD=date(2027, 2, 26))
        weekdays = feb.variant("average_price").fixing_days(feb)
        holiday = weekdays[2]
        context = ctx(utc(2027, 3, 2), observation_provider=Fixings({d: D(70) for d in weekdays if d != holiday}),
                      calendar_resolver=Holidays(frozenset({holiday})))
        needs = [n for n in feb.required_observables(context) if n.kind == "fixing"]
        assert len(needs) == len(weekdays) - 1 and holiday not in {n.on for n in needs}
        assert all(n.met for n in needs)  # every business-day fixing observed: the average is complete
        resolved = resolve_future(feb, context)
        assert not any(r.requirement_id.endswith("final_average") for r in resolved.unresolved_requirements)
