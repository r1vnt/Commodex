"""Futures positions: append-only ledger, holdings, offsets, lots, transfers, expiry and position limits."""

from __future__ import annotations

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
from commodex.instruments.cashflows.margin.variation_margin import (
    calculate_variation_margin,
)
from commodex.instruments.futures import contracts as fc
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import trading as ft
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference

T0 = datetime(2027, 1, 5, 15, tzinfo=UTC)


def lifecycle(product, maturity):
    ltd = maturity.start - timedelta(days=10)
    contract = f"{product}-{maturity.name}"
    events = tuple(
        ContractEvent(contract_id=contract, event_type=kind, occurrence_index=0, value=value,
                      applicability=EventApplicability.REQUIRED, status=EventResolutionStatus.CONFIRMED,
                      rule_id=f"rule.{kind.value}", rule_version="1")
        for kind, value in ((ContractEventType.LTD, ltd), (ContractEventType.FND, ltd - timedelta(days=5))))
    return ContractLifecycle(
        contract=ContractReference(contract_id=contract, product_id=product, tenor=YearMonth(2027, 3)),
        definition_version="1", events=events, windows=(), settlement_method=SettlementMethod.PHYSICAL, as_of=None,
        recorded_as_of=None, registry_hash="synthetic", completeness=LifecycleCompleteness.COMPLETE)


def econ(size=1000):
    return fu.ContractEconomics(contract_size=size, size_unit="bbl", currency="USD", quotation_unit="USD/bbl",
                                tick_size=D("0.01"))


def physical(product_id, size=1000):
    return fc.physical_product(
        product_id=product_id, specification=SpecificationReference(specification_id=f"SYNTHETIC.{product_id}"),
        commodity=CommodityReference(commodity_id="WTI"),
        market_reference=MarketReference(market_id="SYNTHETIC.NYMEX", market_type="exchange"),
        economics=econ(size),
        delivery_terms=fu.FuturesDeliveryTerms(delivery_style="single_window",
                                               locations=(LocationReference(location_id="SYNTHETIC.CUSHING"),)),
        assignment_method="pro_rata")


CL, QM = physical("CL"), physical("QM", 500)
CASH = fc.cash_settled_product(
    product_id="BZ", specification=SpecificationReference(specification_id="SYNTHETIC.BZ"),
    commodity=CommodityReference(commodity_id="BRENT"),
    market_reference=MarketReference(market_id="SYNTHETIC.ICE", market_type="exchange"), economics=econ())


def contract(product, month=3):
    maturity = fu.FuturesMaturity.monthly(2027, month)
    return product.create_instrument(maturity=maturity, lifecycle=lifecycle(str(product.product_id), maturity))


WTI = contract(CL)


def trade(tid, side, contracts, price, minutes=0, account="A1", instrument=WTI):
    return fu.FuturesTrade(trade_id=tid, instrument=instrument, account_id=account, side=side, contracts=contracts,
                           price=D(price), executed_at=T0 + timedelta(minutes=minutes))


def ledger(**accounts):
    return fp.PositionLedger.with_accounts(accounts or {"A1": "net"})


class TestLedger:
    def test_holding_is_recalculated_and_busts_and_corrections_keep_history(self) -> None:
        book = ledger().record_trade(trade("T1", "buy", 5, "70.00")).record_trade(trade("T2", "sell", 2, "70.50", 5))
        assert book.holding("A1", WTI, T0 + timedelta(hours=1)).net_contracts == 3
        later = T0 + timedelta(hours=2)
        book = book.correct("T2", trade("T2", "sell", 4, "70.50", 5), reversal_id="R1", recorded_at=later)
        book = book.bust("T1", reversal_id="R2", recorded_at=later + timedelta(minutes=1))
        holding = book.holding("A1", WTI, later + timedelta(hours=1))
        assert (holding.long_contracts, holding.short_contracts) == (0, 4)
        assert len(book.history("A1")) == 5  # originals, reversals and the replacement all kept
        # What was known before the correction is still answerable.
        assert book.holding("A1", WTI, later + timedelta(hours=1), known_at=T0 + timedelta(hours=1)).net_contracts == 3
        with pytest.raises(fu.FuturesValidationError, match="already reversed"):
            book.bust("T1", reversal_id="R3", recorded_at=later + timedelta(hours=3))

    def test_gross_account_holds_both_sides_until_offset(self) -> None:
        book = ledger(G="gross").record_trade(trade("T1", "buy", 3, "70.00", account="G"))
        book = book.record_trade(trade("T2", "sell", 2, "70.40", 1, account="G"))
        at = T0 + timedelta(hours=1)
        assert (book.holding("G", WTI, at).long_contracts, book.holding("G", WTI, at).short_contracts) == (3, 2)
        book = fp.record_offset(book, offset_id="O1", account_id="G", instrument=WTI, contracts=2, occurred_at=at)
        holding = book.holding("G", WTI, at)
        assert (holding.long_contracts, holding.short_contracts) == (1, 0)
        with pytest.raises(fu.FuturesHoldingError, match="net account"):
            fp.record_offset(ledger().record_trade(trade("T9", "buy", 1, "70")), offset_id="O2", account_id="A1",
                             instrument=WTI, contracts=1, occurred_at=at)
        with pytest.raises(fu.FuturesHoldingError, match="closes more"):
            book.record_trade(trade("T3", "sell", 2, "70.00", 90, account="G"), effect="close")

    def test_transfers_give_ups_efr_and_option_exercise(self) -> None:
        book = ledger(A1="net", A2="net").record_trade(trade("T1", "buy", 4, "70.00"))
        at = T0 + timedelta(hours=1)
        book = fp.record_transfer(book, fp.PositionTransfer(transfer_id="X1", instrument=WTI, from_account="A1",
                                                            to_account="A2", contracts=3, price=D("70.20"),
                                                            occurred_at=at))
        assert book.holding("A1", WTI, at).net_contracts == 1 and book.holding("A2", WTI, at).net_contracts == 3
        assert book.event("X1:in").price == D("70.20")
        with pytest.raises(fu.FuturesHoldingError, match="cannot be transferred"):
            fp.record_transfer(book, fp.PositionTransfer(transfer_id="X2", instrument=WTI, from_account="A1",
                                                         to_account="A2", contracts=2, price=D(70), occurred_at=at))
        broker = PartyReference(party_id="EXEC")
        give_up = ft.GiveUp(give_up_id="G1", trade=trade("T5", "sell", 2, "70.10", 2, account="A2"),
                            executing_broker=broker, clearing_broker=PartyReference(party_id="CLR"),
                            target_account="A1", requested_at=T0 + timedelta(minutes=3)).accept(at)
        move = fp.transfer_from_give_up(give_up, as_of=at)
        assert (move.from_account, move.to_account, move.contracts) == ("A2", "A1", -2)

        efr = ft.ExchangeForRelated(
            efr_id="E1", mechanism="exchange_for_physical", futures_trade=trade("T6", "sell", 1, "70.30", 10),
            related=ft.RelatedLeg(leg_type="physical", reference=InstrumentReference(instrument_id="PHYS-1"),
                                  commodity=CommodityReference(commodity_id="WTI"), side="buy", quantity=D(1000),
                                  unit="bbl"),
            agreed_at=T0 + timedelta(minutes=10))
        book = book.record_efr(efr)
        assert book.event("E1").related.instrument_id == "PHYS-1"
        option = InstrumentReference(instrument_id="CL-C-75")
        book = book.record_exercise(event_id="X-OPT", account_id="A1", instrument=WTI, contracts=2, strike=D(75),
                                    option=option, occurred_at=at + timedelta(minutes=1))
        assert book.event("X-OPT").price == D(75) and book.holding("A1", WTI, at + timedelta(hours=1)).net_contracts == 2


class TestExpiry:
    def test_deliverable_contracts_leave_by_assignment_before_expiry_completes(self) -> None:
        book = ledger(A1="net", A2="net").record_trade(trade("T1", "buy", 3, "70.00"))
        book = book.record_trade(trade("T2", "sell", 3, "70.00", account="A2"))
        after = datetime(2027, 2, 25, tzinfo=UTC)
        assert book.holding("A1", WTI, after).status is fu.HoldingStatus.IN_DELIVERY
        with pytest.raises(fu.FuturesHoldingError, match="open holdings"):
            book.complete_expiry(WTI, at=after)
        for account in ("A1", "A2"):
            book = book.record_assignment(event_id=f"ASN-{account}", account_id=account, instrument=WTI, contracts=3,
                                          obligation_ids=(f"DEL-{account}",), price=D("71.00"), occurred_at=after)
        assert book.event("ASN-A1").obligation_ids == ("DEL-A1",)
        book = book.complete_expiry(WTI, at=after + timedelta(hours=1))
        assert book.holding("A1", WTI, after + timedelta(hours=2)).status is fu.HoldingStatus.EXPIRED
        with pytest.raises(fu.FuturesHoldingError, match="completed"):
            book.record_exercise(event_id="LATE", account_id="A1", instrument=WTI, contracts=1, strike=D(70),
                                 option=InstrumentReference(instrument_id="OPT"), occurred_at=after)

    def test_cash_expiry_closes_both_sides_of_a_gross_account(self) -> None:
        brent = contract(CASH)
        book = ledger(G="gross").record_trade(trade("T1", "buy", 2, "80", account="G", instrument=brent))
        book = book.record_trade(trade("T2", "sell", 1, "81", 1, account="G", instrument=brent))
        expiry = datetime(2027, 2, 20, tzinfo=UTC)
        with pytest.raises(fu.FuturesValidationError, match="settles physically"):
            book.process_cash_expiry(WTI, price=D(70), at=expiry)
        book = book.process_cash_expiry(brent, price=D("82.50"), at=expiry).complete_expiry(brent, at=expiry)
        holding = book.holding("G", brent, expiry)
        assert holding.status is fu.HoldingStatus.EXPIRED and holding.expired_contracts == 1
        assert (holding.long_contracts, holding.short_contracts) == (0, 0)


class TestLotsAndVariation:
    def book(self):
        book = ledger().record_trade(trade("B1", "buy", 2, "70.00"))
        day2 = T0 + timedelta(days=1)
        book = book.record_trade(fu.FuturesTrade(trade_id="B2", instrument=WTI, account_id="A1", side="buy",
                                                 contracts=1, price=D("71.00"), executed_at=day2))
        return book.record_trade(fu.FuturesTrade(trade_id="S1", instrument=WTI, account_id="A1", side="sell",
                                                 contracts=1, price=D("71.20"), executed_at=day2 + timedelta(minutes=5)))

    def engine(self, book, start, end, prev, settle):
        inputs = fp.variation_inputs(book, "A1", WTI, period_start=start, period_end=end)
        econ_ = WTI.economics
        return calculate_variation_margin(
            cashflow_id=f"VM-{end.date()}", instrument_id=WTI.instrument_id, currency="USD",
            holder=PartyReference(party_id="A1"), counterparty_or_clearing_house=PartyReference(party_id="CCP"),
            settlement_date=end.date(), payment_date=None, opening_position=inputs.opening_position,
            previous_settlement_price=econ_.settlement_price(prev) if prev is not None else None,
            current_settlement_price=econ_.settlement_price(settle), contract_multiplier=inputs.multiplier,
            trades=inputs.trades)

    def test_lot_methods_change_the_split_but_not_variation_or_total_profit(self) -> None:
        book = self.book()
        close1, close2 = datetime(2027, 1, 5, 23, tzinfo=UTC), datetime(2027, 1, 6, 23, tzinfo=UTC)
        paid = (self.engine(book, T0 - timedelta(hours=1), close1, None, "70.50"),
                self.engine(book, close1, close2, "70.50", "71.50"))
        assert [p.total_signed_variation for p in paid] == [D(1000), D(2200)]
        summaries = {m: fp.summarise_holding(book, "A1", WTI, close2, mark_price=D("71.50"), variation=paid,
                                             lot_method=m,
                                             specified={"S1": {"B2": 1}} if m == "specified" else None)
                     for m in ("fifo", "lifo", "average", "specified")}
        assert {s.settled_variation for s in summaries.values()} == {D(3200)}
        assert {s.profit_since_entry for s in summaries.values()} == {D(3200)}
        assert summaries["fifo"].realised_profit == D(1200)  # closes a 70.00 lot at 71.20
        assert summaries["lifo"].realised_profit == D(200)  # closes the 71.00 lot
        assert summaries["specified"].realised_profit == D(200)
        assert summaries["fifo"].unrealised_profit + summaries["fifo"].realised_profit == D(3200)
        assert fp.LotReport.affects_variation is False
        # A mark above the last settlement is profit since entry, not settled variation.
        ahead = fp.summarise_holding(book, "A1", WTI, close2, mark_price=D("72.00"), variation=paid)
        assert ahead.settled_variation == D(3200) and ahead.unsettled_difference == D(1000)

    def test_specified_matching_requires_complete_instructions(self) -> None:
        with pytest.raises(fu.FuturesHoldingError, match="instruction"):
            fp.match_lots(self.book(), "A1", WTI, T0 + timedelta(days=2), method="specified")


class TestLimits:
    def holdings(self, on):
        book = ledger(A1="net", A2="net", A3="net")
        book = book.record_trade(trade("T1", "buy", 60, "70", account="A1"))
        book = book.record_trade(trade("T2", "buy", 50, "70", account="A2"))
        book = book.record_trade(trade("T3", "sell", 40, "70", account="A3", instrument=contract(CL, 4)))
        book = book.record_trade(trade("T4", "buy", 30, "70", account="A1", instrument=contract(QM)))
        at = datetime.combine(on, datetime.min.time(), UTC)
        return [book.holding(a, i, at) for a, i in (("A1", WTI), ("A2", WTI), ("A3", contract(CL, 4)),
                                                     ("A1", contract(QM)))]

    def test_scopes_aggregation_step_downs_exemptions_and_versions(self) -> None:
        on = date(2027, 2, 10)  # WTI March: last trade 2027-02-19
        holdings = self.holdings(on)
        members = (fp.AggregationMember(product_id="CL"), fp.AggregationMember(product_id="QM", ratio=D("0.5")))
        levels = (
            fp.PositionLimitLevel(rule_id="R-SPOT", rule_version="2027.1", scope="spot_month", members=members,
                                  limit=D(100), step_downs=(fp.StepDown(days_before_last_trade=3, limit=D(50)),)),
            fp.PositionLimitLevel(rule_id="R-SINGLE", rule_version="2027.1", scope="single_month", members=members,
                                  limit=D(70), accountability_level=D(50)),
            fp.PositionLimitLevel(rule_id="R-ALL", rule_version="2027.1", scope="all_months", members=members,
                                  limit=D(200)),
        )
        report = fp.evaluate_limits(holdings, levels, on=on,
                                    groups=(fp.AggregationGroup(group_id="GRP", accounts=("A1", "A2")),),
                                    exemptions=(fp.LimitExemption(exemption_id="EX1", owner="GRP", rule_id="R-SPOT",
                                                                  additional=D(10)),))
        spot = report.for_rule("R-SPOT")
        # Group GRP: 60 + 50 CL + 30 QM at 0.5 = 125 standard contracts against 100 + 10 exempt.
        assert [(r.owner, r.position, r.limit, r.headroom, r.breached) for r in spot] == \
            [("GRP", D(125), D(110), D(-15), True)]
        single = {(r.owner, r.maturity): r for r in report.for_rule("R-SINGLE")}
        assert single[("A3", "2027-04")].position == D(40) and not single[("A3", "2027-04")].above_accountability
        assert single[("GRP", "2027-03")].breached
        assert [(r.owner, r.position, r.breached) for r in report.for_rule("R-ALL")] == \
            [("A3", D(40), False), ("GRP", D(125), False)]
        stepped = fp.evaluate_limits(self.holdings(date(2027, 2, 17)), levels[:1], on=date(2027, 2, 17))
        assert {r.limit for r in stepped.results} == {D(50)}
        # A2 alone, without the caller's grouping, is evaluated on its own.
        alone = {r.owner: r for r in fp.evaluate_limits(holdings, levels[1:2], on=on).results}
        assert alone["A2"].position == D(50) and not alone["A2"].breached

    def test_two_versions_in_force_need_a_pin(self) -> None:
        on = date(2027, 2, 10)
        levels = tuple(fp.PositionLimitLevel(rule_id="R", rule_version=v, scope="single_month", members=("CL",),
                                             limit=D(limit)) for v, limit in (("1", 100), ("2", 40)))
        with pytest.raises(fu.FuturesValidationError, match="state which version"):
            fp.evaluate_limits(self.holdings(on), levels, on=on)
        pinned = fp.evaluate_limits(self.holdings(on), levels, on=on, rule_versions={"R": "2"})
        assert {r.rule_version for r in pinned.results} == {"2"} and pinned.breaches


class TestInstitutionalControls:
    def test_expiry_can_be_reopened_with_authority_and_must_close_again(self) -> None:
        brent = contract(CASH)
        book = ledger().record_trade(trade("T1", "buy", 2, "80", instrument=brent))
        expiry = datetime(2027, 2, 20, tzinfo=UTC)
        book = book.process_cash_expiry(brent, price=D(82), at=expiry).complete_expiry(brent, at=expiry)
        with pytest.raises(fu.FuturesValidationError, match="reason"):
            book.reopen_expiry(brent, at=expiry + timedelta(days=1), reason="", authorised_by="ops")
        reopened = book.reopen_expiry(brent, at=expiry + timedelta(days=1), reason="late bust of T1",
                                      authorised_by="clearing ops")
        # Busting T1 alone would leave the expiry event closing contracts that no longer exist: refused.
        with pytest.raises(fu.FuturesHoldingError, match="only closes"):
            reopened.bust("T1", reversal_id="R1", recorded_at=expiry + timedelta(days=1, hours=1))
        late = expiry + timedelta(days=1)
        fixed = reopened.append(
            fp.PositionEvent(event_id="R1", kind="reversal", account_id="A1", instrument=brent, occurred_at=late,
                             recorded_at=late, reverses=f"EXP:{brent.instrument_id}:A1:L"),
            fp.PositionEvent(event_id="R2", kind="reversal", account_id="A1", instrument=brent, occurred_at=late,
                             recorded_at=late, reverses="T1"))
        done = fixed.complete_expiry(brent, at=expiry + timedelta(days=1, hours=2))
        assert [type(r).__name__ for r in done.expiry_history(brent.instrument_id)] == \
            ["ExpiryCompletion", "ExpiryReopening", "ExpiryCompletion"]
        assert done.holding("A1", brent, expiry + timedelta(days=2)).net_contracts == 0

    def test_step_downs_count_business_days_by_default(self) -> None:
        holdings = TestLimits().holdings(date(2027, 2, 13))
        def level(basis):
            return fp.PositionLimitLevel(rule_id="R", rule_version="1", scope="single_month", members=("CL",),
                                         limit=D(500), step_downs=(fp.StepDown(days_before_last_trade=5, limit=D(10),
                                                                               basis=basis),))
        # Last trade Fri 2027-02-19: five business days back is Fri 12th, five calendar days is Sun 14th.
        business = fp.evaluate_limits(holdings, [level("business")], on=date(2027, 2, 13))
        calendar = fp.evaluate_limits(holdings, [level("calendar")], on=date(2027, 2, 13))
        assert {r.limit for r in business.results if r.maturity == "2027-03"} == {D(10)}
        assert {r.limit for r in calendar.results if r.maturity == "2027-03"} == {D(500)}

    def test_timing_follows_the_reference_product_and_flags_a_fallback(self) -> None:
        on = date(2027, 2, 10)
        book = ledger(A9="net").record_trade(trade("Q1", "buy", 4, "70", account="A9", instrument=contract(QM)))
        holdings = [book.holding("A9", contract(QM), datetime(2027, 2, 10, tzinfo=UTC))]
        level = fp.PositionLimitLevel(rule_id="R", rule_version="1", scope="single_month",
                                      members=("CL", fp.AggregationMember(product_id="QM", ratio=D("0.5"))),
                                      limit=D(10))
        (fallback,) = fp.evaluate_limits(holdings, [level], on=on).results
        assert fallback.timing_fallback and fallback.timing_from == "QM-2027-03" and fallback.position == D(2)
        (timed,) = fp.evaluate_limits(holdings, [level], on=on, reference_instruments=[WTI]).results
        assert not timed.timing_fallback and timed.timing_from == str(WTI.instrument_id)

    def test_average_lots_release_cost_to_the_cent_and_reconcile_exactly(self) -> None:
        book = ledger().record_trade(trade("B1", "buy", 1, "70.00")).record_trade(trade("B2", "buy", 2, "70.01", 1))
        book = book.record_trade(trade("S1", "sell", 1, "70.50", 2))
        at = T0 + timedelta(hours=1)
        summary = fp.summarise_holding(book, "A1", WTI, at, mark_price=D("70.40"), lot_method="average")
        (match,) = summary.lots.matches
        assert match.cost_released == D("70006.67")  # 210,020 / 3, to the cent
        assert summary.lots.open_lots[0].cost == D("140013.33")
        assert summary.realised_profit + summary.unrealised_profit == summary.profit_since_entry
