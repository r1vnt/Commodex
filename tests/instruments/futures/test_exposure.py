"""Section 18: contractual exposure."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

from commodex.instruments import futures as fu
from commodex.instruments.futures import contracts as fc
from commodex.instruments.futures import exposure as fe
from commodex.instruments.futures import positions as fp
from commodex.instruments.observables.types import CommodityReference

from .test_delivery import TestProcessAndHandoff, standard_ledger
from .test_expiry import (
    BRENT,
    BRENT_PRODUCT,
    CORN,
    MARKET,
    final,
    listed,
    spec,
    trade,
    utc,
)

APRIL = listed(BRENT_PRODUCT, fu.FuturesMaturity.monthly(2027, 4), FTD=date(2026, 1, 5), LTD=date(2027, 2, 26))
MINI = listed(fc.cash_settled_product(
    product_id="BM", specification=spec("BRENT.MINI"), commodity=CommodityReference(commodity_id="BRENT"),
    market_reference=MARKET, economics=fu.ContractEconomics(contract_size=100, size_unit="bbl", currency="USD",
                                                            quotation_unit="USD/bbl", tick_size=D("0.01"),
                                                            size_class="mini")),
    fu.FuturesMaturity.monthly(2027, 3), FTD=date(2026, 1, 5), LTD=date(2027, 1, 29))
AS_OF = utc(2027, 1, 10)


def ledger(*trades, accounts=None):
    book = fp.PositionLedger.with_accounts(accounts or {"A": "net", "B": "net"})
    for t in trades:
        book = book.record_trade(t)
    return book


class TestPositionsAndMaturities:
    def test_long_and_short_maturities_do_not_net_unless_asked(self) -> None:
        book = ledger(trade(BRENT, "T1", "A", "buy", 10, "70", utc(2027, 1, 4)),
                      trade(APRIL, "T2", "A", "sell", 4, "69", utc(2027, 1, 4)))
        exposures = fe.ledger_exposures(book, [BRENT, APRIL], as_of=AS_OF)
        assert [(e.instrument_id, e.side.value, e.quantity) for e in exposures] == [
            ("BZ-2027-03", "long", D(10000)), ("BZ-2027-04", "short", D(-4000))]
        buckets = fe.by_maturity(exposures)
        assert len(buckets) == 2 and all(b.net_quantity is None for b in buckets)
        gross = fe.commodity_totals(exposures)[0]
        assert (gross.long_quantity, gross.short_quantity, gross.net_quantity) == (D(10000), D(-4000), None)
        assert fe.commodity_totals(exposures, net=True)[0].net_quantity == D(6000)

    def test_gross_account_keeps_both_sides(self) -> None:
        book = ledger(trade(BRENT, "T1", "G", "buy", 3, "70", utc(2027, 1, 4)),
                      trade(BRENT, "T2", "G", "sell", 1, "71", utc(2027, 1, 5)), accounts={"G": "gross"})
        sides = [(e.side.value, e.contracts) for e in fe.ledger_exposures(book, [BRENT], as_of=AS_OF)]
        assert sides == [("long", 3), ("short", -1)]
        bucket = fe.by_maturity(fe.ledger_exposures(book, [BRENT], as_of=AS_OF))[0]
        assert (bucket.long_quantity, bucket.short_quantity, bucket.net_quantity) == (D(3000), D(-1000), None)
        assert fe.by_maturity(fe.ledger_exposures(book, [BRENT], as_of=AS_OF), net=True)[0].net_quantity == 2000

    def test_mini_and_standard_combine_by_physical_quantity(self) -> None:
        book = ledger(trade(BRENT, "T1", "A", "buy", 10, "70", utc(2027, 1, 4)),
                      trade(MINI, "T2", "B", "buy", 5, "70", utc(2027, 1, 4)))
        bucket, = fe.by_maturity(fe.ledger_exposures(book, [BRENT, MINI], as_of=AS_OF))
        assert bucket.long_quantity == D(10500)  # 10 x 1,000 + 5 x 100, not 15 contracts
        assert dict(bucket.contracts_by_instrument) == {"BM-2027-03": 5, "BZ-2027-03": 10}
        in_gallons, = fe.by_maturity(fe.ledger_exposures(book, [BRENT, MINI], as_of=AS_OF), unit="gal")
        assert in_gallons.long_quantity == D(441000) and in_gallons.exact


class TestDeliveryAfterExpiry:
    def test_obligation_remains_when_the_holding_is_zero(self) -> None:
        case = TestProcessAndHandoff().assigned()
        positions = standard_ledger().record_assignment(
            event_id="ASG-L1", account_id="L1", instrument=CORN, contracts=2, obligation_ids=(case.obligation_id,),
            price=D("455.25"), occurred_at=utc(2027, 2, 26, 20))
        after = utc(2027, 3, 2)
        holding = positions.holding("L1", CORN, after)
        assert holding.net_contracts == 0 and fe.position_exposures(holding) == ()
        owed = fe.delivery_exposures([case], as_of=after)
        assert [(e.account_id, e.side.value, e.quantity) for e in owed] == [
            ("S", "short", D(-10000)), ("L1", "long", D(10000))]
        assert all(e.kind is fe.ExposureKind.DELIVERY_OBLIGATION and e.status == "assigned" for e in owed)
        assert fe.delivery_exposures([case], as_of=utc(2027, 2, 26, 19)) == ()  # not yet assigned
        assert fe.delivery_exposures([replace(case, closed_at=utc(2027, 3, 1))], as_of=after) == ()
        assert "tendered quantity" in owed[0].note

    def test_stage_and_alternative_are_read_at_the_cutoff(self) -> None:
        case = replace(TestProcessAndHandoff().assigned(), instructions_at=utc(2027, 2, 27),
                       transferred_at=utc(2027, 3, 3), closed_at=utc(2027, 3, 10))
        stages = [fe.delivery_exposures([case], as_of=utc(2027, 3, day))[0].status for day in (1, 5)]
        assert stages == ["tendered", "delivered"]  # not the closed state it reached later
        assert case.stage_at(utc(2027, 2, 26, 21)).value == "assigned"
        replaced = replace(case, closed_at=None, alternative=SimpleNamespace(agreed_at=utc(2027, 3, 4)))
        assert len(fe.delivery_exposures([replaced], as_of=utc(2027, 3, 3))) == 2  # still owed before agreement
        assert fe.delivery_exposures([replaced], as_of=utc(2027, 3, 5)) == ()


class TestFixingAndCurrency:
    def test_average_contract_fixes_gradually(self) -> None:
        product = fc.average_price_product(product_id="BAV", specification=spec("BAV"),
                                           commodity=CommodityReference(commodity_id="BRENT"),
                                           market_reference=MARKET, observable_id="SYN.BRENT",
                                           economics=fu.ContractEconomics(contract_size=1000, size_unit="bbl",
                                                                          currency="USD", quotation_unit="USD/bbl",
                                                                          tick_size=D("0.01")))
        march = listed(product, fu.FuturesMaturity.monthly(2027, 3), FTD=date(2026, 1, 5), LTD=date(2027, 3, 31))
        exposure, = fe.ledger_exposures(ledger(trade(march, "T1", "A", "buy", 3, "70", utc(2027, 2, 1))), [march],
                                        as_of=utc(2027, 3, 5, 20))
        days = march.variant("average_price").fixing_days(march)
        fixings = {d: D(70) for d in days}  # includes days after the cutoff, which must not count
        before = fe.fixing_split(exposure, march, as_of=utc(2027, 2, 27), fixings=fixings)
        assert before.stage is fe.FixingStage.BEFORE_AVERAGING and before.unfixed_quantity == D(3000)
        during = fe.fixing_split(exposure, march, as_of=utc(2027, 3, 5, 20), fixings=fixings)
        observed = sum(1 for d in days if d <= date(2027, 3, 5))
        assert during.stage is fe.FixingStage.AVERAGING and during.observed == observed
        assert during.fixed_quantity + during.unfixed_quantity == D(3000)
        later = fe.fixing_split(exposure, march, as_of=utc(2027, 3, 19, 20), fixings=fixings)
        assert later.unfixed_quantity < during.unfixed_quantity  # falls through the averaging period
        estimate = final(march, "70", kind="period_average", status="estimate", received=utc(2027, 3, 31, 20))
        assert fe.fixing_split(exposure, march, as_of=utc(2027, 4, 1), fixings=fixings,
                               final=estimate).stage is fe.FixingStage.AWAITING_FINAL
        done = final(march, "70", kind="period_average", received=utc(2027, 3, 31, 20))
        settled = fe.fixing_split(exposure, march, as_of=utc(2027, 4, 1), final=done)
        assert settled.stage is fe.FixingStage.FINAL and settled.unfixed_quantity == 0

    def test_outright_is_unfixed_until_final_and_currency_exposure(self) -> None:
        book = ledger(trade(BRENT, "T1", "A", "buy", 2, "70", utc(2027, 1, 4)),
                      trade(MINI, "T2", "B", "sell", 3, "70", utc(2027, 1, 4)))
        exposures = fe.ledger_exposures(book, [BRENT, MINI], as_of=AS_OF)
        long = next(e for e in exposures if e.instrument_id == "BZ-2027-03")
        assert fe.fixing_split(long, BRENT, as_of=AS_OF).unfixed_quantity == D(2000)
        usd, = fe.currency_exposure(exposures, prices={"BZ-2027-03": "71"})
        assert usd.missing_prices == ("BM-2027-03",) and usd.long_notional is None
        usd, = fe.currency_exposure(exposures, prices={"BZ-2027-03": "71", "BM-2027-03": "71"})
        assert (usd.long_contracts, usd.short_contracts) == (2, -3)
        assert (usd.long_notional, usd.short_notional) == (D(142000), D(-21300))
