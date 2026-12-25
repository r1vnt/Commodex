"""Section 25: end-to-end scenarios on synthetic data, with no network access.

The core paths (trade, settle, correct, expire, resolve) run end to end
here. Scenarios whose principal behaviour is already exercised end to end
by a dedicated test are listed in ``SCENARIOS`` with those tests;
``test_every_scenario_is_demonstrated`` checks that each listed test exists,
so the index cannot silently drift from the suite.
"""

from __future__ import annotations

import importlib
from datetime import date
from decimal import Decimal as D

import pytest

from commodex.instruments import futures as fu
from commodex.instruments.futures import continuous as fcs
from commodex.instruments.futures import expiry as fx
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import settlement as fs
from commodex.instruments.futures import trading as ft
from commodex.instruments.futures import validation as fv
from commodex.instruments.futures.resolution import (
    FuturesResolutionInputs,
    resolve_future,
)

from . import test_continuous as tc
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
    "Grain delivery with a non-par grade": [("test_delivery", "TestInvoice.test_grade_location_age_and_charges")],
    "Assignment before last trade": [("test_positions", "TestExpiry.test_deliverable_contracts_leave_by_assignment_before_expiry_completes"),
                                     ("test_delivery", "TestAssignment.test_supplied_partial_assignment")],
    "Copper daily prompt future": [("test_sectors", "TestMetals.test_daily_prompt_variation_follows_the_terms"),
                                   ("test_delivery", "TestWarrantsAndRatable.test_warrant_checks")],
    "Gold future delivery": [("test_sectors", "TestMetals.test_precious_bars_and_fine_weight")],
    "Gas future with ratable delivery": [("test_sectors", "TestPowerAndGas.test_gas_days_and_ratable_delivery"),
                                         ("test_delivery", "TestWarrantsAndRatable.test_ratable_schedule_preserves_the_total")],
    "Calendar-year power future": [("test_expiry", "TestCascading.test_year_becomes_three_months_and_three_quarters_preserving_hours"),
                                   ("test_expiry", "TestCascading.test_holdings_move_at_the_final_price_with_no_profit_or_loss")],
    "Peak power across a clock change": [("test_sectors", "TestPowerAndGas.test_peak_hours_come_from_a_named_market_rule"),
                                         ("test_sectors", "TestPowerAndGas.test_base_hours_daylight_saving_and_negative_prices")],
    "Average-price freight future": [("test_sectors", "TestEnvironmentalFreightIndustrial.test_freight_route_average"),
                                     ("test_generation", "TestObservationsAndGroups.test_average_final_price_comes_from_observed_fixings_and_stays_an_estimate")],
    "Carbon allowance future": [("test_sectors", "TestEnvironmentalFreightIndustrial.test_carbon_vintages_registry_and_deadlines")],
    "Dairy future": [("test_sectors", "TestLivestockAndDairy.test_index_livestock_and_dairy_announced_price")],
    "TAS trade": [("test_scenarios", "TestSpecialExecutions.test_tas_trade_is_unknown_until_settlement")],
    "Exchange for physical": [("test_trading", "TestExchangeForRelated.test_futures_leg_linked_to_a_physical_leg"),
                              ("test_positions", "TestLedger.test_transfers_give_ups_efr_and_option_exercise")],
    "Block trade and give-up": [("test_trading", "TestBlocks.test_checked_against_supplied_thresholds"),
                                ("test_trading", "TestGiveUps.test_allocation_status_and_clearing"),
                                ("test_positions", "TestLedger.test_transfers_give_ups_efr_and_option_exercise")],
    "Margin call and return": [("test_resolution", "TestHolding.test_margin_call_is_evaluated_from_supplied_records"),
                               ("test_margin", "TestAccount.test_balance_by_meaning_with_haircut_collateral")],
    "Suspended contract": [("test_scenarios", "TestSpecialExecutions.test_suspended_contract_blocks_trading_but_settlement_continues")],
    "Specification change for later maturities": [("test_listing", "TestSpecificationVersions.test_changes_apply_only_to_named_maturities")],
    "Calendar spread roll over several days": [("test_rolling", "TestPlanning.test_each_step_closes_and_opens_contracts"),
                                               ("test_rolling", "TestCosts.test_spread_slippage_and_fees_are_separate")],
    "3-2-1 crack spread": [("test_structures", "TestProcessingAndIntercommodity.test_3_2_1_crack_converts_products_per_gallon_to_per_barrel")],
    "Mini contracts against a standard contract": [("test_listing", "TestFungibility.test_declared_exceptions"),
                                                   ("test_contracts", "TestSizeVariants.test_micro_contract_settles_against_its_parent")],
    "Position limit in the spot month": [("test_positions", "TestLimits.test_scopes_aggregation_step_downs_exemptions_and_versions")],
    "Continuous series across three rolls": [("test_scenarios", "TestContinuousSeries.test_series_across_three_rolls_with_every_method_and_full_lineage")],
    "Historical chain and series": [("test_listing", "TestChains.test_chain_as_of_a_past_date_has_no_later_listings"),
                                    ("test_scenarios", "TestContinuousSeries.test_series_built_for_a_past_date_uses_only_what_was_known")],
}


def test_every_scenario_is_demonstrated() -> None:
    assert len(SCENARIOS) == 28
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

