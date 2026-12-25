"""Section 26.2: property-based invariants of variation, delivery, cascading, series and resolution.

Hypothesis runs derandomised, so every run explores the same examples.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from itertools import pairwise

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as hs

from commodex.instruments.futures import delivery as fd
from commodex.instruments.futures import expiry as fx
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import settlement as fs
from commodex.instruments.futures.fingerprinting import fingerprint_result
from commodex.instruments.futures.resolution import resolve_future

from . import test_continuous as tc
from . import test_delivery as td
from . import test_expiry as te
from . import test_resolution as tr
from .test_settlement import BRENT, at, chain, price, session

PROPERTY = settings(derandomize=True, max_examples=30, deadline=None,
                    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])

# Prices on the 0.01 tick, including negative prices.
PRICES = hs.integers(min_value=-5000, max_value=15000).map(lambda cents: D(cents) / 100)
SIDES = hs.sampled_from(["buy", "sell"])
SIZE = BRENT.economics.contract_size


@hs.composite
def trading(draw, days=(4, 5, 6)):
    """Trades on the first two days, and one settlement price per day."""
    trades = []
    for index in range(draw(hs.integers(min_value=1, max_value=4))):
        day = draw(hs.sampled_from(days[:-1]))
        trades.append(te.trade(BRENT, f"T{index}", "A1", draw(SIDES), draw(hs.integers(1, 9)), str(draw(PRICES)),
                               at(day, 15)))
    settles = {day: draw(PRICES) for day in days}
    return trades, settles


def ledger_of(trades, accounts=("A1",)):
    ledger = fp.PositionLedger.with_accounts({a: "net" for a in accounts})
    for t in trades:
        ledger = ledger.record_trade(t)
    return ledger


def signed(t):
    return t.contracts if t.side.value == "buy" else -t.contracts


def run(trades, settles, days=(4, 5, 6), account="A1", **extra):
    book = [price(d, str(p)) for d, p in settles.items()]
    return chain(ledger_of(trades, {t.account_id for t in trades} | {account}), book, days=days,
                 sessions=[session(d) for d in days], **extra) if account == "A1" else fs.build_chain(
        chain_id="CH", instrument=BRENT, account_id=account, holder=te.HOLDER, clearing_house=te.CCP,
        sessions=[session(d) for d in days], prices=fs.SettlementPriceBook.of(book),
        ledger=ledger_of(trades, {t.account_id for t in trades} | {account}), known_at=at(10, 0))


class TestVariation:
    @PROPERTY
    @given(trading())
    def test_total_variation_is_final_value_minus_the_cost_of_all_trades(self, case) -> None:
        trades, settles = case
        expected = sum((signed(t) * SIZE * (settles[6] - t.price) for t in trades), D(0))
        assert run(trades, settles).total_paid == expected

    @PROPERTY
    @given(trading(), PRICES)
    def test_intraday_calls_do_not_change_the_days_total(self, case, mark) -> None:
        trades, settles = case
        plain = run(trades, settles)
        call = fs.IntradayCall(call_id="IC", session=date(2027, 1, 5), called_at=at(5, 16), mark_price=mark,
                               received_at=at(5, 16, 5))
        split = run(trades, settles, intraday_calls=[call])
        assert split.periods[1].variation == plain.periods[1].variation
        assert split.total_paid == plain.total_paid

    @PROPERTY
    @given(trading())
    def test_long_and_short_receive_equal_and_opposite_variation(self, case) -> None:
        trades, settles = case
        mirror = [replace(t, trade_id=f"M{t.trade_id}", account_id="A2",
                          side="sell" if t.side.value == "buy" else "buy") for t in trades]
        assert run(trades + mirror, settles).total_paid == -run(trades + mirror, settles, account="A2").total_paid

    @PROPERTY
    @given(trading())
    def test_a_period_at_an_unchanged_price_pays_nothing(self, case) -> None:
        trades, settles = case
        longer = run(trades, {**settles, 7: settles[6]}, days=(4, 5, 6, 7))
        assert longer.periods[-1].variation == 0
        assert longer.total_paid == run(trades, settles).total_paid

    @PROPERTY
    @given(trading(), hs.sampled_from([4, 5]), PRICES)
    def test_correcting_an_earlier_day_changes_total_variation_by_zero(self, case, day, revised) -> None:
        trades, settles = case
        book = [price(d, str(p)) for d, p in settles.items()]
        correction = price(day, str(revised), version=2, received=at(7, 12), reason="SYNTHETIC correction")
        before = chain(ledger_of(trades), book)
        after = chain(ledger_of(trades), [*book, correction])
        assert after.total_paid == before.total_paid

    @PROPERTY
    @given(trading(), hs.sampled_from(["fifo", "lifo", "average"]))
    def test_lot_matching_never_changes_cash_flows(self, case, method) -> None:
        trades, settles = case
        ledger = ledger_of(trades)
        fp.match_lots(ledger, "A1", BRENT, at(7, 0), method=method)  # reporting only
        assert run(trades, settles).cashflows == chain(ledger, [price(d, str(p)) for d, p in settles.items()]).cashflows

    @PROPERTY
    @given(hs.integers(1, 9), PRICES, PRICES, trading())
    def test_offsetting_trades_leave_no_holding_and_no_later_cash_flows(self, contracts, buy, sell, case) -> None:
        _, settles = case
        trades = [te.trade(BRENT, "B", "A1", "buy", contracts, str(buy), at(4, 14)),
                  te.trade(BRENT, "S", "A1", "sell", contracts, str(sell), at(4, 15))]
        result = run(trades, settles)
        assert ledger_of(trades).holding("A1", BRENT, at(4, 16)).net_contracts == 0
        assert result.periods[0].variation == contracts * SIZE * (sell - buy)
        assert all(p.variation == 0 for p in result.periods[1:])


class TestDeliveryAndCascade:
    @PROPERTY
    @given(hs.integers(1800, 2400).map(lambda q: D(q) / 4), hs.lists(hs.integers(1600, 2600).map(
        lambda q: D(q) / 4), min_size=3, max_size=3))
    def test_par_invoice_minus_variation_is_the_original_purchase_cost(self, bought, settles) -> None:
        corn = te.CORN
        ledger = td.book_with(te.trade(corn, "B1", "L1", "buy", 1, str(bought), te.utc(2027, 2, 22, 15)))
        days = (22, 23, 24)
        sessions = [fs.ChainSession(session=date(2027, 2, d), closes_at=te.utc(2027, 2, d, 19, 30),
                                    cutoff=te.utc(2027, 2, d, 21), payment_date=date(2027, 2, d + 1)) for d in days]
        book = fs.SettlementPriceBook.of([fs.SettlementPrice(
            instrument_id=corn.instrument_id, session=date(2027, 2, d), price=p, published_at=te.utc(2027, 2, d, 19),
            received_at=te.utc(2027, 2, d, 20), source="SYNTHETIC") for d, p in zip(days, settles, strict=True)])
        result = fs.build_chain(chain_id="L1", instrument=corn, account_id="L1", holder=te.HOLDER,
                                clearing_house=te.CCP, sessions=sessions, prices=book, ledger=ledger,
                                known_at=te.utc(2027, 2, 25))
        invoice = fd.delivery_invoice(corn, te.final(corn, str(settles[-1]), kind="physical_delivery",
                                                     received=te.utc(2027, 2, 26)),
                                      invoice_id="INV", obligation_id="DLV", seller=td.SELLER, buyer=td.BUYER,
                                      contracts=1)
        assert invoice.amount - result.total_paid == corn.economics.notional(bought, 1)

    @PROPERTY
    @given(hs.integers(2025, 2032), hs.integers(1, 9), PRICES)
    def test_cascading_preserves_quantity_and_creates_no_variation(self, year, contracts, final_price) -> None:
        maturity = te.fu.FuturesMaturity.annual(year)
        parent = te.listed(te.YEAR, maturity, LTD=date(year - 1, 12, 28), FSD=date(year - 1, 12, 28))
        rule = replace(te.CASCADE, parent_product_id=str(te.YEAR.product_id))
        planned = fx.plan_cascade(parent, rule, lifecycle_for=te.child_lifecycle)
        plan = fx.plan_cascade(parent, rule, listed=planned.child_instruments)
        assert plan.parent_quantity == plan.children_quantity and plan.parent_intervals == plan.children_intervals
        ledger = fp.PositionLedger.with_accounts({"A1": "net"}).record_trade(
            te.trade(parent, "T1", "A1", "buy", contracts, "80.00", te.utc(year - 1, 11, 2)))
        done = fx.apply_cascade(ledger, plan, te.final(parent, str(final_price), received=te.utc(year - 1, 12, 28, 18)),
                                at=te.utc(year - 1, 12, 28, 18))
        assert all(t.profit_or_loss == 0 for t in done.transfers)
        assert done.child_opening_price == final_price


@hs.composite
def two_contract_book(draw, positive=False):
    low = 1 if positive else -5000
    values = [D(draw(hs.integers(low, 15000))) / 100 for _ in range(8)]
    days = (25, 26, 27, 28)
    return fs.SettlementPriceBook.of(
        [tc.price(tc.MAR, d, str(v)) for d, v in zip(days, values[:4], strict=True)]
        + [tc.price(tc.APR, d, str(v)) for d, v in zip(days, values[4:], strict=True)])


def segments(series):
    """Consecutive values held in one contract: (previous, current) pairs that never cross a roll."""
    values = series.values
    return [(a, b) for a, b in pairwise(values) if a.contracts == b.contracts]


class TestSeries:
    @PROPERTY
    @given(two_contract_book())
    def test_difference_adjustment_preserves_daily_changes_within_each_contract(self, book) -> None:
        raw = tc.build(book=book)
        adjusted = tc.build(tc.definition(adjustment="difference"), book=book)
        for (ra, rb), (aa, ab) in zip(segments(raw), segments(adjusted), strict=True):
            assert ab.value - aa.value == rb.value - ra.value

    @PROPERTY
    @given(two_contract_book(positive=True))
    def test_ratio_adjustment_preserves_daily_returns_within_each_contract(self, book) -> None:
        raw = tc.build(book=book)
        adjusted = tc.build(tc.definition(adjustment="ratio"), book=book)
        for (ra, rb), (aa, ab) in zip(segments(raw), segments(adjusted), strict=True):
            assert abs(ab.value / aa.value - rb.value / ra.value) < D("1e-25")


class TestResolution:
    @PROPERTY
    @given(hs.sampled_from([27, 28, 29]))
    def test_repeating_a_resolution_gives_the_same_result(self, day) -> None:
        when = te.utc(2027, 1, day, 22)
        first = resolve_future(BRENT_HELD, tr.ctx(when), tr.holding_inputs())
        again = resolve_future(BRENT_HELD, tr.ctx(when), tr.holding_inputs())
        assert first == again and fingerprint_result(first) == fingerprint_result(again)

    @PROPERTY
    @given(hs.sampled_from([27, 28]), PRICES)
    def test_information_dated_after_the_cutoff_changes_nothing(self, day, late_price) -> None:
        when = te.utc(2027, 1, day, 22)
        late = fs.SettlementPrice(instrument_id=BRENT_HELD.instrument_id, session=date(2027, 1, day),
                                  price=late_price, published_at=te.utc(2027, 1, 30, 9), received_at=te.utc(2027, 1, 30, 9),
                                  version=2, reason="SYNTHETIC late revision", source="SYNTHETIC")
        trade_later = te.trade(BRENT_HELD, "T9", "A1", "sell", 3, "70.00", te.utc(2027, 1, 29, 15))  # after the cutoff
        base = resolve_future(BRENT_HELD, tr.ctx(when), tr.holding_inputs())
        prices = fs.SettlementPriceBook.of([*tr.PRICES.prices, late])
        later = resolve_future(BRENT_HELD, tr.ctx(when),
                               tr.holding_inputs(ledger=tr.brent_ledger().record_trade(trade_later), prices=prices))
        assert later.cashflows == base.cashflows and later.holding == base.holding
        assert later.settlement == base.settlement


BRENT_HELD = te.BRENT
