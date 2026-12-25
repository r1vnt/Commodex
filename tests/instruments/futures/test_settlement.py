"""Futures settlement: versioned prices, the settlement chain, intraday calls, corrections, final prices, currency."""

from __future__ import annotations

from datetime import UTC, date, datetime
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
from commodex.instruments.cashflows.references import PartyReference
from commodex.instruments.futures import contracts as fc
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import settlement as fs
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference

MARKET = MarketReference(market_id="SYNTHETIC.EXCHANGE", market_type="exchange")
HOLDER, CCP = PartyReference(party_id="A1", role="holder"), PartyReference(party_id="CCP", role="clearing_house")


def at(day, hour, minute=0):
    return datetime(2027, 1, day, hour, minute, tzinfo=UTC)


def lifecycle(product, contract, **events):
    return ContractLifecycle(
        contract=ContractReference(contract_id=contract, product_id=product, tenor=YearMonth(2027, 3)),
        definition_version="1", windows=(), settlement_method=SettlementMethod.CASH, as_of=None, recorded_as_of=None,
        registry_hash="synthetic", completeness=LifecycleCompleteness.COMPLETE,
        events=tuple(ContractEvent(contract_id=contract, event_type=ContractEventType(k), occurrence_index=0, value=d,
                                   applicability=EventApplicability.REQUIRED,
                                   status=EventResolutionStatus.CONFIRMED, rule_id=f"rule.{k}", rule_version="1")
                     for k, d in events.items()))


def economics(size=1000, size_class="standard"):
    return fu.ContractEconomics(contract_size=size, size_unit="bbl", currency="USD", quotation_unit="USD/bbl",
                                tick_size=D("0.01"), size_class=size_class)


def spec(name):
    return SpecificationReference(specification_id=f"SYNTHETIC.{name}")


def listed(product, month, **events):
    maturity = fu.FuturesMaturity.monthly(2027, month)
    contract = f"{product.product_id}-{maturity.name}"
    return product.create_instrument(maturity=maturity, lifecycle=lifecycle(str(product.product_id), contract,
                                                                            **events))


BRENT = listed(fc.cash_settled_product(product_id="BZ", specification=spec("BRENT"), economics=economics(),
                                       commodity=CommodityReference(commodity_id="BRENT"), market_reference=MARKET),
               3, LTD=date(2027, 1, 29), FSD=date(2027, 1, 29))


def trade(tid, side, contracts, price, when):
    return fu.FuturesTrade(trade_id=tid, instrument=BRENT, account_id="A1", side=side, contracts=contracts,
                           price=D(price), executed_at=when)


def session(day, final=False, payment=True):
    return fs.ChainSession(session=date(2027, 1, day), closes_at=at(day, 19, 30), cutoff=at(day, 21),
                           payment_date=date(2027, 1, day + 1) if payment else None, final=final)


def price(day, value, version=1, received=None, kind="daily", reason=""):
    received = received or at(day, 20)
    return fs.SettlementPrice(instrument_id=BRENT.instrument_id, session=date(2027, 1, day), price=D(value),
                              published_at=min(received, at(day, 19, 45)), received_at=received, version=version,
                              kind=kind, reason=reason, source="SYNTHETIC")


def chain(ledger, prices, days=(4, 5, 6), known_at=None, **extra):
    return fs.build_chain(chain_id="CH", instrument=BRENT, account_id="A1", holder=HOLDER, clearing_house=CCP,
                          sessions=extra.pop("sessions", [session(d) for d in days]),
                          prices=fs.SettlementPriceBook.of(prices), ledger=ledger,
                          known_at=known_at or at(10, 0), **extra)


def book_of(*trades):
    ledger = fp.PositionLedger.with_accounts({"A1": "net"})
    for t in trades:
        ledger = ledger.record_trade(t)
    return ledger


class TestDailyVariation:
    def test_spec_table_and_total_equals_move_from_entry(self) -> None:
        ledger = book_of(trade("T1", "buy", 10, "70.00", at(4, 15)))
        result = chain(ledger, [price(4, "70.50"), price(5, "69.80"), price(6, "71.20")])
        assert [p.variation for p in result.periods] == [D(5000), D(-7000), D(14000)]
        assert result.total_paid == D(12000) == D(10) * 1000 * (D("71.20") - D("70.00"))
        assert result.reconcile() == 0 and result.validate(fs.SettlementPriceBook.of(
            [price(4, "70.50"), price(5, "69.80"), price(6, "71.20")])) == ()
        assert [(p.opening_holding, p.closing_holding) for p in result.periods] == [(0, 10), (10, 10), (10, 10)]
        attrs = result.periods[1].segments[0].cashflow.metadata.attributes
        assert attrs["price_received_at"] == at(5, 20).isoformat() and attrs["price_published_at"]

    def test_engine_and_contract_formula_agree(self) -> None:
        amount = fs.variation_amount(BRENT, opening=3, prior_price=D(70), settlement_price=D("71.25"),
                                     fills=[fs.PeriodFill(fill_id="F", contracts=-1, price=D("71.00"))])
        result = fs.strike_variation(cashflow_id="X", instrument=BRENT, holder=HOLDER, clearing_house=CCP,
                                     session=date(2027, 1, 4), payment_date=None, opening=3, prior_price=D(70),
                                     settlement_price=D("71.25"),
                                     fills=[fs.PeriodFill(fill_id="F", contracts=-1, price=D("71.00"))])
        assert amount == result.total_signed_variation == D(3750) - D(250)


class TestUnresolvedAndCorrections:
    def test_missing_price_leaves_later_periods_provisional_until_it_arrives(self) -> None:
        ledger = book_of(trade("T1", "buy", 10, "70.00", at(4, 15)))
        prices = [price(4, "70.50"), price(6, "71.20")]
        result = chain(ledger, prices, known_at=at(6, 23))
        assert [p.status for p in result.periods] == [fs.PeriodStatus.SETTLED, fs.PeriodStatus.UNRESOLVED,
                                                      fs.PeriodStatus.PROVISIONAL]
        assert result.periods[2].blocked_by == result.periods[1].period_id and result.periods[2].variation is None
        assert result.total_paid == D(5000)  # nothing estimated for the gap
        late = chain(ledger, [*prices, price(5, "69.80", received=at(7, 9))], known_at=at(7, 12))
        assert late.resolved and late.periods[1].struck_at == at(7, 9) == late.periods[2].struck_at
        assert late.total_paid == D(12000)

    def correction_case(self, revision_received):
        ledger = book_of(trade("T0", "buy", 1, "100", at(3, 15)))
        prices = [price(4, "100"), price(5, "105"), price(6, "110"),
                  price(4, "101", version=2, received=revision_received, reason="exchange revision")]
        return chain(ledger, prices, start=at(3, 19, 30), initial_price=D(100))

    def test_revision_after_the_next_day_settled_nets_to_zero_and_keeps_the_carried_price(self) -> None:
        result = self.correction_case(at(5, 22))
        (correction,) = result.corrections
        assert [cf.signed_amount for cf in correction.cashflows] == [D(1000), D(-1000)]
        assert correction.following_period_id == result.periods[1].period_id and not correction.carried_price_changed
        assert correction.corrected_period_id == result.periods[0].period_id
        assert [p.variation for p in result.periods] == [D(0), D(5000), D(5000)]
        assert result.total_paid == D(10000) and result.reconcile() == 0

    def test_revision_before_the_next_day_settled_moves_its_prior_price(self) -> None:
        result = self.correction_case(at(5, 20, 30))
        (correction,) = result.corrections
        assert [cf.signed_amount for cf in correction.cashflows] == [D(1000)]
        assert result.periods[1].prior_price == D(101) and result.periods[1].variation == D(4000)
        assert result.total_paid == D(10000)

    def test_versions_must_be_ordered_and_complete(self) -> None:
        with pytest.raises(fu.FuturesValidationError, match="gaps"):
            fs.SettlementPriceBook.of([price(4, "1"), price(4, "2", version=3)])
        with pytest.raises(fu.FuturesValidationError, match="states why"):
            price(4, "1").revise(D(2), published_at=at(4, 22), received_at=at(4, 22), reason="")


class TestIntraday:
    def test_calls_are_part_of_the_day_and_eod_pays_the_remainder(self) -> None:
        ledger = book_of(trade("T1", "buy", 10, "70.00", at(4, 15)), trade("T2", "buy", 2, "70.10", at(5, 15)))
        call = fs.IntradayCall(call_id="IC1", session=date(2027, 1, 5), called_at=at(5, 14), mark_price=D("70.00"),
                               received_at=at(5, 14, 5), supplied_amount=D(-4900))
        result = chain(ledger, [price(4, "70.50"), price(5, "69.80")], days=(4, 5), intraday_calls=[call])
        day = result.periods[1]
        assert [s.total_signed_variation for s in day.intraday_payments] == [D(-5000)]
        assert day.end_of_day_payment == D(-2600) and day.variation == D(-7600)
        assert fs.variation_amount(BRENT, opening=10, prior_price=D("70.50"), settlement_price=D("69.80"),
                                   fills=day.fills) == D(-7600)
        assert any("differs by 100" in d for d in day.diagnostics)


class TestFinalSettlement:
    def test_exchange_final_price_enters_the_chain_and_only_the_last_change_is_paid(self) -> None:
        ledger = book_of(trade("T1", "buy", 2, "80.00", at(27, 15)))
        prices = fs.SettlementPriceBook.of([price(28, "81.00")])
        sessions = [session(28), session(29, final=True)]
        assert fs.final_from_exchange(BRENT, prices) is None
        prices = prices.add(price(29, "79.50"))
        final = fs.final_from_exchange(BRENT, prices)
        assert final.is_final and final.price == D("79.50")
        result = fs.build_chain(chain_id="CH", instrument=BRENT, account_id="A1", holder=HOLDER, clearing_house=CCP,
                                sessions=sessions, prices=prices.add(final.as_settlement_price()), ledger=ledger,
                                known_at=at(30, 0))
        assert [p.variation for p in result.periods] == [D(2000), D(-3000)]

    def test_partial_average_is_an_estimate_and_cannot_settle(self) -> None:
        product = fc.average_price_product(product_id="BAV", specification=spec("BAV"), market_reference=MARKET,
                                           commodity=CommodityReference(commodity_id="BRENT"), economics=economics(),
                                           observable_id="SYNTHETIC.BRENT", precision=2)
        feb = listed(product, 2, FSD=date(2027, 3, 1), LTD=date(2027, 2, 26))
        days = feb.variant("average_price").fixing_days(feb)
        partial = fs.final_from_average(feb, {d: D(80) for d in days[:5]}, published_at=at(9, 1),
                                        received_at=at(9, 1))
        assert partial.status is fs.FinalPriceStatus.ESTIMATE and partial.price == D(80)
        with pytest.raises(fu.InvalidFuturesPriceError, match="estimate"):
            partial.as_settlement_price()
        full = fs.final_from_average(feb, {d: D(80) + i for i, d in enumerate(days)}, published_at=at(9, 1),
                                     received_at=at(9, 1))
        assert full.is_final and full.as_settlement_price().kind is fs.SettlementPriceKind.FINAL

    def test_index_pinned_and_physical_sources(self) -> None:
        index = listed(fc.cash_settled_product(
            product_id="IX", specification=spec("IX"), economics=economics(), market_reference=MARKET,
            commodity=CommodityReference(commodity_id="BRENT"),
            final_price=fu.FinalPriceTerms(source="index_fixing", observable_id="SYN.IDX")),
            3, LTD=date(2027, 2, 26), FSD=date(2027, 3, 1))
        with pytest.raises(fu.FuturesValidationError, match="stated for"):
            fs.final_from_index(index, value=D(80), fixing_date=date(2027, 2, 26), observable_id="SYN.IDX",
                                published_at=at(9, 1), received_at=at(9, 1))
        assert fs.final_from_index(index, value=D(80), fixing_date=date(2027, 3, 1), observable_id="SYN.IDX",
                                   published_at=at(9, 1), received_at=at(9, 1)).is_final

        mini = listed(fc.cash_settled_product(product_id="QM", specification=spec("QM"), market_reference=MARKET,
                                              commodity=CommodityReference(commodity_id="WTI"),
                                              economics=economics(500, "mini"), reference_product="CL"),
                      5, LTD=date(2027, 4, 20), FSD=date(2027, 4, 20))
        reference = fs.SettlementPriceBook.of([
            fs.SettlementPrice(instrument_id="CL-2027-05", session=date(2027, 4, 20), price=D("72.40"), kind="final",
                               published_at=at(9, 1), received_at=at(9, 2)),
            fs.SettlementPrice(instrument_id="CL-2027-06", session=date(2027, 5, 19), price=D(99), kind="final",
                               published_at=at(9, 1), received_at=at(9, 2))])
        pinned = fs.final_from_pinned(mini, reference)
        assert pinned.price == D("72.40") and ("pinned_instrument", "CL-2027-05") in pinned.evidence

        wti = listed(fc.physical_product(
            product_id="CL", specification=spec("CL"), commodity=CommodityReference(commodity_id="WTI"),
            economics=economics(), market_reference=MARKET, assignment_method="pro_rata",
            delivery_terms=fu.FuturesDeliveryTerms(delivery_style="single_window",
                                                   locations=(LocationReference(location_id="SYN.HUB"),))),
            3, LTD=date(2027, 2, 19))
        delivery = fs.final_for_physical(wti, delivery_settlement_price=D("71.00"), determined_on=date(2027, 2, 19),
                                         published_at=at(9, 1), received_at=at(9, 1))
        invoice = fs.delivery_invoice_amount(wti, 3, delivery)
        assert (invoice.quantity, invoice.amount) == (D(3000), D(213000))
        with pytest.raises(fu.FuturesValidationError, match="cash-settled"):
            fs.final_for_physical(BRENT, delivery_settlement_price=D(1), determined_on=date(2027, 1, 29),
                                  published_at=at(9, 1), received_at=at(9, 1))


class TestCurrency:
    def test_conversion_is_a_separate_pair_of_cash_flows(self) -> None:
        ledger = book_of(trade("T1", "buy", 10, "70.00", at(4, 15)))
        variation = chain(ledger, [price(4, "70.50")], days=(4,)).periods[0].segments[0].cashflow
        converted = fs.convert_variation(variation, conversion_id="FX1", holder=HOLDER,
                                         converter=PartyReference(party_id="BANK"), target_currency="EUR",
                                         rate=D("0.92"), rate_source="SYNTHETIC.FX", fixed_at=at(5, 9))
        assert converted.converted_amount == D(4600)
        assert converted.outgoing.signed_amount == D(-5000) and str(converted.outgoing.currency) == "USD"
        assert converted.incoming.signed_amount == D(4600) and str(converted.incoming.currency) == "EUR"
        assert converted.incoming.cashflow_type == fs.VARIATION_FX_CONVERSION
        assert converted.incoming.metadata.attributes["converts_cashflow_id"] == str(variation.cashflow_id)
        assert variation.signed_amount == D(5000)  # the variation itself is unchanged
        assert fs.quanto_terms(BRENT) is None


class TestLateEventsAndPaymentDates:
    def test_late_booking_and_late_bust_are_caught_up_and_reconcile(self) -> None:
        late = book_of(trade("T1", "buy", 10, "70.00", at(4, 15)))
        late = late.record_trade(trade("T2", "buy", 2, "70.20", at(4, 16)), recorded_at=at(5, 22))
        prices = [price(4, "70.50"), price(5, "69.80"), price(6, "71.20")]
        result = chain(late, prices)
        (catch_up,) = result.catch_ups
        assert (catch_up.reason, catch_up.contracts, catch_up.amount) == ("late booking", 2, D(-800))
        assert catch_up.through_period_id == result.periods[1].period_id
        assert catch_up.payment_date == date(2027, 1, 7)  # the next scheduled payment after booking
        assert result.periods[0].closing_holding == 10 and result.periods[2].opening_holding == 12
        assert result.total_paid == D(14000) and result.reconcile() == 0

        busted = late.bust("T1", reversal_id="B1", recorded_at=at(6, 22))
        after = chain(busted, prices)
        assert after.catch_ups[-1].reason == "reversal" and after.catch_ups[-1].amount == D(-12000)
        assert after.reconcile() == 0 and after.total_paid == after.expected_total()

    def test_gap_information_and_late_payment_dates(self) -> None:
        ledger = book_of(trade("T1", "buy", 10, "70.00", at(4, 15)))
        prices = [price(4, "70.50"), price(6, "71.20")]
        (gap,) = chain(ledger, prices, known_at=at(6, 23)).gaps
        assert (gap.from_price, gap.to_price, gap.variation_across_gap, gap.is_payment) == \
            (D("70.50"), D("71.20"), D(7000), False)
        resolved = chain(ledger, [*prices, price(5, "69.80", received=at(7, 9))], known_at=at(7, 12))
        assert resolved.periods[1].struck_late and resolved.periods[1].payment_date == date(2027, 1, 7)
        assert resolved.periods[0].payment_date == date(2027, 1, 5) and not resolved.gaps

    def test_corrections_are_paid_on_the_next_scheduled_date(self) -> None:
        ledger = book_of(trade("T0", "buy", 1, "100", at(3, 15)))
        prices = [price(4, "100"), price(5, "105"), price(6, "110"),
                  price(4, "101", version=2, received=at(5, 22), reason="exchange revision")]
        result = chain(ledger, prices, start=at(3, 19, 30), initial_price=D(100))
        assert {cf.payment_date for cf in result.corrections[0].cashflows} == {date(2027, 1, 7)}


class TestOneVariationEngine:
    """Section 2.4: the Core and Payoffs variation formulas agree with the shared engine."""

    @pytest.mark.parametrize(("quantity", "previous", "current"),
                             [(3, "70.00", "71.25"), (-5, "100", "97.5"), (1, "-12.40", "3.10"), (7, "0.01", "0.02")])
    def test_core_and_payoffs_match_the_engine(self, quantity, previous, current) -> None:
        from commodex.core.conventions.settlement.daily import variation_margin_amount
        from commodex.instruments.payoffs.linear.base import LinearDirection
        from commodex.instruments.payoffs.linear.variation import (
            evaluate_variation_settlement,
        )

        engine = fs.strike_variation(cashflow_id="E", instrument=BRENT, holder=HOLDER, clearing_house=CCP,
                                     session=date(2027, 1, 4), payment_date=None, opening=quantity,
                                     prior_price=D(previous), settlement_price=D(current)).total_signed_variation
        side = "long" if quantity > 0 else "short"
        core = variation_margin_amount(side, abs(quantity), D(current), D(previous), contract_multiplier=1000)
        payoff = evaluate_variation_settlement(
            f_t=D(current), f_prev=D(previous), contract_count=abs(quantity), contract_multiplier=1000,
            currency="USD", direction=LinearDirection.LONG if quantity > 0 else LinearDirection.SHORT).value
        assert engine == core == payoff
