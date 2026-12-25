"""Futures expiry: independent contract dates, deadlines, expiry outcomes and cascading."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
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
from commodex.instruments.base.types import InstrumentReference
from commodex.instruments.cashflows.references import PartyReference
from commodex.instruments.futures import contracts as fc
from commodex.instruments.futures import expiry as fx
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import settlement as fs
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference

MARKET = MarketReference(market_id="SYNTHETIC.EXCHANGE", market_type="exchange")
HOLDER, CCP = PartyReference(party_id="A1", role="holder"), PartyReference(party_id="CCP", role="clearing_house")


def utc(y, m, d, h=12, minute=0):
    return datetime(y, m, d, h, minute, tzinfo=UTC)


def lifecycle(product, contract, events):
    built = []
    for kind, value in events.items():
        for index, day in enumerate(value if isinstance(value, tuple) else (value,)):
            built.append(ContractEvent(contract_id=contract, event_type=ContractEventType(kind), occurrence_index=index,
                                       value=day, applicability=EventApplicability.REQUIRED,
                                       status=EventResolutionStatus.CONFIRMED, rule_id=f"rule.{kind}",
                                       rule_version="1"))
    return ContractLifecycle(
        contract=ContractReference(contract_id=contract, product_id=product, tenor=YearMonth(2027, 3)),
        definition_version="1", windows=(), settlement_method=SettlementMethod.CASH, as_of=None, recorded_as_of=None,
        registry_hash="synthetic", completeness=LifecycleCompleteness.COMPLETE, events=tuple(built))


def spec(name):
    return SpecificationReference(specification_id=f"SYNTHETIC.{name}")


def listed(product, maturity, **events):
    contract = f"{product.product_id}-{maturity.name}"
    return product.create_instrument(maturity=maturity, lifecycle=lifecycle(str(product.product_id), contract, events))


BRENT = listed(fc.cash_settled_product(
    product_id="BZ", specification=spec("BRENT"), commodity=CommodityReference(commodity_id="BRENT"),
    market_reference=MARKET, economics=fu.ContractEconomics(contract_size=1000, size_unit="bbl", currency="USD",
                                                            quotation_unit="USD/bbl", tick_size=D("0.01"))),
    fu.FuturesMaturity.monthly(2027, 3), FTD=date(2026, 1, 5), LTD=date(2027, 1, 29), FSD=date(2027, 1, 29),
    PAY=(date(2027, 1, 30), date(2027, 2, 1)))

CORN = listed(fu.FuturesProduct(
    product_id="ZC", specification=spec("CORN"), commodity=CommodityReference(commodity_id="CORN"),
    market_reference=MARKET,
    economics=fu.ContractEconomics(contract_size=5000, size_unit="bu", currency="USD", quotation_unit="USc/bu",
                                   price_scale=D("0.01"), tick_size=D("0.25")),
    settlement_terms=fu.FuturesSettlementTerms(final_settlement="physical",
                                               final_price=fu.FinalPriceTerms(source="exchange_settlement")),
    delivery_terms=fu.FuturesDeliveryTerms(delivery_style="single_window",
                                           locations=(LocationReference(location_id="SYNTHETIC.ILLINOIS"),))),
    fu.FuturesMaturity.monthly(2027, 3), FTD=date(2025, 12, 15), FPD=date(2027, 2, 24), FND=date(2027, 2, 26),
    LTD=date(2027, 3, 12), LND=date(2027, 3, 29), FDD=date(2027, 3, 1), LDD=date(2027, 3, 31),
    FINAL_PAY=date(2027, 4, 2))


def trade(instrument, tid, account, side, contracts, price, when):
    return fu.FuturesTrade(trade_id=tid, instrument=instrument, account_id=account, side=side, contracts=contracts,
                           price=D(price), executed_at=when)


def final(instrument, value, *, kind="exchange_settlement", status="final", received=None, day=None):
    received = received or utc(2027, 1, 29, 20)
    return fs.FinalPrice(instrument_id=str(instrument.instrument_id), kind=fs.FinalPriceKind(kind),
                         status=fs.FinalPriceStatus(status), price=D(value), determined_on=day or received.date(),
                         published_at=received, received_at=received)


# ------------------------------------------------------------------------------------------------ dates


class TestContractDates:
    def test_dates_are_read_independently_and_notice_can_precede_last_trade(self) -> None:
        dates = fx.contract_dates(CORN)
        assert dates.first_notice == date(2027, 2, 26) < dates.last_trade == date(2027, 3, 12)
        assert dates.notice_before_last_trade is True
        assert dates.assignable_while_trading(date(2027, 3, 1)) is True
        assert dates.assignable_while_trading(date(2027, 2, 25)) is False
        assert dates.sources[fx.ContractDate.FIRST_DELIVERY] == "FDD"
        assert dates.missing() == (fx.ContractDate.EXPIRY, fx.ContractDate.FINAL_FIXING)  # never filled in
        assert dates.delivery_risk(date(2027, 2, 24)) is True  # first position day, before first notice

    def test_phases_follow_the_dates_without_deriving_any(self) -> None:
        dates = fx.contract_dates(CORN)
        phase = dates.phase
        assert phase(date(2025, 12, 1)) is fx.ContractPhase.BEFORE_TRADING
        assert phase(date(2027, 2, 1)) is fx.ContractPhase.TRADING
        assert phase(date(2027, 3, 5)) is fx.ContractPhase.TRADING_IN_NOTICE
        assert phase(date(2027, 3, 20)) is fx.ContractPhase.NOTICE
        assert phase(date(2027, 3, 30)) is fx.ContractPhase.DELIVERY
        assert phase(date(2027, 4, 1)) is fx.ContractPhase.AWAITING_SETTLEMENT
        assert phase(date(2027, 4, 3)) is fx.ContractPhase.COMPLETE

    def test_last_occurrence_of_payment_and_impossible_orderings(self) -> None:
        dates = fx.contract_dates(BRENT)
        assert dates.final_payment == date(2027, 2, 1) and dates.sources[fx.ContractDate.FINAL_PAYMENT] == "PAY"
        assert dates.first_notice is None and dates.notice_before_last_trade is None
        broken = listed(BRENT_PRODUCT, fu.FuturesMaturity.monthly(2027, 4), FTD=date(2027, 2, 1),
                        LTD=date(2027, 2, 26), FDD=date(2027, 3, 10), LDD=date(2027, 3, 1))
        with pytest.raises(fu.FuturesValidationError, match="last_delivery"):
            fx.contract_dates(broken)
        assert fx.contract_dates(broken, strict=False).issues()[0].later is fx.ContractDate.LAST_DELIVERY
        unknown = listed(BRENT_PRODUCT, fu.FuturesMaturity.monthly(2027, 5), FTD=date(2027, 2, 1))
        assert fx.contract_dates(unknown).phase(date(2027, 3, 1)) is fx.ContractPhase.UNDETERMINED


BRENT_PRODUCT = fc.cash_settled_product(
    product_id="BZ", specification=spec("BRENT"), commodity=CommodityReference(commodity_id="BRENT"),
    market_reference=MARKET, economics=fu.ContractEconomics(contract_size=1000, size_unit="bbl", currency="USD",
                                                            quotation_unit="USD/bbl", tick_size=D("0.01")))


# -------------------------------------------------------------------------------------------- deadlines


class TestDeadlines:
    def test_long_must_close_the_business_day_before_first_notice(self) -> None:
        deadlines = fx.deadlines_for(fx.contract_dates(CORN))
        close_long = next(d for d in deadlines if d.action is fx.DeadlineAction.CLOSE_LONG_BEFORE_NOTICE)
        assert close_long.due_date == date(2027, 2, 25) and close_long.side is fx.DeadlineSide.LONG
        assert [d.action for d in fx.deadlines_for(fx.contract_dates(BRENT), deliverable=False)] == [
            fx.DeadlineAction.LAST_TRADE]
        status = fx.deadline_status
        assert status(close_long, utc(2027, 2, 20)).state is fx.DeadlineState.UPCOMING
        assert status(close_long, utc(2027, 2, 25, 9)).state is fx.DeadlineState.DUE_TODAY
        assert status(close_long, utc(2027, 2, 26, 9)).state is fx.DeadlineState.MISSED
        assert status(close_long, utc(2027, 2, 26, 9), completed_at=utc(2027, 2, 24)).state is fx.DeadlineState.MET
        assert status(close_long, utc(2027, 2, 26, 9),
                      completed_at=utc(2027, 2, 26, 8)).state is fx.DeadlineState.MET_LATE

    def test_deadlines_follow_the_sides_held_and_undated_ones_stay_visible(self) -> None:
        rules = (*fx.DEFAULT_DEADLINE_RULES,
                 fx.DeadlineRule(action="elect_settlement", anchor="expiry", side="both", cutoff=time(16),
                                 timezone="America/Chicago", source="Rulebook 7.3"))
        deadlines = fx.deadlines_for(fx.contract_dates(CORN), rules)
        assert deadlines[-1].due_at is None  # expiry date not given
        ledger = fp.PositionLedger.with_accounts({"L": "net", "S": "net", "F": "net"})
        ledger = ledger.record_trade(trade(CORN, "T1", "L", "buy", 2, "450", utc(2027, 2, 1)))
        ledger = ledger.record_trade(trade(CORN, "T2", "S", "sell", 2, "450", utc(2027, 2, 1)))
        at = utc(2027, 2, 10)
        long_ = {s.deadline.action for s in fx.outstanding_deadlines(ledger.holding("L", CORN, at), deadlines, at)}
        short = {s.deadline.action for s in fx.outstanding_deadlines(ledger.holding("S", CORN, at), deadlines, at)}
        assert fx.DeadlineAction.CLOSE_LONG_BEFORE_NOTICE in long_ - short
        assert fx.DeadlineAction.DECLARE_INTENTION in short - long_
        assert fx.DeadlineAction.ELECT_SETTLEMENT in long_ & short
        assert fx.outstanding_deadlines(ledger.holding("F", CORN, at), deadlines, at) == ()


# --------------------------------------------------------------------------------------------- outcomes


def brent_book():
    ledger = fp.PositionLedger.with_accounts({"A1": "net", "A2": "net", "A3": "net"})
    for t in (trade(BRENT, "T1", "A1", "buy", 10, "70.00", utc(2027, 1, 27, 15)),
              trade(BRENT, "T2", "A2", "sell", 10, "70.00", utc(2027, 1, 27, 15)),
              trade(BRENT, "T3", "A3", "buy", 4, "70.10", utc(2027, 1, 27, 15)),
              trade(BRENT, "T4", "A3", "sell", 4, "70.40", utc(2027, 1, 28, 15))):
        ledger = ledger.record_trade(t)
    return ledger


def session(day, final_=False):
    return fs.ChainSession(session=date(2027, 1, day), closes_at=utc(2027, 1, day, 19, 30),
                           cutoff=utc(2027, 1, day, 21), payment_date=date(2027, 1, day + 1), final=final_)


def settle(day, value):
    return fs.SettlementPrice(instrument_id=BRENT.instrument_id, session=date(2027, 1, day), price=D(value),
                              published_at=utc(2027, 1, day, 19, 45), received_at=utc(2027, 1, day, 20),
                              source="SYNTHETIC", kind="final" if day == 29 else "daily")


class TestOutcomes:
    def test_final_position_only_with_history_and_transfers_kept_apart(self) -> None:
        ledger = fp.PositionLedger.with_accounts({"A1": "net", "B": "net"})
        for t in (trade(BRENT, "R1", "A1", "buy", 7, "69", utc(2027, 1, 10)),
                  trade(BRENT, "R2", "A1", "sell", 7, "69.5", utc(2027, 1, 11)),
                  trade(BRENT, "T1", "A1", "buy", 5, "70", utc(2027, 1, 20))):
            ledger = ledger.record_trade(t)
        ledger = fp.record_transfer(ledger, fp.PositionTransfer(
            transfer_id="X1", instrument=BRENT, from_account="A1", to_account="B", contracts=2, price=D("70.1"),
            occurred_at=utc(2027, 1, 21)))
        ledger = fx.settle_cash_expiry(ledger, BRENT, final(BRENT, "71"), at=utc(2027, 1, 29, 19, 30),
                                       recorded_at=utc(2027, 1, 29, 20, 30))
        a1 = fx.expiry_report(ledger, BRENT, as_of=utc(2027, 2, 1)).account("A1")
        assert a1.outcomes == (fx.ExpiryOutcome.CASH_SETTLED,)  # the earlier round trip is history only
        assert a1.part("cash_settled").long_closed == 3 and a1.transferred_out[0].long_closed == 2
        assert {p.outcome for p in a1.lifetime} == {fx.ExpiryOutcome.CLOSED_BEFORE_EXPIRY,
                                                   fx.ExpiryOutcome.CASH_SETTLED}


    def test_cash_expiry_closes_every_holding_and_reports_final_variation(self) -> None:
        ledger = fx.settle_cash_expiry(brent_book(), BRENT, final(BRENT, "71.20"), at=utc(2027, 1, 29, 19, 30),
                                       recorded_at=utc(2027, 1, 29, 20, 30))
        prices = fs.SettlementPriceBook.of([settle(27, "70.50"), settle(28, "69.80"), settle(29, "71.20")])
        chain = fs.build_chain(chain_id="A1", instrument=BRENT, account_id="A1", holder=HOLDER, clearing_house=CCP,
                               sessions=[session(27), session(28), session(29, True)], prices=prices, ledger=ledger,
                               known_at=utc(2027, 2, 2))
        report = fx.expiry_report(ledger, BRENT, as_of=utc(2027, 2, 2), final=final(BRENT, "71.20"),
                                  chains={"A1": chain})
        assert report.complete
        a1, a3 = report.account("A1"), report.account("A3")
        assert a1.principal_outcome is fx.ExpiryOutcome.CASH_SETTLED and a1.part("cash_settled").long_closed == 10
        assert a1.final_variation == D(14000) and a1.final_variation_status is fx.FinalVariationStatus.SETTLED
        assert chain.total_paid == D(12000)  # 10 x 1,000 x (71.20 - 70.00): the expiry fill adds nothing
        assert report.account("A2").part("cash_settled").short_closed == 10
        assert a3.principal_outcome is fx.ExpiryOutcome.CLOSED_BEFORE_EXPIRY and a3.parts[0].long_closed == 4
        assert a3.final_variation_status is fx.FinalVariationStatus.NOT_APPLICABLE
        assert report.contracts_by_outcome()[fx.ExpiryOutcome.CASH_SETTLED] == 20
        with pytest.raises(fu.FuturesHoldingError, match="no further position events"):
            ledger.record_trade(trade(BRENT, "T9", "A1", "buy", 1, "71", utc(2027, 1, 29, 21)))

    def test_estimates_and_unreceived_prices_cannot_settle(self) -> None:
        with pytest.raises(fu.InvalidFuturesPriceError, match="estimate"):
            fx.settle_cash_expiry(brent_book(), BRENT, final(BRENT, "71.20", status="estimate"),
                                  at=utc(2027, 1, 29, 21))
        with pytest.raises(fu.InvalidFuturesPriceError, match="not yet received"):
            fx.settle_cash_expiry(brent_book(), BRENT, final(BRENT, "71.20", received=utc(2027, 1, 30)),
                                  at=utc(2027, 1, 29, 21))
        report = fx.expiry_report(brent_book(), BRENT, as_of=utc(2027, 1, 29, 21))
        assert not report.complete and report.account("A1").remaining_long == 10
        assert report.account("A1").final_variation_status is fx.FinalVariationStatus.NOT_SUPPLIED

    def test_delivered_contracts_carry_obligations_and_an_invoice(self) -> None:
        ledger = fp.PositionLedger.with_accounts({"L": "net", "S": "net"})
        ledger = ledger.record_trade(trade(CORN, "T1", "L", "buy", 3, "450", utc(2027, 2, 1)))
        ledger = ledger.record_trade(trade(CORN, "T2", "S", "sell", 3, "450", utc(2027, 2, 1)))
        for account in ("L", "S"):  # assigned on first notice, while the contract still trades
            ledger = ledger.record_assignment(event_id=f"ASG-{account}", account_id=account, instrument=CORN,
                                              contracts=3, obligation_ids=[f"OBL-{account}"], price=D("455.25"),
                                              occurred_at=utc(2027, 2, 26))
        ledger = ledger.complete_expiry(CORN, at=utc(2027, 3, 13))
        price = final(CORN, "455.25", kind="physical_delivery", received=utc(2027, 2, 26))
        report = fx.expiry_report(ledger, CORN, as_of=utc(2027, 3, 13), final=price)
        long_ = report.account("L")
        assert long_.principal_outcome is fx.ExpiryOutcome.DELIVERED
        assert long_.part("delivered").obligation_ids == ("OBL-L",)
        (side, invoice), = long_.invoices
        assert side == "long" and invoice.amount == D(3) * 5000 * D("455.25") * D("0.01") == D("68287.50")
        assert report.account("S").invoices[0][0] == "short" and report.complete

    def test_exchange_for_related_closes_the_futures_leg_only(self) -> None:
        ledger = fp.PositionLedger.with_accounts({"A1": "net"})
        ledger = ledger.record_trade(trade(BRENT, "T1", "A1", "buy", 5, "70", utc(2027, 1, 20)))
        swap = InstrumentReference(instrument_id="SWAP-1", role="related_leg")
        ledger = ledger.append(fp.PositionEvent(
            event_id="EFR-1", kind="exchange_for_related", account_id="A1", instrument=BRENT,
            occurred_at=utc(2027, 1, 28), recorded_at=utc(2027, 1, 28), contracts=-5, price=D("70.30"), related=swap))
        report = fx.expiry_report(ledger.complete_expiry(BRENT, at=utc(2027, 1, 29, 21)), BRENT,
                                  as_of=utc(2027, 1, 29, 21))
        part = report.account("A1").part("exchanged_for_related")
        assert part.long_closed == 5 and part.related == (swap,) and report.complete

    def test_early_termination_needs_price_source_reason_and_authority(self) -> None:
        with pytest.raises(fu.FuturesValidationError, match="authorised_by"):
            fx.terminate_early(brent_book(), BRENT, price="69.5", at=utc(2027, 1, 28, 18), reason="emergency",
                               price_source="exchange notice", authorised_by="")
        with pytest.raises(fu.FuturesValidationError, match="not early"):
            fx.terminate_early(brent_book(), BRENT, price="69.5", at=utc(2027, 1, 30), reason="emergency",
                               price_source="exchange notice", authorised_by="Clearing")
        ledger = fx.terminate_early(brent_book(), BRENT, price="69.5", at=utc(2027, 1, 28, 18),
                                    reason="emergency delisting", price_source="exchange notice 12",
                                    authorised_by="Clearing house")
        report = fx.expiry_report(ledger, BRENT, as_of=utc(2027, 1, 28, 18))
        part = report.account("A2").part("terminated_early")
        assert part.short_closed == 10 and part.prices == (D("69.5"),) and report.complete


# -------------------------------------------------------------------------------------------- cascading


RULES = fc.DeliveryPeriodRules(rate=1, rate_unit="MW", interval="hour", quantity_unit="MWh",
                               timezone="Europe/Berlin")


def power(product_id, maturity_type, rules=RULES):
    return fc.delivery_period_product(
        product_id=product_id, specification=spec(f"POWER.{product_id}"),
        commodity=CommodityReference(commodity_id="POWER.DE"), market_reference=MARKET,
        economics=fu.ContractEconomics(contract_size=rules.rate, size_unit="MWh", currency="EUR",
                                       quotation_unit="EUR/MWh", tick_size=D("0.01")),
        settlement_terms=fu.FuturesSettlementTerms(final_settlement="cash",
                                                   final_price=fu.FinalPriceTerms(source="exchange_settlement")),
        rules=rules, maturity_type=maturity_type)


YEAR, QUARTER, MONTH = power("DEBY", "annual"), power("DEBQ", "quarterly"), power("DEBM", "monthly")
CAL27 = listed(YEAR, fu.FuturesMaturity(maturity_type="annual", start=date(2027, 1, 1), end=date(2027, 12, 31),
                                        contract_month=YearMonth(2027, 1), label="Cal-27"),
               LTD=date(2026, 12, 28), FSD=date(2026, 12, 28))
CASCADE = fx.CascadeRule(rule_id="DEB-YEAR", parent_product_id="DEBY", steps=(
    fx.CascadeStep(child_product=MONTH, unit="month", count=3),
    fx.CascadeStep(child_product=QUARTER, unit="month", span=3)))


def child_lifecycle(product, maturity):
    return lifecycle(str(product.product_id), f"{product.product_id}-{maturity.name}",
                     {"LTD": maturity.start - timedelta(days=1)})


class TestCascading:
    def test_year_becomes_three_months_and_three_quarters_preserving_hours(self) -> None:
        plan = fx.plan_cascade(CAL27, fx.CascadeMap(rules=(CASCADE,)), lifecycle_for=child_lifecycle)
        names = [c.instrument.maturity.name for c in plan.children]
        assert names == ["2027-01", "2027-02", "2027-03", "Q2-2027", "Q3-2027", "Q4-2027"]
        assert plan.parent_quantity == plan.children_quantity == D(8760)
        assert plan.parent_intervals == plan.children_intervals == 8760
        sizes = [c.instrument.economics.contract_size for c in plan.children]
        assert sizes[:3] == [D(744), D(672), D(743)]  # March loses the clock-change hour
        child = plan.children[0]
        assert child.parent.instrument_id == CAL27.instrument_id
        assert child.instrument.metadata.attributes["cascaded_from"] == str(CAL27.instrument_id)

    def test_holdings_move_at_the_final_price_with_no_profit_or_loss(self) -> None:
        ledger = fp.PositionLedger.with_accounts({"A1": "net", "G1": "gross"})
        ledger = ledger.record_trade(trade(CAL27, "T1", "A1", "buy", 5, "80.00", utc(2026, 11, 2)))
        ledger = ledger.record_trade(trade(CAL27, "T2", "G1", "sell", 2, "81.00", utc(2026, 11, 3)))
        ledger = ledger.record_trade(trade(CAL27, "T3", "G1", "buy", 1, "82.00", utc(2026, 11, 4)))
        plan = fx.plan_cascade(CAL27, CASCADE, lifecycle_for=child_lifecycle)
        price = final(CAL27, "84.37", received=utc(2026, 12, 28, 18))
        with pytest.raises(fu.FuturesValidationError, match="not confirmed as listed"):
            fx.apply_cascade(ledger, plan, price, at=utc(2026, 12, 28, 18))
        listed_plan = fx.plan_cascade(CAL27, CASCADE, listed=plan.child_instruments)
        assert not listed_plan.unlisted_children and len(plan.unlisted_children) == 6
        result = fx.apply_cascade(ledger, listed_plan, price, at=utc(2026, 12, 28, 18))
        plan = listed_plan
        assert all(t.profit_or_loss == 0 for t in result.transfers) and result.child_opening_price == D("84.37")
        moved = {(t.account_id, t.side): t.contracts for t in result.transfers}
        assert moved == {("A1", "long"): 5, ("G1", "long"): 1, ("G1", "short"): 2}
        after = result.ledger
        assert after.expiry_completed(CAL27.instrument_id) is not None
        assert after.open_holdings(CAL27, utc(2026, 12, 29)) == ()
        for child in plan.child_instruments:
            assert after.holding("A1", child, utc(2026, 12, 29)).net_contracts == 5
            gross = after.holding("G1", child, utc(2026, 12, 29))
            assert (gross.long_contracts, gross.short_contracts) == (1, 2)
        opened = after.event(f"CASC:{plan.children[3].instrument.instrument_id}:A1:long")
        assert opened.related.instrument_id == CAL27.instrument_id and opened.price == D("84.37")
        report = fx.expiry_report(after, CAL27, as_of=utc(2026, 12, 29))
        assert report.account("A1").principal_outcome is fx.ExpiryOutcome.CASCADED and report.complete
        with pytest.raises(fu.InvalidFuturesPriceError, match="estimate"):
            fx.apply_cascade(ledger, plan, final(CAL27, "84", status="estimate", received=utc(2026, 12, 28, 18)),
                             at=utc(2026, 12, 28, 18), allow_unlisted=True)

    def test_the_map_is_configuration_and_must_tile_the_period(self) -> None:
        gap = fx.CascadeRule(rule_id="GAP", parent_product_id="DEBY", steps=(
            fx.CascadeStep(child_product=MONTH, unit="month", count=3),
            fx.CascadeStep(child_product=QUARTER, unit="month", span=3, count=2)))
        with pytest.raises(fu.InvalidFuturesContractError, match="uncovered"):
            fx.plan_cascade(CAL27, gap, lifecycle_for=child_lifecycle)
        months_only = fx.CascadeRule(rule_id="M12", parent_product_id="DEBY", version=2,
                                     effective_from=date(2026, 6, 1),
                                     steps=(fx.CascadeStep(child_product=MONTH, unit="month"),))
        chosen = fx.CascadeMap(rules=(CASCADE, months_only)).rule_for(CAL27)
        assert chosen is months_only
        assert len(fx.plan_cascade(CAL27, chosen, lifecycle_for=child_lifecycle).children) == 12
        with pytest.raises(fu.FuturesValidationError, match="cannot create"):
            fx.CascadeStep(child_product=QUARTER, unit="month", span=1)
        other_rate = power("DEBM2", "monthly", fc.DeliveryPeriodRules(
            rate=2, rate_unit="MW", interval="hour", quantity_unit="MWh", timezone="Europe/Berlin"))
        bad = fx.CascadeRule(rule_id="RATE", parent_product_id="DEBY",
                             steps=(fx.CascadeStep(child_product=other_rate, unit="month"),))
        with pytest.raises(fu.InvalidFuturesContractError, match="different rate"):
            fx.plan_cascade(CAL27, bad, lifecycle_for=child_lifecycle)
        with pytest.raises(fu.FuturesValidationError, match="not listed"):
            fx.plan_cascade(CAL27, CASCADE)
