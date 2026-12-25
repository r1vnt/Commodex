"""Section 18: the futures resolution engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from commodex.instruments import futures as fu
from commodex.instruments.futures import delivery as fd
from commodex.instruments.futures import expiry as fx
from commodex.instruments.futures import margin as fm
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import settlement as fs
from commodex.instruments.futures.enums import HoldingStatus, ListingStatus
from commodex.instruments.futures.exposure import ExposureKind
from commodex.instruments.futures.resolution import (
    ClearingStatement,
    FuturesResolutionEngine,
    FuturesResolutionInputs,
    ResolutionStep,
    resolve_accounts,
    resolve_future,
)
from commodex.instruments.futures.results.diagnostics import ComponentStatus

from .test_expiry import BRENT, CCP, CORN, HOLDER, final, session, settle, trade, utc


def ctx(when, **kw):
    return fu.FuturesContext(as_of=when, **kw)


def brent_ledger():
    ledger = fp.PositionLedger.with_accounts({"A1": "net"})
    return ledger.record_trade(trade(BRENT, "T1", "A1", "buy", 10, "70.00", utc(2027, 1, 27, 15)))


PRICES = fs.SettlementPriceBook.of([settle(27, "70.50"), settle(28, "69.80"), settle(29, "71.20")])


def holding_inputs(ledger=None, prices=PRICES, **kw):
    return FuturesResolutionInputs(account_id="A1", holder=HOLDER, clearing_house=CCP,
                                   ledger=ledger or brent_ledger(), prices=prices,
                                   sessions=[session(27), session(28), session(29, True)], **kw)


class TestNoHolding:
    def test_unheld_contract_still_has_dates_status_and_required_prices(self) -> None:
        result = resolve_future(BRENT, ctx(utc(2027, 1, 28, 21)), FuturesResolutionInputs(prices=PRICES))
        assert result.listing_status is ListingStatus.TRADING and result.holding is None
        assert result.holding_status is None or result.holding_status is HoldingStatus.FLAT
        assert result.settlement.latest_price.price == D("69.80")  # the 29th's price isn't published yet
        assert result.components["holding"] is ComponentStatus.NOT_APPLICABLE
        assert result.components["contract"] is ComponentStatus.RESOLVED
        assert {e.event_type.value for e in result.lifecycle_events} == {"FTD"}  # LTD/FSD not reached
        names = {r.requirement_id.rsplit(":", 1)[-1] for r in result.unresolved_requirements}
        assert "final_price" in names and "daily_settlement" not in names
        assert result.cashflows == () and result.exposures == ()

    def test_no_price_while_trading_is_unresolved_and_fail_policy_raises(self) -> None:
        result = resolve_future(BRENT, ctx(utc(2027, 1, 28, 21)))
        assert result.components["settlement"] is ComponentStatus.UNRESOLVED and not result.is_resolved
        assert [d.code for d in result.unresolved_diagnostics] == ["no_price"]
        with pytest.raises(fu.FuturesResolutionError, match="settlement"):
            resolve_future(BRENT, ctx(utc(2027, 1, 28, 21), missing_data_policy="fail"))


class TestHolding:
    def test_chain_cashflows_and_position_exposure(self) -> None:
        result = resolve_future(BRENT, ctx(utc(2027, 1, 28, 22)), holding_inputs())
        assert result.holding.net_contracts == 10 and result.components["settlement"] is ComponentStatus.RESOLVED
        assert result.settlement.variation_paid == D(5000) - D(7000)
        assert [cf.signed_amount for cf in result.cashflows] == [D(5000), D(-7000)]
        (exposure,) = result.exposures
        assert exposure.kind is ExposureKind.POSITION and exposure.quantity == D(10000)
        assert result.expiry is None and result.delivery is None  # still trading; cash contract

    def test_effective_time_before_the_cutoff_uses_later_knowledge_for_earlier_days(self) -> None:
        late = settle(27, "70.50")
        prices = fs.SettlementPriceBook.of([late, late.revise(D("70.60"), published_at=utc(2027, 1, 30),
                                                        received_at=utc(2027, 1, 30), reason="revision"),
                                            settle(28, "69.80")])
        inputs = holding_inputs(prices=prices)
        before = resolve_future(BRENT, ctx(utc(2027, 1, 28, 22)), inputs)
        after = resolve_future(BRENT, ctx(utc(2027, 1, 31), effective_at=utc(2027, 1, 28, 22)), inputs)
        assert before.as_of == before.known_at and after.as_of < after.known_at
        assert after.settlement.chain.corrections and not before.settlement.chain.corrections
        assert after.settlement.variation_paid == before.settlement.variation_paid  # correction nets out

    def test_margin_call_is_evaluated_from_supplied_records(self) -> None:
        t0 = utc(2027, 1, 28, 9)
        account = fm.MarginAccount(account_id="A1", currency="USD", entries=(fm.MarginEntry(
            entry_id="D1", kind="deposit", amount=D(5100), effective_at=t0, recorded_at=t0),))
        book = fm.MarginRequirementBook.of([fm.MarginRequirement(
            requirement_id="R1", account_id="A1", currency="USD", initial=D(6000), maintenance=D(5500),
            effective_at=t0, received_at=t0, source="SYNTHETIC.CCP", version=1, model_reference="supplied")])
        result = resolve_future(BRENT, ctx(t0 + timedelta(hours=2)),
                                holding_inputs(margin_account=account, margin_requirements=book))
        assert result.margin.call_amount == D(900) and result.components["margin"] is ComponentStatus.RESOLVED
        assert "call_due" in {d.code for d in result.diagnostics}
        bare = resolve_future(BRENT, ctx(t0 + timedelta(hours=2)), holding_inputs(margin_account=account))
        assert bare.components["margin"] is ComponentStatus.PARTIAL and bare.margin.call_amount is None


class TestExpiryAndDelivery:
    def test_cash_expiry_closes_the_holding(self) -> None:
        price = final(BRENT, "71.20")
        ledger = fx.settle_cash_expiry(brent_ledger(), BRENT, price, at=utc(2027, 1, 29, 19, 30),
                                       recorded_at=utc(2027, 1, 29, 20, 30))
        result = resolve_future(BRENT, ctx(utc(2027, 2, 2)), holding_inputs(ledger, final_price=price))
        assert result.listing_status is ListingStatus.EXPIRED
        assert result.expiry.principal_outcome is fx.ExpiryOutcome.CASH_SETTLED and result.expiry.is_flat
        assert result.holding.net_contracts == 0 and result.exposures == ()
        assert result.settlement.variation_paid == D(12000)
        assert not any(r.requirement_id.endswith("final_price") for r in result.unresolved_requirements)

    def test_unsettled_expiry_is_unresolved(self) -> None:
        result = resolve_future(BRENT, ctx(utc(2027, 2, 2)), holding_inputs())
        assert result.components["expiry"] is ComponentStatus.UNRESOLVED
        assert "not_flat" in {d.code for d in result.unresolved_diagnostics}

    def test_delivery_obligation_outlives_a_zero_holding(self) -> None:
        ledger = fp.PositionLedger.with_accounts({"L1": "net", "S": "net"})
        ledger = ledger.record_trade(trade(CORN, "T1", "L1", "buy", 2, "450", utc(2027, 2, 1)))
        ledger = ledger.record_trade(trade(CORN, "T2", "S", "sell", 2, "450", utc(2027, 2, 1)))
        candidate = fd.DeliveryCandidate(quantity=D(10000), unit="bu", grade="No.2", location="SYNTHETIC.ILLINOIS",
                                         delivery_day=date(2027, 3, 3))
        book = fd.TenderBook(instrument=CORN).submit(fd.DeliveryTender(
            tender_id="N1", instrument=CORN, account_id="S", contracts=2, submitted_at=utc(2027, 2, 26),
            candidate=candidate), ledger)
        assignment = fd.Assignment(assignment_id="A1", tender_id="N1", long_account="L1", contracts=2,
                                   assigned_at=utc(2027, 2, 26, 20))
        applied = fd.apply_assignments(ledger, book, [assignment], price="455.25")
        case = fd.DeliveryCase(instrument=CORN, tender=applied.book.tender("N1"), assignment=assignment)
        inputs = FuturesResolutionInputs(account_id="L1", ledger=applied.ledger, delivery_cases=[case])
        result = resolve_future(CORN, ctx(utc(2027, 2, 27)), inputs)
        assert result.holding.net_contracts == 0
        assert result.delivery is not None and len(result.obligations) == 1
        (exposure,) = result.exposures
        assert exposure.kind is ExposureKind.DELIVERY_OBLIGATION and exposure.quantity == D(10000)
        assert any(r.requirement_id.endswith("delivery_record") for r in result.unresolved_requirements)

    def test_cash_contract_has_no_delivery_step(self) -> None:
        result = resolve_future(BRENT, ctx(utc(2027, 1, 28, 22)), holding_inputs())
        assert result.components["delivery"] is ComponentStatus.NOT_APPLICABLE


class TestEngine:
    def test_steps_are_ordered_and_replaceable(self) -> None:
        engine = FuturesResolutionEngine()
        assert engine.step_names == ("contract", "holding", "settlement", "margin", "expiry", "delivery", "limits",
                                     "reconciliation", "outputs")
        seen = []
        extra = engine.with_step(ResolutionStep("audit", lambda s: seen.append(s.contract.listing_status),
                                                ("contract",)))
        extra.resolve(BRENT, ctx(utc(2027, 1, 28, 21)), FuturesResolutionInputs(prices=PRICES))
        assert seen == [ListingStatus.TRADING]

    def test_cycles_and_unknown_dependencies_are_refused(self) -> None:
        with pytest.raises(fu.FuturesValidationError, match="cycle"):
            FuturesResolutionEngine([ResolutionStep("a", lambda s: None, ("b",)),
                                     ResolutionStep("b", lambda s: None, ("a",))])
        with pytest.raises(fu.FuturesValidationError, match="unknown"):
            FuturesResolutionEngine([ResolutionStep("a", lambda s: None, ("z",))])

    def test_only_futures_contracts_resolve(self) -> None:
        with pytest.raises(fu.FuturesValidationError, match="expected a futures contract"):
            resolve_future(object(), ctx(utc(2027, 1, 28)))


# ------------------------------------------------------------------------------- context and providers


@dataclass
class Providers:
    """One object playing several providers, answering only with what was received by the cutoff."""

    ledger: object
    prices: object
    final: object = None
    levels: tuple = ()

    def settlement_prices(self, instrument_id, *, known_at):
        return fs.SettlementPriceBook.of([p for p in self.prices.prices if p.received_at <= known_at])

    def final_price(self, instrument_id, *, known_at):
        return self.final if self.final is not None and self.final.received_at <= known_at else None

    def position_ledger(self, instrument_id, *, known_at):
        return self.ledger

    def statements(self, account_id, instrument_id, *, known_at):
        return []

    def limit_levels(self, product_id, *, on, known_at):
        return self.levels

    def exemptions(self, account_id, *, on, known_at):
        return ()


class TestContextAndProtocols:
    def test_context_extends_the_shared_resolution_context(self) -> None:
        from commodex.instruments.base.context import InstrumentResolutionContext

        context = ctx(utc(2027, 1, 28, 22), effective_at=utc(2027, 1, 28, 12))
        assert isinstance(context, InstrumentResolutionContext)
        assert context.cutoff == utc(2027, 1, 28, 22) and context.effective_date == date(2027, 1, 28)
        assert context.is_known_at_cutoff(published_at=utc(2027, 1, 28, 21))
        with pytest.raises(fu.FuturesValidationError, match="must satisfy SettlementPriceProvider"):
            ctx(utc(2027, 1, 28), settlement_price_provider=object())
        with pytest.raises(fu.FuturesValidationError, match="knowledge cutoff"):
            fu.FuturesContext()
        calendar = object()
        with pytest.raises(fu.FuturesValidationError, match="different providers"):
            ctx(utc(2027, 1, 28), calendar_provider=calendar, calendar_resolver=object())

    def test_protocols_are_structural(self) -> None:
        assert isinstance(BRENT, fu.FuturesInstrumentProtocol)
        assert isinstance(FuturesResolutionEngine(), fu.FuturesResolver)
        provider = Providers(ledger=brent_ledger(), prices=PRICES)
        assert isinstance(provider, fu.SettlementPriceProvider) and isinstance(provider, fu.FuturesTradeProvider)
        assert not isinstance(provider, fu.DeliveryAssignmentProvider)

    def test_providers_fill_what_inputs_leave_out_and_respect_the_cutoff(self) -> None:
        provider = Providers(ledger=brent_ledger(), prices=PRICES)
        context = ctx(utc(2027, 1, 28, 22), settlement_price_provider=provider, trade_provider=provider)
        inputs = FuturesResolutionInputs(account_id="A1", holder=HOLDER, clearing_house=CCP,
                                         sessions=[session(27), session(28), session(29, True)])
        direct = resolve_future(BRENT, ctx(utc(2027, 1, 28, 22)), holding_inputs())
        via = resolve_future(BRENT, context, inputs)
        assert via.settlement.variation_paid == direct.settlement.variation_paid == D(-2000)
        assert via.holding.net_contracts == 10
        own = fs.SettlementPriceBook.of([settle(27, "71.00"), settle(28, "71.00")])
        preferred = resolve_future(BRENT, context, holding_inputs(prices=own))
        assert preferred.settlement.variation_paid == D(10000)  # supplied records win over the provider


class TestAccountsReconciliationAndLimits:
    def book(self):
        ledger = fp.PositionLedger.with_accounts({"A1": "net", "A2": "net"})
        ledger = ledger.record_trade(trade(BRENT, "T1", "A1", "buy", 10, "70.00", utc(2027, 1, 27, 15)))
        return ledger.record_trade(trade(BRENT, "T2", "A2", "sell", 4, "70.00", utc(2027, 1, 27, 15)))

    def test_every_account_resolves_separately(self) -> None:
        inputs = FuturesResolutionInputs(clearing_house=CCP, ledger=self.book(), prices=PRICES,
                                         sessions=[session(27), session(28)])
        results = resolve_accounts(BRENT, ctx(utc(2027, 1, 28, 22)), inputs)
        assert list(results) == ["A1", "A2"]
        assert results["A1"].settlement.variation_paid == D(-2000)
        assert results["A2"].settlement.variation_paid == D(800)
        assert results["A2"].cashflows[0].metadata.attributes  # the holder is named after the account
        with pytest.raises(fu.FuturesValidationError, match="position ledger"):
            resolve_accounts(BRENT, ctx(utc(2027, 1, 28, 22)), FuturesResolutionInputs(prices=PRICES))

    def test_statements_reconcile_and_breaks_are_reported_not_applied(self) -> None:
        statements = [
            ClearingStatement(statement_id="S27", account_id="A1", instrument_id=str(BRENT.instrument_id),
                              session=date(2027, 1, 27), net_contracts=10, variation=D(5000),
                              received_at=utc(2027, 1, 27, 23)),
            ClearingStatement(statement_id="S28", account_id="A1", instrument_id=str(BRENT.instrument_id),
                              session=date(2027, 1, 28), net_contracts=10, variation=D(-6900),
                              received_at=utc(2027, 1, 28, 23)),
        ]
        early = resolve_future(BRENT, ctx(utc(2027, 1, 28, 22)), holding_inputs(statements=statements))
        assert early.reconciliation.reconciled  # the 28th's statement was not yet received
        late = resolve_future(BRENT, ctx(utc(2027, 1, 29, 0), effective_at=utc(2027, 1, 28, 22)),
                              holding_inputs(statements=statements))
        (item,) = late.reconciliation.breaks
        assert item.field == "variation" and item.difference == D(100)
        assert late.settlement.variation_paid == D(-2000)  # derived values are not overwritten
        assert late.components["reconciliation"] is ComponentStatus.PARTIAL

    def test_limits_are_checked_against_supplied_levels(self) -> None:
        level = fp.PositionLimitLevel(rule_id="R", rule_version="1", scope="single_month", members=("BZ",),
                                      limit=D(8))
        result = resolve_future(BRENT, ctx(utc(2027, 1, 28, 22)), holding_inputs(limit_levels=[level]))
        (breach,) = result.limits.breaches
        assert breach.position == D(10) and breach.headroom == D(-2)
        assert "breach" in {d.code for d in result.diagnostics_for("limits")}


class TestDeliveryAtTheCutoff:
    def test_handoff_reports_each_case_as_it_stood(self) -> None:
        candidate = fd.DeliveryCandidate(quantity=D(10000), unit="bu", grade="No.2", location="SYNTHETIC.ILLINOIS",
                                         delivery_day=date(2027, 3, 3))
        ledger = fp.PositionLedger.with_accounts({"L1": "net", "S": "net"})
        ledger = ledger.record_trade(trade(CORN, "T1", "L1", "buy", 2, "450", utc(2027, 2, 1)))
        ledger = ledger.record_trade(trade(CORN, "T2", "S", "sell", 2, "450", utc(2027, 2, 1)))
        book = fd.TenderBook(instrument=CORN).submit(fd.DeliveryTender(
            tender_id="N1", instrument=CORN, account_id="S", contracts=2, submitted_at=utc(2027, 2, 26),
            candidate=candidate), ledger)
        assignment = fd.Assignment(assignment_id="A1", tender_id="N1", long_account="L1", contracts=2,
                                   assigned_at=utc(2027, 2, 26, 20))
        case = fd.DeliveryCase(instrument=CORN, tender=book.tender("N1"), assignment=assignment)
        case = case.exchange_instructions(at=utc(2027, 2, 27)).record_transfer(at=utc(2027, 3, 3), reference="W1")
        before, now = fd.delivery_handoff([case], as_of=utc(2027, 3, 1)), fd.delivery_handoff([case])
        assert not before.obligations[0].title_transferred and now.obligations[0].title_transferred
        assert before.obligations[0].metadata.attributes["delivery_stage"] == "tendered"
        assert case.as_known_at(utc(2027, 3, 1)).transfer_reference is None
