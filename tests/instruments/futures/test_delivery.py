"""Section 13: physical delivery."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from commodex.instruments.cashflows.references import PartyReference
from commodex.instruments.futures import delivery as fd
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import settlement as fs
from commodex.instruments.futures.enums import DeliveryStage
from commodex.instruments.futures.exceptions import FuturesError
from commodex.instruments.lifecycle.delivery.types import (
    DeliveryLifecycleStatus,
    DeliveryMode,
)
from commodex.instruments.observables.entitlements.warehouse_warrant import (
    WarehouseWarrantObservation,
)

from .test_expiry import CCP, CORN, HOLDER, final, trade, utc

SELLER, BUYER = PartyReference(party_id="S", role="seller"), PartyReference(party_id="L1", role="buyer")


def book_with(*trades):
    ledger = fp.PositionLedger.with_accounts({"L1": "net", "L2": "net", "S": "net"})
    for t in trades:
        ledger = ledger.record_trade(t)
    return ledger


def standard_ledger():
    return book_with(trade(CORN, "T1", "L1", "buy", 2, "450", utc(2027, 2, 1)),
                     trade(CORN, "T2", "L2", "buy", 2, "451", utc(2027, 2, 2)),
                     trade(CORN, "T3", "S", "sell", 4, "450.5", utc(2027, 2, 1)))


def tender(tid="N1", contracts=3, at=None, **kw):
    return fd.DeliveryTender(tender_id=tid, instrument=CORN, account_id="S", contracts=contracts,
                             submitted_at=at or utc(2027, 2, 26), **kw)


def delivery_price(value="455.25"):
    return final(CORN, value, kind="physical_delivery", received=utc(2027, 2, 26))


class TestTenders:
    def test_notice_window_short_holding_and_withdrawal(self) -> None:
        ledger = standard_ledger()
        book = fd.TenderBook(instrument=CORN)
        with pytest.raises(Exception, match="Notices open"):
            book.submit(tender(at=utc(2027, 2, 10)), ledger)  # before the notice window opens
        with pytest.raises(Exception, match="short"):
            book.submit(tender(contracts=5), ledger)  # only 4 short
        book = book.submit(tender(withdrawable_until=utc(2027, 2, 26, 18)), ledger)
        assert book.status("N1") is fd.TenderStatus.SUBMITTED and book.outstanding("N1") == 3
        with pytest.raises(Exception, match="short"):
            book.submit(tender("N2", contracts=2), ledger)  # 3 of 4 already tendered
        with pytest.raises(Exception, match="withdraw"):
            book.withdraw("N1", at=utc(2027, 2, 27), by="S", reason="late")
        book = book.withdraw("N1", at=utc(2027, 2, 26, 17), by="S", reason="sold the grain")
        assert book.status("N1") is fd.TenderStatus.WITHDRAWN and book.open_tenders() == ()

    def test_seller_choices_are_recorded_and_checked_against_rights(self) -> None:
        rights = fd.delivery_rights(CORN)
        assert rights.chooses("seller", "grade") and not rights.chooses("buyer", "location")
        choice = fd.DeliveryChoice(dimension="location", value="SYNTHETIC.ILLINOIS", chosen_by="seller",
                                   chosen_at=utc(2027, 2, 26))
        choice.check(rights)
        with pytest.raises(FuturesError, match="buyer"):
            fd.DeliveryChoice(dimension="location", value="X", chosen_by="buyer",
                              chosen_at=utc(2027, 2, 26)).check(rights)
        spec = fd.deliverable_spec(CORN, grades=("No.2", "No.3"))
        good = fd.DeliveryCandidate(quantity=D(15000), unit="bu", grade="No.3", location="SYNTHETIC.ILLINOIS",
                                    delivery_day=date(2027, 3, 3))
        assert fd.check_eligibility(spec, good).eligible
        bad = fd.check_eligibility(spec, fd.DeliveryCandidate(quantity=D(15000), unit="bu", grade="No.4",
                                                              location="SYNTHETIC.ILLINOIS",
                                                              delivery_day=date(2027, 4, 9)))
        assert not bad.eligible and len(bad.reasons) == 2  # grade and day
        unstated = fd.check_eligibility(spec, fd.DeliveryCandidate(quantity=D(15000), unit="bu",
                                                                   location="SYNTHETIC.ILLINOIS",
                                                                   delivery_day=date(2027, 3, 3)))
        assert not unstated.eligible  # a restricted dimension left unstated is not assumed to pass
        book = fd.TenderBook(instrument=CORN).submit(tender(candidate=good, choices=(choice,)), standard_ledger(),
                                                     spec=spec, rights=rights)
        assert book.tender("N1").choices == (choice,)


class TestAssignment:
    def test_simulated_results_are_labelled_and_refused_unless_allowed(self) -> None:
        ledger = standard_ledger()
        book = fd.TenderBook(instrument=CORN).submit(tender(), ledger)
        oldest = fd.simulate_assignments(ledger, book, at=utc(2027, 2, 26, 20))
        assert [(a.long_account, a.contracts) for a in oldest] == [("L1", 2), ("L2", 1)]
        assert all(a.simulated and a.method is fd.AssignmentMethod.OLDEST_LONG_FIRST for a in oldest)
        pro_rata = fd.simulate_assignments(ledger, book, at=utc(2027, 2, 26, 20), method="pro_rata")
        assert sum(a.contracts for a in pro_rata) == 3
        with pytest.raises(Exception, match="simulated"):
            fd.apply_assignments(ledger, book, oldest, price="455.25")
        result = fd.apply_assignments(ledger, book, oldest, price="455.25", allow_simulated=True)
        at = utc(2027, 2, 27)
        assert result.ledger.holding("S", CORN, as_of=at).net_contracts == -1
        assert result.ledger.holding("L1", CORN, as_of=at).net_contracts == 0
        assert result.book.status("N1") is fd.TenderStatus.ASSIGNED

    def test_supplied_partial_assignment(self) -> None:
        ledger = standard_ledger()
        book = fd.TenderBook(instrument=CORN).submit(tender(), ledger)
        first = fd.Assignment(assignment_id="A1", tender_id="N1", long_account="L2", contracts=2,
                              assigned_at=utc(2027, 2, 26, 20), reference="CH-1")
        result = fd.apply_assignments(ledger, book, [first], price="455.25")
        assert result.book.status("N1") is fd.TenderStatus.PARTIALLY_ASSIGNED
        assert result.book.outstanding("N1") == 1 and result.obligation_ids == ("DLV:A1",)
        with pytest.raises(FuturesError, match="awaiting assignment"):
            fd.apply_assignments(result.ledger, result.book, [fd.Assignment(
                assignment_id="A2", tender_id="N1", long_account="L1", contracts=2,
                assigned_at=utc(2027, 2, 26, 21))], price="455.25")


class TestInvoice:
    def test_invoice_minus_variation_equals_the_original_purchase_cost(self) -> None:
        """The invoice uses the delivery price; variation has already paid the difference from the trade price."""
        ledger = book_with(trade(CORN, "B1", "L1", "buy", 1, "450", utc(2027, 2, 22, 15)))
        sessions = [fs.ChainSession(session=date(2027, 2, d), closes_at=utc(2027, 2, d, 19, 30),
                                    cutoff=utc(2027, 2, d, 21), payment_date=date(2027, 2, d + 1))
                    for d in (22, 23, 24)]
        prices = fs.SettlementPriceBook.of([
            fs.SettlementPrice(instrument_id=CORN.instrument_id, session=date(2027, 2, d), price=D(p),
                               published_at=utc(2027, 2, d, 19, 45), received_at=utc(2027, 2, d, 20),
                               source="SYNTHETIC", kind="daily")
            for d, p in ((22, "452"), (23, "448.75"), (24, "455.25"))])
        chain = fs.build_chain(chain_id="L1", instrument=CORN, account_id="L1", holder=HOLDER, clearing_house=CCP,
                               sessions=sessions, prices=prices, ledger=ledger, known_at=utc(2027, 2, 25))
        assert chain.total_paid == D("262.50")  # 5,000 bu x (455.25 - 450) cents
        invoice = fd.delivery_invoice(CORN, delivery_price(), invoice_id="INV-1", obligation_id="DLV:A1",
                                      seller=SELLER, buyer=BUYER, contracts=1)
        assert invoice.amount == D("22762.50")
        purchase_cost = CORN.economics.notional(D(450), 1)
        assert invoice.amount - chain.total_paid == purchase_cost == D("22500.00")

    def test_grade_location_age_and_charges(self) -> None:
        terms = fd.DeliveryAdjustmentTerms(
            grade_factors={"No.2": 1, "No.3": "0.99"}, location_differentials={"SYNTHETIC.ILLINOIS": "-2"},
            age_allowance=fd.AgeAllowance(free_days=30, period_days=30, per_period="-0.5", cap_periods=4),
            quantity_tolerance="0.02")
        candidate = fd.DeliveryCandidate(quantity=D(5050), unit="bu", grade="No.3", location="SYNTHETIC.ILLINOIS",
                                         delivery_day=date(2027, 3, 3), produced_on=date(2026, 12, 1))
        adj = fd.adjustments_for(terms, candidate)
        assert adj.factor == D("0.99") and adj.differential == D(-2) + D("-1.0")  # 92 days old: 2 whole periods past 30 free days
        storage = fd.DeliveryCharge(label="accrued storage", amount=D("-40.00"), source="warehouse statement")
        invoice = fd.delivery_invoice(CORN, delivery_price(), invoice_id="INV-2", obligation_id="DLV:A1",
                                      seller=SELLER, buyer=BUYER, contracts=1, delivered=D(5050),
                                      candidate=candidate, terms=terms, charges=[storage])
        unit = D("455.25") * D("0.99") + adj.differential
        assert invoice.unit_price == unit
        assert invoice.unrounded == D(5050) * unit * D("0.01") - 40
        assert invoice.amount == invoice.unrounded.quantize(D("0.01"))
        with pytest.raises(Exception, match="outside"):
            fd.delivered_quantity(terms, delivered=5200, contracted=5000)
        with pytest.raises(Exception, match="No grade factor"):
            fd.adjustments_for(terms, fd.DeliveryCandidate(quantity=D(5000), unit="bu", grade="No.5",
                                                           location="SYNTHETIC.ILLINOIS"))
        with pytest.raises(Exception, match="final delivery settlement price"):
            fd.delivery_invoice(CORN, final(CORN, "455.25"), invoice_id="X", obligation_id="X", seller=SELLER,
                                buyer=BUYER, contracts=1)


class TestWarrantsAndRatable:
    def test_warrant_checks(self) -> None:
        def warrant(wid, weight, **kw):
            return WarehouseWarrantObservation(warrant_id=wid, warrant_number=wid, registry_reference="REG",
                                               commodity="CORN", net_weight=D(weight), unit="bu",
                                               warehouse_location="SYNTHETIC.ILLINOIS", grade="No.2", **kw)

        ok = fd.check_warrants(CORN, [warrant("W1", 2500, rent_paid_to_date=date(2027, 3, 31)),
                                      warrant("W2", 2500, rent_paid_to_date=date(2027, 3, 1))],
                               contracts=1, delivery_day=date(2027, 3, 3))
        assert ok.deliverable and ok.rent_unpaid_days == (("W2", 2),)
        bad = fd.check_warrants(CORN, [warrant("W1", 4000, registry_status="cancelled")], contracts=1,
                                delivery_day=date(2027, 3, 3))
        problems = " ".join(i.problem for i in bad.issues)
        assert not bad.deliverable and "cannot be delivered" in problems and "rent" in problems
        assert bad.weight_difference == D(-1000)

    def test_ratable_schedule_preserves_the_total(self) -> None:
        schedule = fd.ratable_schedule(CORN, 3)
        assert schedule.total == D(15000) and len(schedule.days) == 31
        assert schedule.days[0][1] - schedule.days[-1][1] in (D(0), D(1))  # remainder on early days
        progress = fd.ratable_progress(schedule, {date(2027, 3, 1): D(400)}, as_of=date(2027, 3, 2))
        assert progress.shortfall == schedule.due_through(date(2027, 3, 2)) - 400


class TestProcessAndHandoff:
    def assigned(self):
        ledger = standard_ledger()
        candidate = fd.DeliveryCandidate(quantity=D(10000), unit="bu", grade="No.2", location="SYNTHETIC.ILLINOIS",
                                         delivery_day=date(2027, 3, 3))
        book = fd.TenderBook(instrument=CORN).submit(tender(contracts=2, candidate=candidate), ledger)
        assignment = fd.Assignment(assignment_id="A1", tender_id="N1", long_account="L1", contracts=2,
                                   assigned_at=utc(2027, 2, 26, 20))
        return fd.DeliveryCase(instrument=CORN, tender=book.tender("N1"), assignment=assignment)

    def test_steps_run_in_order_and_the_case_closes_when_paid(self) -> None:
        case = self.assigned()
        assert case.stage is DeliveryStage.ASSIGNED
        with pytest.raises(Exception, match="instructions"):
            case.record_transfer(at=utc(2027, 3, 1), reference="W1")
        case = case.exchange_instructions(at=utc(2027, 2, 27), documents=[("BL-1", utc(2027, 2, 27))])
        case = case.record_transfer(at=utc(2027, 3, 3), reference="W1,W2")
        assert case.stage is DeliveryStage.DELIVERED
        with pytest.raises(Exception, match="cannot close"):
            case.close(at=utc(2027, 3, 4))
        invoice = fd.delivery_invoice(CORN, delivery_price(), invoice_id="INV-1", obligation_id="DLV:A1",
                                      seller=SELLER, buyer=BUYER, contracts=2)
        case = case.issue_invoice(invoice, payment_date=date(2027, 3, 5)).record_payment(at=utc(2027, 3, 5))
        case = case.close(at=utc(2027, 3, 5, 18))
        assert case.stage is DeliveryStage.COMPLETED
        out = fd.delivery_handoff([case])
        (state,) = out.obligations
        assert state.obligation_id == "DLV:A1" and state.contracted_quantity == D(10000)
        assert state.mode is DeliveryMode.DISCRETE and state.status is DeliveryLifecycleStatus.COMPLETED
        assert state.delivery_locations == ("SYNTHETIC.ILLINOIS",) and state.title_transferred
        (flow,) = out.cashflows
        assert flow.cashflow_id == "INV-1"

    def test_alternatives_and_failures(self) -> None:
        with pytest.raises(Exception, match="before assignment"):
            fd.AlternativeDelivery(alternative_id="E", kind="exchange_for_physical", instrument_id="ZC", obligation_id="DLV:A1",
                                   seller=SELLER, buyer=BUYER, agreed_at=utc(2027, 2, 27), agreement_reference="R")
        cash = fd.AlternativeDelivery(alternative_id="CS-1", kind="cash_substitution",
                                      instrument_id=str(CORN.instrument_id), obligation_id="DLV:A1", seller=SELLER,
                                      buyer=BUYER, agreed_at=utc(2027, 2, 27), agreement_reference="AGR-7",
                                      cash_amount="45000", currency="USD")
        case = self.assigned().record_alternative(cash).close(at=utc(2027, 2, 28))
        out = fd.delivery_handoff([case])
        assert out.obligations[0].status is DeliveryLifecycleStatus.CANCELLED
        assert [f.cashflow_id for f in out.cashflows] == ["CS-1"]

        with pytest.raises(Exception, match="evidence"):
            fd.DeliveryFailure(failure_id="F", kind="quality_rejected", instrument_id="ZC", obligation_id="DLV:A1",
                               party_at_fault=SELLER, detected_at=utc(2027, 3, 3), reason="moisture")
        failure = fd.DeliveryFailure(failure_id="F1", kind="quality_rejected", instrument_id=str(CORN.instrument_id),
                                     obligation_id="DLV:A1", party_at_fault=SELLER, detected_at=utc(2027, 3, 3),
                                     reason="moisture 17%", evidence=("INSPECTION-9",))
        failed = self.assigned().record_failure(failure)
        assert failed.stage is DeliveryStage.FAILED
        with pytest.raises(Exception, match="cannot close"):
            failed.close(at=utc(2027, 3, 4))
        compensated = self.assigned().record_failure(failure.compensate(fd.SuppliedCompensation(
            amount="1200", currency="USD", payer=SELLER, receiver=BUYER, determined_by="exchange panel",
            reference="ARB-3")))
        out = fd.delivery_handoff([compensated.close(at=utc(2027, 3, 20))])
        assert out.obligations[0].status is DeliveryLifecycleStatus.REJECTED
        assert [f.cashflow_id for f in out.cashflows] == ["F1:compensation"]


class TestRecommendedChanges:
    def test_incomplete_tenders_are_accepted_only_when_allowed_and_completed_before_transfer(self) -> None:
        spec = fd.deliverable_spec(CORN, grades=("No.2", "No.3"))
        blank = fd.DeliveryCandidate(quantity=D(10000), unit="bu", location="SYNTHETIC.ILLINOIS")
        assert fd.check_eligibility(spec, blank).status is fd.EligibilityStatus.INCOMPLETE
        wrong = fd.DeliveryCandidate(quantity=D(10000), unit="bu", grade="No.5", location="SYNTHETIC.ILLINOIS")
        assert fd.check_eligibility(spec, wrong).status is fd.EligibilityStatus.INELIGIBLE
        ledger = standard_ledger()
        with pytest.raises(FuturesError, match="not stated"):
            fd.TenderBook(instrument=CORN).submit(tender(contracts=2, candidate=blank), ledger, spec=spec)
        with pytest.raises(FuturesError, match="not deliverable"):  # a broken detail is never allowed
            fd.TenderBook(instrument=CORN).submit(tender(contracts=2, candidate=wrong), ledger, spec=spec,
                                                  allow_incomplete=True)
        book = fd.TenderBook(instrument=CORN).submit(tender(contracts=2, candidate=blank), ledger, spec=spec,
                                                     allow_incomplete=True)
        pending = book.tender("N1")
        assert {d.value for d in pending.pending_details} == {"grade", "day"}
        case = fd.DeliveryCase(instrument=CORN, tender=pending, assignment=fd.Assignment(
            assignment_id="A1", tender_id="N1", long_account="L1", contracts=2, assigned_at=utc(2027, 2, 26, 20)))
        case = case.exchange_instructions(at=utc(2027, 2, 27))
        with pytest.raises(FuturesError, match="pending details"):
            case.record_transfer(at=utc(2027, 3, 3), reference="W1")
        with pytest.raises(FuturesError, match="not deliverable"):
            case.complete_details(wrong, spec=spec)
        done = case.complete_details(fd.DeliveryCandidate(
            quantity=D(10000), unit="bu", grade="No.2", location="SYNTHETIC.ILLINOIS",
            delivery_day=date(2027, 3, 3)), spec=spec)
        assert done.tender.pending_details == ()
        assert done.record_transfer(at=utc(2027, 3, 3), reference="W1").stage is DeliveryStage.DELIVERED

    def test_quantity_variance_reports_without_raising(self) -> None:
        terms = fd.DeliveryAdjustmentTerms(quantity_tolerance="0.02")
        inside = fd.quantity_variance(terms, delivered=4950, contracted=5000)
        assert inside.within_tolerance and inside.shortfall == 0 and inside.suggested_failure is None
        short = fd.quantity_variance(terms, delivered=4800, contracted=5000)
        assert not short.within_tolerance and short.shortfall == D(100)
        assert short.suggested_failure == "quantity_shortfall"
        over = fd.quantity_variance(None, delivered=5001, contracted=5000)
        assert over.excess == D(1) and over.tolerance is None

    def test_unpaid_rent_becomes_an_invoice_credit_when_a_tariff_is_supplied(self) -> None:
        warrant = WarehouseWarrantObservation(warrant_id="W1", warrant_number="W1", registry_reference="REG",
                                              commodity="CORN", net_weight=D(5000), unit="bu",
                                              warehouse_location="SYNTHETIC.ILLINOIS", grade="No.2",
                                              rent_paid_to_date=date(2027, 2, 28))
        with pytest.raises(FuturesError, match="tariff"):
            fd.check_warrants(CORN, [warrant], contracts=1, delivery_day=date(2027, 3, 3), rent_rate="0.001")
        check = fd.check_warrants(CORN, [warrant], contracts=1, delivery_day=date(2027, 3, 3),
                                  rent_rate="0.0016", rent_source="warehouse tariff 2027")
        (charge,) = check.rent_charges
        assert charge.amount == D("-0.0016") * 5000 * 3 == D("-24.0000")
        invoice = fd.delivery_invoice(CORN, delivery_price(), invoice_id="INV", obligation_id="DLV:A1",
                                      seller=SELLER, buyer=BUYER, contracts=1, charges=check.rent_charges)
        assert invoice.amount == D("22762.50") - 24

    def test_handoff_records_how_each_case_was_resolved(self) -> None:
        base = TestProcessAndHandoff().assigned()
        failure = fd.DeliveryFailure(failure_id="F1", kind="quality_rejected", instrument_id=str(CORN.instrument_id),
                                     obligation_id="DLV:A1", party_at_fault=SELLER, detected_at=utc(2027, 3, 3),
                                     reason="moisture", evidence=("INSPECTION-9",))
        open_ = fd.delivery_handoff([base.record_failure(failure)]).obligations[0].metadata.attributes
        assert open_["resolution"] == "failed_unresolved" and open_["failure_kind"] == "quality_rejected"
        paid = failure.compensate(fd.SuppliedCompensation(amount="900", currency="USD", payer=SELLER, receiver=BUYER,
                                                          determined_by="exchange panel", reference="ARB-1"))
        state = fd.delivery_handoff([base.record_failure(paid).close(at=utc(2027, 3, 9))]).obligations[0]
        assert state.status is DeliveryLifecycleStatus.REJECTED
        assert state.metadata.attributes["resolution"] == "compensated"
        assert state.metadata.attributes["compensation_reference"] == "ARB-1"
