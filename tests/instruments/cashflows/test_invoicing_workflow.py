"""Tests for invoicing workflow helpers: lines, checks, provisional/final, notes, adjustments, allocation, prepayments."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import PartyReference, PaymentStatus
from commodex.instruments.cashflows.invoicing import (
    AdjustmentKind,
    AllocationStrategy,
    InvoiceAdjustment,
    InvoiceLineKind,
    InvoiceType,
    InvoicingLedger,
    IssueLevel,
    ObligationLink,
    PaymentRecord,
    TrueUpDirection,
    active_invoices,
    age_invoices,
    allocate_payment,
    apply_debit_note,
    apply_note,
    apply_prepayments,
    build_commercial_invoice,
    build_corrected_invoice,
    build_final_from_provisionals,
    build_provisional_from_estimate,
    charge_line,
    commodity_line,
    credit_note_for_invoice,
    debit_note_for_invoice,
    discount_line,
    invoice_lineage,
    line_totals_by_kind,
    note_remaining,
    open_provisional_invoices,
    plan_payment_allocation,
    prepayment_balances,
    provisional_exposure,
    provisional_percentage_of,
    scale_line_item,
    settle_adjustments,
    tax_line,
    validate_invoice,
)

SELLER = PartyReference(party_id="SELLER")
BUYER = PartyReference(party_id="BUYER")
D = date(2026, 3, 1)


def cargo_lines(price: str = "80"):
    return (commodity_line("L1", currency="USD", quantity="1000", quantity_unit="bbl", unit_price=price,
                           commodity_id="BRENT"),)


def invoice(iid: str, amount: str, *, due: date | None = date(2026, 3, 31), oid: str = "OB-1", **kw):
    return build_commercial_invoice(
        invoice_id=iid, seller=SELLER, buyer=BUYER, invoice_date=kw.pop("invoice_date", D), currency="USD",
        due_date=due,
        line_items=(charge_line("L1", "fee", amount, currency="USD", description="fee"),),
        linked_obligations=(ObligationLink(obligation_id=oid, instrument_id="INST"),), **kw,
    )


def payment(pid: str, amount: str, *, when: date = D) -> PaymentRecord:
    return PaymentRecord(payment_id=pid, payer=BUYER, receiver=SELLER, payment_date=when,
                         amount=Decimal(amount), currency="USD")


class TestLineItems:
    def test_factories(self) -> None:
        [cargo] = cargo_lines()
        assert cargo.gross_amount == Decimal("80000") and cargo.kind is InvoiceLineKind.COMMODITY
        tax = tax_line("T", base_amount="80000", rate="0.2", currency="USD", description="VAT")
        assert tax.tax_amount == Decimal("16000.0") and tax.attributes["tax_rate"] == "0.2"
        disc = discount_line("D", "500", currency="USD", description="volume discount")
        assert disc.total_amount == Decimal("-500")
        with pytest.raises(ValueError):
            charge_line("X", InvoiceLineKind.DISCOUNT, "1", currency="USD", description="no")
        totals = line_totals_by_kind([cargo, tax, disc])
        assert list(totals) == [InvoiceLineKind.COMMODITY, InvoiceLineKind.DISCOUNT, InvoiceLineKind.TAX]

    def test_scaling(self) -> None:
        [cargo] = cargo_lines("80.333")
        scaled = scale_line_item(cargo, "0.9", decimal_places=2)
        assert scaled.gross_amount == Decimal("72299.70") and scaled.commodity_quantity == Decimal("1000")
        assert scaled.attributes["scale_factor"] == "0.9"


class TestInvoiceQueries:
    def test_validation(self) -> None:
        assert validate_invoice(invoice("I1", "100")) == ()
        bad = invoice("I2", "100", due=date(2026, 2, 1))
        assert [(i.code, i.level) for i in validate_invoice(bad)] == [("DUE_BEFORE_INVOICE_DATE", IssueLevel.ERROR)]

    def test_lineage_and_active(self) -> None:
        original = invoice("I1", "100")
        corrected = build_corrected_invoice(
            prior_invoice=original, new_invoice_id="I1-C", invoice_date=date(2026, 3, 5),
            line_items=(charge_line("L1", "fee", "90", currency="USD", description="fee"),), reason="typo",
        ).corrected_invoice
        ledger = InvoicingLedger().with_invoice(original).with_invoice(corrected)
        assert [i.invoice_id for i in active_invoices(ledger.invoices.values())] == ["I1-C"]
        assert [i.invoice_id for i in invoice_lineage(ledger.invoices.values(), "I1-C")] == ["I1", "I1-C"]

    def test_aging(self) -> None:
        invs = [invoice("A", "100", due=date(2026, 4, 1)), invoice("B", "50", due=date(2026, 3, 10)),
                invoice("C", "25", due=date(2026, 1, 1)), invoice("N", "5", due=None)]
        aging = age_invoices(invs, date(2026, 4, 1))
        rows = {b.label: b for b in aging.buckets["USD"]}
        assert list(rows) == ["current", "1-30", "31-60", "61-90", "90+", "no_due_date"]
        assert rows["current"].invoice_ids == ("A",) and rows["1-30"].invoice_ids == ("B",)
        assert rows["61-90"].invoice_ids == ("C",) and rows["no_due_date"].outstanding == Decimal("5")
        assert aging.total("USD") == Decimal("180")
        with pytest.raises(ValueError):
            age_invoices(invs, D, bands=(60, 30))


class TestProvisionalToFinal:
    def test_provisional_then_final_true_up(self) -> None:
        link = ObligationLink(obligation_id="OB-1", instrument_id="INST", billed_amount=Decimal("80000"))
        prov = build_provisional_from_estimate(
            cargo_lines(), invoice_id="P1", seller=SELLER, buyer=BUYER, invoice_date=D,
            percentage="0.9", linked_obligations=(link,),
        )
        assert prov.net_payable_amount == Decimal("72000.0")
        assert provisional_percentage_of(prov) == Decimal("0.9")
        assert prov.linked_obligations[0].billing_fraction == Decimal("0.9")
        assert provisional_exposure([prov])["OB-1"]["USD"] == Decimal("72000.0")

        result = build_final_from_provisionals(
            [prov], cargo_lines("82"), invoice_id="F1", invoice_date=date(2026, 4, 1),
        )
        assert result.true_up.true_up == Decimal("10000.0")
        assert result.true_up.direction is TrueUpDirection.BUYER_PAYS
        assert result.invoice.net_payable_amount == Decimal("10000.0")
        assert result.invoice.linked_obligations[0].billing_fraction is None
        assert open_provisional_invoices([prov, result.invoice]) == ()

        with pytest.raises(ValueError, match="already finalised"):
            build_final_from_provisionals([prov], cargo_lines(), invoice_id="F2", invoice_date=D,
                                          existing_invoices=[result.invoice])

    def test_overbilled_provisional_refund(self) -> None:
        prov = build_provisional_from_estimate(cargo_lines(), invoice_id="P1", seller=SELLER, buyer=BUYER,
                                               invoice_date=D)
        result = build_final_from_provisionals([prov], cargo_lines("70"), invoice_id="F1", invoice_date=D)
        assert result.true_up.direction is TrueUpDirection.SELLER_REFUNDS
        assert result.invoice.net_payable_amount == Decimal("-10000")


class TestNotesAndAdjustments:
    def test_credit_note_partial_and_reversal(self) -> None:
        inv = invoice("I1", "1000")
        partial = credit_note_for_invoice(inv, invoice_id="CN1", invoice_date=D, reason="short", amount="200")
        assert partial.invoice_type is InvoiceType.CREDIT_NOTE and partial.net_payable_amount == Decimal("-200")
        assert partial.revision.prior_invoice_ids == ("I1",)
        reversal = credit_note_for_invoice(inv, invoice_id="CN2", invoice_date=D, reason="cancelled")
        assert reversal.net_payable_amount == Decimal("-1000")
        with pytest.raises(ValueError):
            credit_note_for_invoice(inv, invoice_id="CN3", invoice_date=D, reason="x", amount="2000")
        with pytest.raises(ValueError):
            credit_note_for_invoice(partial, invoice_id="CN4", invoice_date=D, reason="x")

    def test_apply_notes_in_ledger(self) -> None:
        inv = invoice("I1", "1000")
        cn = credit_note_for_invoice(inv, invoice_id="CN1", invoice_date=D, reason="short", amount="300")
        dn = debit_note_for_invoice(inv, invoice_id="DN1", invoice_date=D, reason="demurrage", amount="50")
        ledger = InvoicingLedger().with_invoice(inv).with_invoice(cn).with_invoice(dn)
        ledger = apply_note(ledger, "CN1", "I1", application_date=D, amount="100")
        assert note_remaining(ledger, "CN1") == Decimal("200")
        ledger = apply_note(ledger, "CN1", "I1", application_date=D)
        ledger = apply_debit_note(ledger, "DN1", application_date=D)
        assert note_remaining(ledger, "CN1") == Decimal("0")
        assert ledger.invoice_balance("I1").outstanding_amount == Decimal("750")
        assert apply_note(ledger, "CN1", "I1", application_date=D) is ledger

    def test_settle_adjustments(self) -> None:
        inv = invoice("I1", "1000")
        penalty = InvoiceAdjustment("A1", AdjustmentKind.QUALITY, Decimal("-120"), "USD", "Sulphur penalty")
        premium = InvoiceAdjustment("A2", AdjustmentKind.PRICE, Decimal("20"), "USD", "API premium")
        note = settle_adjustments(inv, [penalty, premium], note_id="N1", note_date=D)
        assert note.invoice_type is InvoiceType.CREDIT_NOTE and note.net_payable_amount == Decimal("-100")
        assert [line.gross_amount for line in note.line_items] == [Decimal("120"), Decimal("-20")]
        demurrage = InvoiceAdjustment("A3", AdjustmentKind.DEMURRAGE, Decimal("75"), "USD", "Demurrage")
        debit = settle_adjustments(inv, [demurrage], note_id="N2", note_date=D)
        assert debit.invoice_type is InvoiceType.DEBIT_NOTE and debit.line_items[0].kind is InvoiceLineKind.PENALTY
        offset = InvoiceAdjustment("A4", AdjustmentKind.OTHER, Decimal("-75"), "USD", "Waived")
        assert settle_adjustments(inv, [demurrage, offset], note_id="N3", note_date=D) is None
        with pytest.raises(ValueError):
            InvoiceAdjustment("Z", AdjustmentKind.OTHER, Decimal("0"), "USD", "zero")


class TestAllocation:
    @staticmethod
    def ledger():
        led = InvoicingLedger()
        for inv in (invoice("OLD", "100", due=date(2026, 3, 10)), invoice("NEW", "300", due=date(2026, 4, 10)),
                    invoice("MID", "200", due=date(2026, 3, 20))):
            led = led.with_invoice(inv)
        return led

    def test_oldest_first(self) -> None:
        led = self.ledger().with_payment(payment("P1", "250"))
        led, plan = allocate_payment(led, "P1", allocation_date=D)
        assert [(a.invoice_id, a.allocated_amount) for a in plan] == [("OLD", Decimal("100")), ("MID", Decimal("150"))]
        assert led.invoice_balance("OLD").payment_status is PaymentStatus.PAID
        assert led.payment_summary("P1").unallocated_amount == Decimal("0")
        assert plan[0].obligation_id == "OB-1"

    def test_pro_rata_and_specified(self) -> None:
        led = self.ledger().with_payment(payment("P1", "100"))
        plan = plan_payment_allocation(led, "P1", allocation_date=D, strategy=AllocationStrategy.PRO_RATA)
        amounts = {a.invoice_id: a.allocated_amount for a in plan}
        assert amounts == {"OLD": Decimal("16.67"), "MID": Decimal("33.33"), "NEW": Decimal("50.00")}
        assert sum(amounts.values()) == Decimal("100")

        plan = plan_payment_allocation(led, "P1", allocation_date=D, strategy="specified", invoice_ids=["NEW", "OLD"])
        assert [(a.invoice_id, a.allocated_amount) for a in plan] == [("NEW", Decimal("100"))]
        with pytest.raises(ValueError):
            plan_payment_allocation(led, "P1", allocation_date=D, strategy="specified")
        with pytest.raises(ValueError, match="cannot settle"):
            plan_payment_allocation(led, "P1", allocation_date=D, invoice_ids=["NOPE"])

    def test_prepayments(self) -> None:
        led = InvoicingLedger().with_payment(payment("PRE1", "60", when=date(2026, 1, 1)))
        led = led.with_payment(payment("PRE2", "80", when=date(2026, 2, 1)))
        [bal] = prepayment_balances(led).values()
        assert bal.unapplied_amount == Decimal("140") and bal.payment_ids == ("PRE1", "PRE2")

        led = led.with_invoice(invoice("I1", "100"))
        led, made = apply_prepayments(led, "I1", allocation_date=D)
        assert [(a.payment_id, a.allocated_amount) for a in made] == [("PRE1", Decimal("60")), ("PRE2", Decimal("40"))]
        assert led.invoice_balance("I1").outstanding_amount == Decimal("0")
        assert list(prepayment_balances(led).values())[0].unapplied_amount == Decimal("40")
        led2, none = apply_prepayments(led, "I1", allocation_date=D)
        assert none == () and led2 is led
