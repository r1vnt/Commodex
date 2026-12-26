"""Section 25: end-to-end scenarios on synthetic data, with no network access.

The core paths (trade, settle, correct, expire, resolve) run end to end
here. Scenarios whose principal behaviour is already exercised end to end
by a dedicated test are listed in ``SCENARIOS`` with those tests;
``test_every_scenario_is_demonstrated`` checks that each listed test exists,
so the index cannot silently drift from the suite.
"""

from __future__ import annotations

import importlib
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.instruments import futures as fu
from commodex.instruments.base.references import LocationReference
from commodex.instruments.base.types import InstrumentReference, PartyReference
from commodex.instruments.futures import continuous as fcs
from commodex.instruments.futures import contracts as fc
from commodex.instruments.futures import delivery as fd
from commodex.instruments.futures import expiry as fx
from commodex.instruments.futures import listing as fl
from commodex.instruments.futures import margin as fm
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import rolling as fr
from commodex.instruments.futures import sectors as sx
from commodex.instruments.futures import settlement as fs
from commodex.instruments.futures import structures as fst
from commodex.instruments.futures import trading as ft
from commodex.instruments.futures import validation as fv
from commodex.instruments.futures.continuous.lineage import calendar_identity
from commodex.instruments.futures.resolution import (
    FuturesResolutionInputs,
    resolve_future,
)
from commodex.instruments.observables.entitlements.warehouse_warrant import (
    WarehouseWarrantObservation,
)
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.trading.block_trades import (
    BlockTradeSpecification,
)

from . import test_continuous as tc
from . import test_delivery as td
from . import test_expiry as te
from . import test_listing as tl
from . import test_rolling as tro
from . import test_sectors as ts
from . import test_structures as tst
from .test_expiry import (
    BRENT,
    BRENT_PRODUCT,
    CCP,
    CORN,
    HOLDER,
    final,
    listed,
    trade,
    utc,
)
from .test_resolution import ctx

SESSIONS = [fs.ChainSession(session=date(2027, 1, d), closes_at=utc(2027, 1, d, 19, 30), cutoff=utc(2027, 1, d, 21),
                            payment_date=date(2027, 1, d + 1), final=d == 29) for d in (27, 28, 29)]


def settle(day, value, *, version=1, received=None, reason=""):
    received = received or utc(2027, 1, day, 20)
    return fs.SettlementPrice(instrument_id=BRENT.instrument_id, session=date(2027, 1, day), price=D(value),
                              published_at=min(received, utc(2027, 1, day, 19, 45)), received_at=received,
                              version=version, reason=reason, source="SYNTHETIC",
                              kind="final" if day == 29 else "daily")


def book(*trades, accounts=("A1",)):
    ledger = fp.PositionLedger.with_accounts({a: "net" for a in accounts})
    for t in trades:
        ledger = ledger.record_trade(t)
    return ledger


def inputs(ledger, prices, **kw):
    return FuturesResolutionInputs(account_id=kw.pop("account_id", "A1"), holder=HOLDER, clearing_house=CCP,
                                   ledger=ledger, prices=fs.SettlementPriceBook.of(prices), sessions=SESSIONS, **kw)


def paid(result):
    return sum((cf.signed_amount for cf in result.cashflows), D(0))


class TestCorePaths:
    def test_crude_bought_and_sold_before_expiry(self) -> None:
        ledger = book(trade(BRENT, "B", "A1", "buy", 10, "70.00", utc(2027, 1, 27, 15)),
                      trade(BRENT, "S", "A1", "sell", 10, "70.80", utc(2027, 1, 28, 15)))
        result = resolve_future(BRENT, ctx(utc(2027, 1, 29, 22)),
                                inputs(ledger, [settle(27, "70.50"), settle(28, "69.80"), settle(29, "71.20")]))
        assert result.holding.net_contracts == 0 and result.exposures == ()
        assert paid(result) == 10 * 1000 * (D("70.80") - D("70.00"))  # the offset locked in the gain
        assert [cf.signed_amount for cf in result.cashflows] == [D(5000), D(3000), D(0)]  # nothing after the offset

    def test_cash_settled_crude_held_to_expiry(self) -> None:
        ledger = book(trade(BRENT, "B", "A1", "buy", 10, "70.00", utc(2027, 1, 27, 15)))
        price = final(BRENT, "71.20")
        expired = fx.settle_cash_expiry(ledger, BRENT, price, at=utc(2027, 1, 29, 19, 30),
                                        recorded_at=utc(2027, 1, 29, 20, 30))
        prices = [settle(27, "70.50"), settle(28, "69.80"), settle(29, "71.20")]
        result = resolve_future(BRENT, ctx(utc(2027, 2, 2)), inputs(expired, prices, final_price=price))
        assert result.expiry.principal_outcome is fx.ExpiryOutcome.CASH_SETTLED and result.holding.net_contracts == 0
        assert paid(result) == 10 * 1000 * (D("71.20") - D("70.00"))
        assert fv.validate_ledger(expired, BRENT, as_of=utc(2027, 2, 2)).valid  # nothing remains after expiry

    def test_crude_future_through_a_negative_price(self) -> None:
        ledger = book(trade(BRENT, "B", "A1", "buy", 1, "10.00", utc(2027, 1, 27, 15)),
                      trade(BRENT, "X", "A2", "sell", 1, "10.00", utc(2027, 1, 27, 15)), accounts=("A1", "A2"))
        prices = [settle(27, "-5.00"), settle(28, "-37.63"), settle(29, "2.00")]
        long_ = resolve_future(BRENT, ctx(utc(2027, 1, 29, 22)), inputs(ledger, prices))
        short = resolve_future(BRENT, ctx(utc(2027, 1, 29, 22)), inputs(ledger, prices, account_id="A2"))
        assert [cf.signed_amount for cf in long_.cashflows] == [D(-15000), D(-32630), D(39630)]
        assert [cf.signed_amount for cf in short.cashflows] == [D(15000), D(32630), D(-39630)]  # the short is paid

    def test_short_holding_reverses_to_long_in_one_day(self) -> None:
        ledger = book(trade(BRENT, "S", "A1", "sell", 5, "70.00", utc(2027, 1, 27, 15)),
                      trade(BRENT, "B", "A1", "buy", 8, "69.90", utc(2027, 1, 28, 15)))
        result = resolve_future(BRENT, ctx(utc(2027, 1, 28, 22)),
                                inputs(ledger, [settle(27, "70.50"), settle(28, "69.80")]))
        assert result.holding.net_contracts == 3
        day = result.settlement.chain.periods[1]
        # -5 held from the prior close (+3,500), then 8 bought at 69.90 (-800): VM = Qc[N(Ft-Ft-1) + n(Ft-p)]
        assert day.variation == 1000 * (-5 * (D("69.80") - D("70.50")) + 8 * (D("69.80") - D("69.90"))) == D(2700)

    def test_settlement_price_revised_after_later_settlements(self) -> None:
        ledger = book(trade(BRENT, "B", "A1", "buy", 1, "70.50", utc(2027, 1, 27, 15)))
        original = [settle(27, "70.50"), settle(28, "71.00"), settle(29, "71.50")]
        correction = settle(27, "70.60", version=2, received=utc(2027, 1, 28, 21, 30), reason="SYNTHETIC revision")
        before = resolve_future(BRENT, ctx(utc(2027, 1, 30)), inputs(ledger, original))
        after = resolve_future(BRENT, ctx(utc(2027, 1, 30)), inputs(ledger, [*original, correction]))
        assert after.settlement.chain.corrections  # linked to the 27th's period
        assert paid(after) == paid(before) == 1000 * (D("71.50") - D("70.50"))  # nothing paid twice

    def test_corn_quoted_in_cents(self) -> None:
        ledger = book(trade(CORN, "B", "L1", "buy", 3, "450.25", utc(2027, 2, 22, 15)), accounts=("L1",))
        sessions = [fs.ChainSession(session=date(2027, 2, d), closes_at=utc(2027, 2, d, 19, 30),
                                    cutoff=utc(2027, 2, d, 21), payment_date=date(2027, 2, d + 1)) for d in (22, 23)]
        prices = fs.SettlementPriceBook.of([fs.SettlementPrice(
            instrument_id=CORN.instrument_id, session=date(2027, 2, d), price=D(p), published_at=utc(2027, 2, d, 19),
            received_at=utc(2027, 2, d, 20), source="SYNTHETIC") for d, p in ((22, "450.50"), (23, "460.50"))])
        result = resolve_future(CORN, ctx(utc(2027, 2, 23, 22)), FuturesResolutionInputs(
            account_id="L1", holder=HOLDER, clearing_house=CCP, ledger=ledger, prices=prices, sessions=sessions))
        # 3 x 5,000 bu x 10.25 cents = 1,537.50 dollars, not 153,750
        assert paid(result) == D("1537.50") and CORN.economics.tick_value == D("12.50")


class TestSpecialExecutions:
    def test_tas_trade_is_unknown_until_settlement(self) -> None:
        tas = ft.SettlementRelativeTrade(trade_id="TAS1", instrument=BRENT, account_id="A1", side="buy", contracts=5,
                                         kind="settlement", differential=D("-0.02"), executed_at=utc(2027, 1, 28, 15),
                                         session_date=date(2027, 1, 28), max_ticks=10)
        assert tas.status() is ft.TradeAtStatus.UNPRICED and tas.priced_trade() is None  # never the last price
        published = ft.PublishedReference(instrument_id=BRENT.instrument_id, session_date=date(2027, 1, 28),
                                          kind="settlement", price=D("69.80"), published_at=utc(2027, 1, 28, 19, 45))
        priced = tas.priced_trade(published)
        assert priced.price == D("69.78")
        result = resolve_future(BRENT, ctx(utc(2027, 1, 28, 22)),
                                inputs(book(priced), [settle(27, "70.50"), settle(28, "69.80")]))
        assert [cf.signed_amount for cf in result.cashflows] == [D(0), 5 * 1000 * D("0.02")]  # only the differential

    def test_suspended_contract_blocks_trading_but_settlement_continues(self) -> None:
        suspended = listed(BRENT_PRODUCT, fu.FuturesMaturity.monthly(2027, 3), FTD=date(2026, 1, 5),
                           SUSP=date(2027, 1, 28), LTD=date(2027, 1, 29), FSD=date(2027, 1, 29))
        ledger = book(trade(suspended, "B", "A1", "buy", 2, "70.00", utc(2027, 1, 27, 15)))
        with pytest.raises(fu.FuturesValidationError, match="suspended"):
            trade(suspended, "B2", "A1", "buy", 1, "70.00", utc(2027, 1, 28, 15))
        prices = [fs.SettlementPrice(instrument_id=suspended.instrument_id, session=date(2027, 1, d), price=D(p),
                                     published_at=utc(2027, 1, d, 19, 45), received_at=utc(2027, 1, d, 20),
                                     source="SYNTHETIC") for d, p in ((27, "70.50"), (28, "70.10"))]
        result = resolve_future(suspended, ctx(utc(2027, 1, 28, 22)), inputs(ledger, prices))
        assert result.listing_status is fu.ListingStatus.SUSPENDED
        assert [cf.signed_amount for cf in result.cashflows] == [D(1000), D(-800)]  # supplied prices still settle

    def test_suspension_allows_busts_but_no_correction_into_it(self) -> None:
        suspended = listed(BRENT_PRODUCT, fu.FuturesMaturity.monthly(2027, 3), FTD=date(2026, 1, 5),
                           SUSP=date(2027, 1, 28), LTD=date(2027, 1, 29), FSD=date(2027, 1, 29))
        ledger = book(trade(suspended, "B", "A1", "buy", 2, "70.00", utc(2027, 1, 27, 15)))
        busted = ledger.bust("B", reversal_id="R1", recorded_at=utc(2027, 1, 28, 10), reason="exchange bust")
        assert busted.holding("A1", suspended, utc(2027, 1, 28, 11)).net_contracts == 0  # a bust only removes
        fixed = ledger.correct("B", trade(suspended, "B", "A1", "buy", 2, "70.05", utc(2027, 1, 27, 15)),
                               reversal_id="R2", recorded_at=utc(2027, 1, 28, 10), replacement_id="B.c")
        assert fixed.holding("A1", suspended, utc(2027, 1, 28, 11)).net_contracts == 2  # same day, new price
        moved = replace(fixed.event("B.c"), event_id="B.m", occurred_at=utc(2027, 1, 28, 9))
        with pytest.raises(fu.FuturesValidationError, match="inside the suspension"):
            ledger.correct("B", moved, reversal_id="R3", recorded_at=utc(2027, 1, 28, 10))


def _contract(month, ltd):
    return listed(BRENT_PRODUCT, fu.FuturesMaturity.monthly(2027, month), FTD=date(2026, 1, 5), LTD=ltd)


MAR, APR, MAY, JUN = (BRENT, _contract(4, date(2027, 2, 26)), _contract(5, date(2027, 3, 29)),
                      _contract(6, date(2027, 4, 28)))
DAYS = [date(2027, 1, 26), date(2027, 1, 27), date(2027, 2, 24), date(2027, 2, 25), date(2027, 3, 25),
        date(2027, 3, 26)]
LEVELS = {MAR: "70.00", APR: "70.50", MAY: "71.20", JUN: "71.50"}


def _three_roll_book():
    prices = []
    for contract, level in LEVELS.items():
        for index, day in enumerate(DAYS):
            received = utc(day.year, day.month, day.day, 20)
            prices.append(fs.SettlementPrice(instrument_id=contract.instrument_id, session=day,
                                             price=D(level) + D(index) / 10, published_at=received,
                                             received_at=received, source="SYNTHETIC"))
    return fs.SettlementPriceBook.of(prices)


class TestContinuousSeries:
    def test_series_across_three_rolls_with_every_method_and_full_lineage(self) -> None:
        contracts, prices = (MAR, APR, MAY, JUN), _three_roll_book()

        def build(**kw):
            return fcs.build_series(tc.definition(**kw), contracts, DAYS, prices, known_at=utc(2027, 3, 28),
                                    built_at=utc(2027, 3, 28))

        raw = build()
        # Two business days before each last trade (Fri 29 Jan, Fri 26 Feb, Mon 29 Mar).
        assert [r.roll_date for r in raw.rolls] == [date(2027, 1, 27), date(2027, 2, 24), date(2027, 3, 25)]
        assert raw.lineage.business_calendar == "weekends_only" and raw.lineage.holidays_ignored
        assert raw.lineage.warnings  # the lead time was counted without a holiday calendar
        assert [r.gap for r in raw.rolls] == [D("0.50"), D("0.70"), D("0.30")]  # measured at the same time
        difference, ratio = build(adjustment="difference"), build(adjustment="ratio")
        forward = build(adjustment="difference", direction="forward")
        assert difference.values[-1].value == raw.values[-1].value  # backward: the latest contract is unchanged
        assert forward.values[0].value == raw.values[0].value  # forward: the earliest is unchanged
        assert difference.values[0].value == raw.values[0].value + D("1.50")  # all three later gaps added
        for series in (raw, difference, ratio, forward):
            for value in series.values:
                (component,) = value.components
                assert component.raw_price is not None and value.contracts  # source contract and raw price kept
            assert series.lineage.known_at == utc(2027, 3, 28) and series.lineage.definition_key.endswith("@1")

    def test_series_built_for_a_past_date_uses_only_what_was_known(self) -> None:
        contracts, prices = (MAR, APR, MAY, JUN), _three_roll_book()
        past = fcs.build_series(tc.definition(), contracts, DAYS[:2], prices, known_at=utc(2027, 1, 27, 19),
                                built_at=utc(2027, 1, 27, 19))  # before the 27th's prices arrive at 20:00
        assert past.values[0].value == D("70.00")
        assert past.values[1].status is not fcs.ValueStatus.RESOLVED  # never filled with a later price
        assert past.lineage.known_at == utc(2027, 1, 27, 19)


# Scenario -> tests (module, Class.test) that run it end to end.
SCENARIOS = {
    "Crude future bought and sold before expiry": [("test_scenarios", "TestCorePaths.test_crude_bought_and_sold_before_expiry")],
    "Cash-settled crude future held to expiry": [("test_scenarios", "TestCorePaths.test_cash_settled_crude_held_to_expiry")],
    "Crude future through a negative price": [("test_scenarios", "TestCorePaths.test_crude_future_through_a_negative_price")],
    "Short holding that reverses to long in one day": [("test_scenarios", "TestCorePaths.test_short_holding_reverses_to_long_in_one_day")],
    "Settlement price revised after later settlements": [("test_scenarios", "TestCorePaths.test_settlement_price_revised_after_later_settlements")],
    "Corn future quoted in cents": [("test_scenarios", "TestCorePaths.test_corn_quoted_in_cents")],
    "Grain delivery with a non-par grade": [("test_scenarios", "TestDeliveryScenarios.test_grain_delivery_with_a_non_par_grade")],
    "Assignment before last trade": [("test_scenarios", "TestDeliveryScenarios.test_assignment_before_last_trade")],
    "Copper daily prompt future": [("test_scenarios", "TestDeliveryScenarios.test_copper_daily_prompt_with_warrant_delivery")],
    "Gold future delivery": [("test_scenarios", "TestDeliveryScenarios.test_gold_future_delivery_by_fine_weight")],
    "Gas future with ratable delivery": [("test_scenarios", "TestDeliveryScenarios.test_gas_future_with_ratable_delivery")],
    "Calendar-year power future": [("test_scenarios", "TestPowerScenarios.test_calendar_year_power_cascades_with_hours_preserved")],
    "Peak power across a clock change": [("test_scenarios", "TestPowerScenarios.test_peak_power_across_a_clock_change")],
    "Average-price freight future": [("test_scenarios", "TestCashSettledScenarios.test_average_price_freight_future")],
    "Carbon allowance future": [("test_scenarios", "TestDeliveryScenarios.test_carbon_allowance_future_by_registry_transfer")],
    "Dairy future": [("test_scenarios", "TestCashSettledScenarios.test_dairy_future_settles_to_an_announced_price")],
    "TAS trade": [("test_scenarios", "TestSpecialExecutions.test_tas_trade_is_unknown_until_settlement")],
    "Exchange for physical": [("test_scenarios", "TestExecutionScenarios.test_exchange_for_physical_opens_the_futures_leg")],
    "Block trade and give-up": [("test_scenarios", "TestExecutionScenarios.test_block_trade_and_give_up_to_a_client")],
    "Margin call and return": [("test_scenarios", "TestExecutionScenarios.test_margin_call_and_return_kept_apart_from_profit")],
    "Suspended contract": [("test_scenarios", "TestSpecialExecutions.test_suspended_contract_blocks_trading_but_settlement_continues")],
    "Specification change for later maturities": [("test_scenarios", "TestListingScenarios.test_specification_change_for_later_maturities")],
    "Calendar spread roll over several days": [("test_scenarios", "TestStructureScenarios.test_calendar_spread_roll_over_several_days")],
    "3-2-1 crack spread": [("test_scenarios", "TestStructureScenarios.test_3_2_1_crack_legs_settle_independently")],
    "Mini contracts against a standard contract": [("test_scenarios", "TestListingScenarios.test_mini_contracts_combine_with_standard_by_physical_quantity")],
    "Position limit in the spot month": [("test_scenarios", "TestListingScenarios.test_position_limit_in_the_spot_month")],
    "Continuous series across three rolls": [("test_scenarios", "TestContinuousSeries.test_series_across_three_rolls_with_every_method_and_full_lineage")],
    "Historical chain and series": [("test_scenarios", "TestHistoricalScenario.test_historical_chain_has_no_later_listings")],
}


def test_every_scenario_is_demonstrated() -> None:
    assert len(SCENARIOS) == 28
    assert all(module == "test_scenarios" for tests in SCENARIOS.values() for module, _ in tests)
    missing = []
    for scenario, tests in SCENARIOS.items():
        for module_name, path in tests:
            module = importlib.import_module(f"{__package__}.{module_name}")
            owner = module
            for part in path.split("."):
                owner = getattr(owner, part, None)
                if owner is None:
                    missing.append(f"{scenario}: {module_name}::{path}")
                    break
    assert not missing, missing



# ---------------------------------------------------------------------------------------- domain scenarios


def _sessions(days, final_day=None):
    return [fs.ChainSession(session=d, closes_at=utc(d.year, d.month, d.day, 19, 30),
                            cutoff=utc(d.year, d.month, d.day, 21), payment_date=d + timedelta(days=1),
                            final=d == final_day) for d in days]


def _prices(instrument, day_prices):
    return fs.SettlementPriceBook.of([fs.SettlementPrice(
        instrument_id=instrument.instrument_id, session=d, price=D(p), published_at=utc(d.year, d.month, d.day, 19, 45),
        received_at=utc(d.year, d.month, d.day, 20), source="SYNTHETIC") for d, p in day_prices])


def _resolve(instrument, account, ledger, day_prices, when, **kw):
    days = [d for d, _ in day_prices]
    return resolve_future(instrument, ctx(when), FuturesResolutionInputs(
        account_id=account, holder=HOLDER, clearing_house=CCP, ledger=ledger,
        prices=_prices(instrument, day_prices), sessions=_sessions(days), **kw))


class TestDeliveryScenarios:
    def test_grain_delivery_with_a_non_par_grade(self) -> None:
        ledger = td.standard_ledger()  # L1 and L2 long 2 each, S short 4
        candidate = fd.DeliveryCandidate(quantity=D(10100), unit="bu", grade="No.3", location="SYNTHETIC.ILLINOIS",
                                         delivery_day=date(2027, 3, 3), produced_on=date(2027, 2, 1))
        tender_book = fd.TenderBook(instrument=CORN).submit(td.tender(contracts=2, candidate=candidate), ledger)
        assignment = fd.Assignment(assignment_id="AS1", tender_id="N1", long_account="L1", contracts=2,
                                   assigned_at=utc(2027, 2, 26, 20))
        applied = fd.apply_assignments(ledger, tender_book, [assignment], price="455.25")
        terms = fd.DeliveryAdjustmentTerms(grade_factors={"No.2": 1, "No.3": "0.99"},
                                           location_differentials={"SYNTHETIC.ILLINOIS": "-2"},
                                           quantity_tolerance="0.02")
        invoice = fd.delivery_invoice(CORN, td.delivery_price(), invoice_id="INV-1", obligation_id="DLV:L1",
                                      seller=td.SELLER, buyer=td.BUYER, contracts=2, delivered=D(10100),
                                      candidate=candidate, terms=terms)
        assert invoice.unit_price == D("455.25") * D("0.99") - 2  # grade factor and location discount
        case = fd.DeliveryCase(instrument=CORN, tender=applied.book.tender("N1"), assignment=assignment)
        result = resolve_future(CORN, ctx(utc(2027, 2, 27)), FuturesResolutionInputs(
            account_id="L1", ledger=applied.ledger, delivery_cases=[case]))
        assert result.holding.net_contracts == 0 and len(result.obligations) == 1  # the holding became delivery

    def test_assignment_before_last_trade(self) -> None:
        ledger = td.standard_ledger()
        tender_book = fd.TenderBook(instrument=CORN).submit(td.tender(contracts=3), ledger)
        assignments = [fd.Assignment(assignment_id="AS1", tender_id="N1", long_account="L1", contracts=2,
                                     assigned_at=utc(2027, 2, 26, 20)),
                       fd.Assignment(assignment_id="AS2", tender_id="N1", long_account="L2", contracts=1,
                                     assigned_at=utc(2027, 2, 26, 20))]
        applied = fd.apply_assignments(ledger, tender_book, assignments, price="455.25")
        assert CORN.first_notice_date < CORN.last_trading_date  # notice opens while the contract still trades
        after = applied.ledger.record_trade(trade(CORN, "T9", "L2", "sell", 1, "456", utc(2027, 3, 1, 15)))
        assert after.holding("L2", CORN, utc(2027, 3, 1, 16)).net_contracts == 0  # partly assigned, rest sold
        result = resolve_future(CORN, ctx(utc(2027, 3, 1, 22)), FuturesResolutionInputs(account_id="L2", ledger=after))
        assert result.listing_status is fu.ListingStatus.TRADING and result.holding.net_contracts == 0

    def test_copper_daily_prompt_with_warrant_delivery(self) -> None:
        product = ts.prompt_product("collateralised_to_market")
        near, far = ts.prompt(product, date(2027, 3, 17), date(2027, 3, 15)), ts.prompt(product, date(2027, 6, 16),
                                                                                       date(2027, 6, 14))
        assert near.maturity.maturity_type is fu.MaturityType.DAILY_PROMPT and near.instrument_id != far.instrument_id
        metal = sx.BaseMetalFuture(contract=near, approved_brands={"BRAND.A"}, brand_source="SYN approved list")
        buy_near, sell_far = sx.carry_trades(carry_id="C1", near=near, far=far, direction="borrowing", contracts=4,
                                             near_price=2500, spread="12.5", convention="far_minus_near",
                                             account_id="A1", executed_at=utc(2027, 3, 1))
        assert sell_far.instrument is far and sell_far.side is not buy_near.side  # the carry's far leg
        settled = metal.prompt_settlement([buy_near], prompt_price=2520)  # gains settle at prompt, not daily
        assert settled.amount == 4 * 25 * 20 and settled.settles_on == date(2027, 3, 17)
        warrants = [WarehouseWarrantObservation(
            warrant_id=f"W{i}", warrant_number=f"W{i}", registry_reference="REG", commodity="ALUMINIUM",
            net_weight=D(25), unit="t", warehouse_location="SYN.WAREHOUSE", brand="BRAND.A",
            rent_paid_to_date=date(2027, 3, 31)) for i in range(4)]
        check = fd.check_warrants(near, warrants, contracts=4, delivery_day=date(2027, 3, 17))
        assert check.deliverable and check.weight_difference == 0

    def test_gold_future_delivery_by_fine_weight(self) -> None:
        gold = ts.physical("GC", "GOLD", ts.economics(12, "kg", "USD/kg", "0.1"), style="warrant_transfer",
                           warrant_system="SYN.VAULT.WARRANTS", locations=("SYN.VAULT",))
        metal = sx.PreciousMetalFuture(contract=gold, minimum_fineness="0.995", bar_unit="kg", bar_weight="12.5",
                                       bar_tolerance="0.04", vault_locations={"SYN.VAULT"})
        bar = metal.check_bar(gross_weight="12.4", fineness="0.9999", unit="kg")
        assert bar.acceptable and bar.fine_weight == D("12.4") * D("0.9999")
        ledger = book(trade(gold, "B", "A1", "buy", 1, "75000.0", utc(2027, 2, 1, 15)))
        result = _resolve(gold, "A1", ledger, [(date(2027, 2, 1), "75100.0"), (date(2027, 2, 2), "74950.0")],
                          utc(2027, 2, 2, 22))
        assert [cf.signed_amount for cf in result.cashflows] == [D(1200), D(-1800)]  # 12 kg per contract

    def test_gas_future_with_ratable_delivery(self) -> None:
        rules = fc.DeliveryPeriodRules(rate=1000, rate_unit="MWh/d", interval="day", quantity_unit="MWh",
                                       timezone="Europe/London", day_start_hour=5)
        product = fc.delivery_period_product(
            product_id="NBP", specification=te.spec("NBP"), commodity=CommodityReference(commodity_id="GAS"),
            market_reference=te.MARKET, economics=fu.ContractEconomics(contract_size=1000, size_unit="MWh",
                                                                       currency="GBP", quotation_unit="GBP/MWh",
                                                                       tick_size=D("0.01")),
            settlement_terms=fu.FuturesSettlementTerms(final_settlement="physical",
                                                       final_price=fu.FinalPriceTerms(source="exchange_settlement")),
            delivery_terms=fu.FuturesDeliveryTerms(delivery_style="full_period",
                                                   locations=(LocationReference(location_id="SYN.NBP"),)),
            rules=rules)
        march = listed(product, fu.FuturesMaturity.monthly(2027, 3), LTD=date(2027, 2, 26))
        gas = sx.GasFuture(contract=march, hub="SYN.NBP", gas_day_start_hour=5, timezone="Europe/London")
        assert march.economics.contract_size == 31000  # 31 gas days x 1,000 MWh
        schedule = fd.ratable_schedule(march, 2)
        assert schedule.total == 2 * 31000 and len(schedule.days) == len(gas.ratable_schedule()) == 31
        progress = fd.ratable_progress(schedule, {date(2027, 3, 1): D(2000)}, as_of=date(2027, 3, 2))
        assert progress.shortfall == 2000  # one gas day behind, measured against the schedule

    def test_carbon_allowance_future_by_registry_transfer(self) -> None:
        eua = ts.physical("EUA", "CARBON", ts.economics(1000, "t", "USD/t"), style="registry_transfer",
                          registry_id="SYN.REGISTRY")
        carbon = sx.CarbonAllowanceFuture(contract=eua,
                                          eligibility=sx.UnitEligibility(first_vintage=2021, last_vintage=2030))
        ledger = book(trade(eua, "B", "A1", "buy", 2, "80.00", utc(2027, 2, 1, 15)))
        result = _resolve(eua, "A1", ledger, [(date(2027, 2, 1), "80.50")], utc(2027, 2, 1, 22))
        assert [cf.signed_amount for cf in result.cashflows] == [D(1000)]
        lots = [sx.UnitLot(quantity=1500, vintage=2025, registry_id="SYN.REGISTRY"),
                sx.UnitLot(quantity=500, vintage=2020, registry_id="SYN.REGISTRY")]
        check = carbon.check_lots(lots, contracts=2)
        assert check.eligible_quantity == 1500 and check.shortfall == 500 and not check.satisfied


class TestPowerScenarios:
    def test_calendar_year_power_cascades_with_hours_preserved(self) -> None:
        year = sx.PowerFuture(contract=te.CAL27, load="base", cascade=te.CASCADE)
        planned = year.plan_cascade(lifecycle_for=te.child_lifecycle)
        plan = fx.plan_cascade(te.CAL27, te.CASCADE, listed=planned.child_instruments)
        ledger = book(trade(te.CAL27, "B", "A1", "buy", 2, "80.00", utc(2026, 11, 2, 15)))
        price = final(te.CAL27, "84.37", received=utc(2026, 12, 28, 18))
        done = fx.apply_cascade(ledger, plan, price, at=utc(2026, 12, 28, 18))
        assert plan.parent_quantity == plan.children_quantity == 8760
        assert all(t.profit_or_loss == 0 for t in done.transfers)
        result = resolve_future(te.CAL27, ctx(utc(2026, 12, 29)),
                                FuturesResolutionInputs(account_id="A1", ledger=done.ledger, final_price=price))
        assert result.expiry.principal_outcome is fx.ExpiryOutcome.CASCADED and result.holding.net_contracts == 0
        assert all(done.ledger.holding("A1", c, utc(2026, 12, 29)).net_contracts == 2 for c in plan.child_instruments)

    def test_peak_power_across_a_clock_change(self) -> None:
        march = listed(te.power("DEPM", "monthly", rules=ts.PEAK), fu.FuturesMaturity.monthly(2027, 3),
                       LTD=date(2027, 2, 26))
        peak = sx.PowerFuture(contract=march, load="peak", load_source="SYN exchange peak definition")
        base = sx.PowerFuture(contract=listed(te.MONTH, fu.FuturesMaturity.monthly(2027, 3), LTD=date(2027, 2, 26)),
                              load="base")
        assert base.hours() == 743 and peak.hours() == 276  # base loses the clock-change hour; peak does not
        assert march.economics.contract_size == 276  # the contract is sized in hours of its own maturity
        ledger = book(trade(march, "B", "A1", "buy", 1, "50.00", utc(2027, 2, 1, 15)))
        result = _resolve(march, "A1", ledger, [(date(2027, 2, 1), "52.00")], utc(2027, 2, 1, 22))
        assert [cf.signed_amount for cf in result.cashflows] == [D(552)]


class TestCashSettledScenarios:
    def test_average_price_freight_future(self) -> None:
        econ = fu.ContractEconomics(contract_size=1, size_unit="day", currency="USD", quotation_unit="USD/day",
                                    tick_size=D(1))
        ffa = ts.averaged("TC5", "FREIGHT", econ, observable="SYN.TC")
        freight = sx.FreightFuture(contract=ffa, routes=(sx.RouteWeight(route_id="R1", weight="0.5"),
                                                         sx.RouteWeight(route_id="R2", weight="0.5")),
                                   route_source="SYN basket")
        partial = freight.final_price({date(2027, 3, 1): {"R1": 20000, "R2": 22000}},
                                      published_at=utc(2027, 3, 31, 18), received_at=utc(2027, 3, 31, 18))
        assert partial.status.value == "estimate"
        ledger = book(trade(ffa, "B", "A1", "buy", 10, "20000", utc(2027, 2, 1, 15)))
        with pytest.raises(fu.FuturesError):  # a partial average can never trigger final settlement
            fx.settle_cash_expiry(ledger, ffa, partial, at=utc(2027, 3, 31, 19), recorded_at=utc(2027, 3, 31, 19))

    def test_dairy_future_settles_to_an_announced_price(self) -> None:
        milk = ts.cash("DC", "MILK", ts.economics(200000, "lb", "USD/cwt", price_scale=D("0.01")),
                       observable="SYN.CLASS3")
        assert sx.DairyFuture(contract=milk, announced_price=ts.bench("SYN.CLASS3")).announced_price
        ledger = book(trade(milk, "B", "A1", "buy", 1, "18.00", utc(2027, 2, 1, 15)))
        announced = final(milk, "18.40", kind="index_fixing", received=utc(2027, 2, 27, 18))
        expired = fx.settle_cash_expiry(ledger, milk, announced, at=utc(2027, 2, 27, 19),
                                        recorded_at=utc(2027, 2, 27, 19))
        assert expired.holding("A1", milk, utc(2027, 2, 28)).net_contracts == 0
        assert milk.economics.value_of_move(D("0.40"), 1) == D(800)  # 2,000 cwt x 0.40


class TestExecutionScenarios:
    def test_exchange_for_physical_opens_the_futures_leg(self) -> None:
        futures_leg = trade(BRENT, "E1", "A1", "buy", 10, "70.00", utc(2027, 1, 27, 15))
        physical = ft.RelatedLeg(leg_type="physical", reference=InstrumentReference(instrument_id="PHYS-778"),
                                 commodity=CommodityReference(commodity_id="BRENT"), side="sell",
                                 quantity=D(10000), unit="bbl")
        efp = ft.ExchangeForRelated(efr_id="EFP1", mechanism="exchange_for_physical", futures_trade=futures_leg,
                                    related=physical, agreed_at=utc(2027, 1, 27, 15))
        assert efp.check_equivalence()
        ledger = fp.PositionLedger.with_accounts({"A1": "net"}).record_efr(efp)
        result = resolve_future(BRENT, ctx(utc(2027, 1, 27, 22)),
                                inputs(ledger, [settle(27, "70.50")]))
        assert result.holding.net_contracts == 10 and paid(result) == D(5000)
        assert ledger.event("EFP1").related.instrument_id == "PHYS-778"  # the physical leg stays linked

    def test_block_trade_and_give_up_to_a_client(self) -> None:
        block = trade(BRENT, "BLK1", "EXEC", "buy", 30, "70.00", utc(2027, 1, 27, 15))
        threshold = ft.BlockThreshold.from_specification(BlockTradeSpecification(eligible=True, minimum=D(25)),
                                                         product_id=str(BRENT.product_id),
                                                         reporting_deadline=timedelta(minutes=15))
        assert ft.check_block(ft.BlockTrade(trade=block, agreed_at=block.executed_at,
                                            reported_at=block.executed_at + timedelta(minutes=5)), [threshold])
        ledger = fp.PositionLedger.with_accounts({"EXEC": "net", "CLIENT": "net"}).record_trade(block)
        give_up = ft.GiveUp(give_up_id="G1", trade=block, executing_broker=PartyReference(party_id="EXEC.BROKER"),
                            clearing_broker=PartyReference(party_id="CLEAR.BROKER"), target_account="CLIENT",
                            requested_at=utc(2027, 1, 27, 15, 5)).accept(utc(2027, 1, 27, 16))
        ledger = fp.record_transfer(ledger, fp.transfer_from_give_up(give_up, as_of=utc(2027, 1, 27, 16)))
        client = resolve_future(BRENT, ctx(utc(2027, 1, 27, 22)),
                                inputs(ledger, [settle(27, "70.50")], account_id="CLIENT"))
        assert client.holding.net_contracts == 30 and paid(client) == 30 * 1000 * D("0.50")

    def test_margin_call_and_return_kept_apart_from_profit(self) -> None:
        t0 = utc(2027, 1, 28, 9)
        requirement = fm.MarginRequirementBook.of([fm.MarginRequirement(
            requirement_id="R1", account_id="A1", currency="USD", initial=D(6000), maintenance=D(5500),
            effective_at=t0, received_at=t0, source="SYNTHETIC.CCP", version=1, model_reference="supplied")])
        account = fm.MarginAccount(account_id="A1", currency="USD", entries=(fm.MarginEntry(
            entry_id="D1", kind="deposit", amount=D(5100), effective_at=t0, recorded_at=t0),))
        ledger = book(trade(BRENT, "B", "A1", "buy", 1, "70.00", utc(2027, 1, 27, 15)))
        prices = [settle(27, "70.50")]
        called = resolve_future(BRENT, ctx(t0 + timedelta(hours=1)),
                                inputs(ledger, prices, margin_account=account, margin_requirements=requirement))
        assert called.margin.call_amount == D(900)  # back to initial, not to maintenance
        topped = account.record(fm.MarginEntry(entry_id="D2", kind="deposit", amount=D(900),
                                               effective_at=t0 + timedelta(hours=2), recorded_at=t0 + timedelta(hours=2)))
        returned = topped.record(fm.MarginEntry(entry_id="W1", kind="withdrawal", amount=D(-500),
                                                effective_at=t0 + timedelta(hours=3),
                                                recorded_at=t0 + timedelta(hours=3)))
        balance = returned.balance(t0 + timedelta(hours=4))
        assert balance.deposits == D(5500) and balance.realised_settlement == 0  # collateral is not profit
        after = resolve_future(BRENT, ctx(t0 + timedelta(hours=2, minutes=30)),
                               inputs(ledger, prices, margin_account=topped, margin_requirements=requirement))
        assert not after.margin.call_amount


class TestListingScenarios:
    def test_specification_change_for_later_maturities(self) -> None:
        schedule = fl.SpecificationSchedule(base=tl.SPEC_V1, changes=(fl.SpecificationChange(
            specification=tl.SPEC_V2, from_maturity=fu.FuturesMaturity.monthly(2028, 3),
            announced_at=utc(2027, 4, 1)),))
        series = fl.ProductSeries(product=tl.corn(), specifications=schedule)
        dec27 = series.instrument(fu.FuturesMaturity.monthly(2027, 12), tl.corn_lifecycle)
        mar28 = series.instrument(fu.FuturesMaturity.monthly(2028, 3), tl.corn_lifecycle)
        assert (dec27.specification, mar28.specification) == (tl.SPEC_V1, tl.SPEC_V2)
        assert fv.validate_contract(dec27).valid and fv.validate_contract(mar28).valid
        assert not fl.can_offset(tl._trade(dec27), tl._trade(mar28, tid="T2"))  # different contracts never offset

    def test_mini_contracts_combine_with_standard_by_physical_quantity(self) -> None:
        march = fu.FuturesMaturity.monthly(2027, 3)
        parent = tl.corn()
        mini = fc.size_variant_of(parent, product_id="CBOT.XC", ratio=D("0.2"), size_class="mini",
                                  specification=tl.SPEC_V1, settle_against_parent=False)
        mini = replace(mini, variants=tuple(replace(v, fungible=True) if v.variant is fu.ContractVariant.SIZE_VARIANT
                                            else v for v in mini.variants))
        rules = fl.rules_from_size_variants([parent, mini])
        standard = parent.create_instrument(maturity=march, lifecycle=tl.corn_lifecycle(march))
        small = mini.create_instrument(maturity=march, lifecycle=tl.lifecycle("CBOT.XC", march))
        assert fl.convert_contracts(small, 10, standard, rules, clearing_house_id="SYNTHETIC.CCP") == 2
        assert small.economics.contract_size * 10 == standard.economics.contract_size * 2  # same bushels

    def test_position_limit_in_the_spot_month(self) -> None:
        level = fp.PositionLimitLevel(rule_id="SPOT", rule_version="2027.1", scope="spot_month",
                                      members=(str(BRENT.product_id),), limit=D(15),
                                      spot_period=fp.SpotPeriod(starts="days_before_last_trade", days=5),
                                      step_downs=(fp.StepDown(days_before_last_trade=2, limit=D(8)),))
        ledger = book(trade(BRENT, "B", "A1", "buy", 10, "70.00", utc(2027, 1, 20, 15)))
        early = _resolve(BRENT, "A1", ledger, [(date(2027, 1, 20), "70.10")], utc(2027, 1, 20, 22),
                         limit_levels=[level])
        assert not early.limits.breaches  # before the spot period
        late = _resolve(BRENT, "A1", ledger, [(date(2027, 1, 20), "70.10"), (date(2027, 1, 27), "70.20")],
                        utc(2027, 1, 27, 22), limit_levels=[level])
        (breach,) = late.limits.breaches
        assert breach.limit == D(8) and breach.headroom == D(-2)  # stepped down two days before the last trade


class TestStructureScenarios:
    def test_calendar_spread_roll_over_several_days(self) -> None:
        sched = tro.schedule()
        ledger = tro.TestExecution().ledger()
        executions = []
        for step_id, day in (("S1", 20), ("S2", 21)):
            (ins,) = tro.plan(step_id, sched=sched).instructions
            executions.append(fr.RollExecution(
                instruction=ins, closing=(trade(BRENT, f"C{day}", "A1", "sell", 5, "70.20", utc(2027, 1, day, 10)),),
                opening=(trade(tro.APRIL, f"O{day}", "A1", "buy", 5, "70.65", utc(2027, 1, day, 10)),)))
        for execution in executions:
            ledger = fr.book_roll(ledger, execution)
        at = utc(2027, 1, 22)
        assert ledger.holding("A1", BRENT, at).net_contracts == 0
        assert ledger.holding("A1", tro.APRIL, at).net_contracts == 10
        costs = [fr.roll_costs(e, reference_prices={tro.M: "70.25", tro.N: "70.60"}) for e in executions]
        assert sum(c.spread_paid for c in costs) == 2 * D(2250) and sum(c.slippage for c in costs) == 2 * D(500)
        result = _resolve(tro.APRIL, "A1", ledger, [(date(2027, 1, 21), "70.70")], utc(2027, 1, 21, 22))
        assert result.holding.net_contracts == 10  # each leg settles in its own contract

    def test_3_2_1_crack_legs_settle_independently(self) -> None:
        crack = fst.crack_spread("321", crude=(BRENT, 3), products=[(tst.RBOB, 2), (tst.HEAT, 1)],
                                 buyer_buys="inputs", source="illustrative: buy 3 crude, sell 2 gasoline, 1 distillate")
        legs = crack.definition.legs
        assert [(leg.contracts, leg.price_factor) for leg in legs] == [(3, D(1)), (-2, D(42)), (-1, D(42))]
        accounts = ("A1",)
        ledger = book(trade(BRENT, "L1", "A1", "buy", 3, "80.00", utc(2027, 1, 27, 15)),
                      trade(tst.RBOB, "L2", "A1", "sell", 2, "2.5000", utc(2027, 1, 27, 15)),
                      trade(tst.HEAT, "L3", "A1", "sell", 1, "2.7000", utc(2027, 1, 27, 15)), accounts=accounts)
        day = date(2027, 1, 27)
        crude = _resolve(BRENT, "A1", ledger, [(day, "80.50")], utc(2027, 1, 27, 22))
        gasoline = _resolve(tst.RBOB, "A1", ledger, [(day, "2.5100")], utc(2027, 1, 27, 22))
        distillate = _resolve(tst.HEAT, "A1", ledger, [(day, "2.6900")], utc(2027, 1, 27, 22))
        assert (paid(crude), paid(gasoline), paid(distillate)) == (D(1500), D(-840), D(420))  # gallons x 42


class TestRollCalendarLineage:
    def test_a_supplied_holiday_calendar_moves_the_roll_and_is_recorded(self) -> None:
        contracts, prices = (MAR, APR, MAY, JUN), _three_roll_book()
        holidays = BusinessDayCalendar(holidays=frozenset({date(2027, 3, 26)}))  # Fri 26 Mar closed
        series = fcs.build_series(tc.definition(), contracts, DAYS[:4], prices, known_at=utc(2027, 3, 28),
                                  built_at=utc(2027, 3, 28), calendar=holidays)
        assert fcs.roll_date_of(tc.definition(), MAY, calendar=holidays) == date(2027, 3, 24)
        assert series.lineage.business_calendar.startswith("BusinessDayCalendar:")
        assert not series.lineage.holidays_ignored and not series.lineage.warnings
        other = BusinessDayCalendar(holidays=frozenset({date(2027, 4, 2)}))
        assert calendar_identity(other) != series.lineage.business_calendar  # different holidays, different name


class TestHistoricalScenario:
    def test_historical_chain_has_no_later_listings(self) -> None:
        tl.TestChains().test_chain_as_of_a_past_date_has_no_later_listings()  # the chain as known on 5 Dec 2026
        contracts, prices = (MAR, APR, MAY, JUN), _three_roll_book()
        past = fcs.build_series(tc.definition(), contracts, DAYS[:2], prices, known_at=utc(2027, 1, 27, 19),
                                built_at=utc(2027, 1, 27, 19))
        later_prices = fs.SettlementPriceBook.of([*prices.prices, fs.SettlementPrice(
            instrument_id=MAR.instrument_id, session=DAYS[0], price=D(99), version=2, reason="late revision",
            published_at=utc(2027, 2, 1), received_at=utc(2027, 2, 1), source="SYNTHETIC")])
        again = fcs.build_series(tc.definition(), contracts, DAYS[:2], later_prices, known_at=utc(2027, 1, 27, 19),
                                 built_at=utc(2027, 1, 27, 19))
        assert [v.value for v in again.values] == [v.value for v in past.values]  # the later revision is unseen
