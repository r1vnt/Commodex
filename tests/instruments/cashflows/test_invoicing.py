"""Comprehensive unit tests for invoicing/ — Invoice objects, all 9 invoice types, and Obligation vs Invoice vs Payment separation."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import (
    CashFlow,
    CashFlowDirection,
    CashFlowType,
    InvoiceStatus,
    KnownAmount,
    PartyReference,
    PaymentStatus,
    RecordStatus,
    SettlementMethod,
)
from commodex.instruments.cashflows.invoicing import (
    InvoiceFinality,
    InvoiceLineItem,
    InvoiceLineKind,
    InvoiceType,
    InvoicingLedger,
    NoteApplication,
    ObligationLink,
    ObligationRecord,
    PaymentAllocation,
    PaymentRecord,
    PaymentTerms,
    SupportingDocumentKind,
    SupportingDocumentReference,
    build_commercial_invoice,
    build_consolidated_invoice,
    build_corrected_invoice,
    build_credit_note,
    build_debit_note,
    build_final_invoice,
    build_instalment_invoice,
    build_provisional_invoice,
    build_service_invoice,
    generate_invoice_from_cashflows,
)
from commodex.instruments.cashflows.schedules import PaymentLag

SELLER = PartyReference(party_id="SELLER-OIL", role="seller")
BUYER = PartyReference(party_id="BUYER-REF", role="buyer")
TERMINAL = PartyReference(party_id="TERM-ROT", role="service_provider")


class TestInvoiceObjectsAndNineTypes:
    def test_commercial_invoice_full_fields_totals_terms_and_documents(self) -> None:
        terms = PaymentTerms(
            terms_code="NET-30",
            payment_lag=PaymentLag.calendar_days(30),
            early_payment_discount_rate=Decimal("0.01"),
            early_payment_days=10,
            settlement_method=SettlementMethod.CASH_WIRE,
        )
        bol = SupportingDocumentReference(
            document_id="DOC-BOL-1",
            kind=SupportingDocumentKind.BILL_OF_LADING,
            document_number="BOL-2026-0081",
            issued_date=date(2026, 7, 1),
        )
        assay = SupportingDocumentReference(
            document_id="DOC-ASSAY-1",
            kind=SupportingDocumentKind.ASSAY_REPORT,
            document_number="SGS-9912",
            issued_date=date(2026, 7, 3),
        )

        line1 = InvoiceLineItem(
            line_item_id="L1",
            kind=InvoiceLineKind.COMMODITY,
            description="Brent cargo lot 1",
            currency="USD",
            commodity_quantity=Decimal("10000"),
            quantity_unit="bbl",
            unit_price=Decimal("80.00"),
            discount_amount=Decimal("5000"),
            adjustment_amount=Decimal("1200"),
            tax_amount=Decimal("10000"),
            other_charges_amount=Decimal("800"),
            obligation_id="OBL-CARGO-1",
            cashflow_id="CF-CARGO-1",
            instrument_id="INST-CARGO-1",
        )
        line2 = InvoiceLineItem(
            line_item_id="L2",
            kind=InvoiceLineKind.COMMODITY,
            description="Brent cargo lot 2",
            currency="USD",
            commodity_quantity=Decimal("10000"),
            quantity_unit="bbl",
            unit_price=Decimal("82.00"),
            obligation_id="OBL-CARGO-1",
            instrument_id="INST-CARGO-1",
        )
        inv = build_commercial_invoice(
            invoice_id="INV-2026-001",
            seller=SELLER,
            buyer=BUYER,
            invoice_date=date(2026, 7, 5),
            payment_terms=terms,
            currency="USD",
            line_items=(line1, line2),
            linked_obligations=(
                ObligationLink(
                    obligation_id="OBL-CARGO-1",
                    instrument_id="INST-CARGO-1",
                    cashflow_id="CF-CARGO-1",
                ),
            ),
            supporting_documents=(bol, assay),
            external_invoice_number="EXT-001",
        )

        assert inv.invoice_type is InvoiceType.COMMERCIAL
        assert inv.finality is InvoiceFinality.FINAL
        assert inv.status is InvoiceStatus.FINAL
        assert inv.version == 1
        assert inv.due_date == date(2026, 8, 4)
        assert inv.total_commodity_quantity == Decimal("20000")
        assert inv.average_unit_price == Decimal("81.00")
        # Gross: 800,000 + 820,000 = 1,620,000; -5,000 disc +1,200 adj +10,000 tax +800 other = 1,627,000
        assert inv.gross_consideration == Decimal("1620000.00")
        assert inv.total_discounts_and_credits == Decimal("5000")
        assert inv.total_adjustments == Decimal("1200")
        assert inv.total_taxes == Decimal("10000")
        assert inv.total_other_charges == Decimal("800")
        assert inv.net_payable_amount == Decimal("1627000.00")
        assert inv.outstanding_amount == Decimal("1627000.00")
        assert inv.creates_duplicate_obligation is False
        assert len(inv.supporting_documents) == 2

    def test_provisional_to_final_true_up_credit_debit_service_instalment_consolidated_and_corrected(self) -> None:
        # 1. Provisional invoice (90% of estimated 1,000,000 = 900,000)
        prov = build_provisional_invoice(
            invoice_id="INV-PROV-1",
            seller=SELLER,
            buyer=BUYER,
            invoice_date=date(2026, 7, 10),
            due_date=date(2026, 7, 15),
            currency="USD",
            provisional_percentage=Decimal("0.90"),
            line_items=(
                InvoiceLineItem(
                    line_item_id="P1",
                    kind=InvoiceLineKind.COMMODITY,
                    description="Provisional 90% cargo billing",
                    currency="USD",
                    gross_amount=Decimal("900000"),
                    obligation_id="OBL-LNG-1",
                    instrument_id="INST-LNG-1",
                ),
            ),
            linked_obligations=(ObligationLink(obligation_id="OBL-LNG-1", instrument_id="INST-LNG-1"),),
        )
        assert prov.invoice_type is InvoiceType.PROVISIONAL
        assert prov.is_provisional is True
        assert prov.net_payable_amount == Decimal("900000")

        # 2. Final invoice (final settled value 1,040,000 minus 900,000 provisional => net 140,000 true-up)
        final_inv = build_final_invoice(
            invoice_id="INV-FINAL-1",
            seller=SELLER,
            buyer=BUYER,
            invoice_date=date(2026, 8, 5),
            due_date=date(2026, 8, 12),
            currency="USD",
            prior_provisional_invoices=(prov,),
            line_items=(
                InvoiceLineItem(
                    line_item_id="F1",
                    kind=InvoiceLineKind.COMMODITY,
                    description="Final assayed LNG cargo value",
                    currency="USD",
                    gross_amount=Decimal("1040000"),
                    obligation_id="OBL-LNG-1",
                    instrument_id="INST-LNG-1",
                ),
            ),
            linked_obligations=(ObligationLink(obligation_id="OBL-LNG-1", instrument_id="INST-LNG-1"),),
        )
        assert final_inv.invoice_type is InvoiceType.FINAL
        assert final_inv.is_final is True
        assert final_inv.prior_provisional_invoiced_amount == Decimal("900000")
        assert final_inv.net_payable_amount == Decimal("140000")
        assert final_inv.revision is not None
        assert final_inv.revision.prior_invoice_ids == (prov.invoice_id,)

        # 3. Credit note & 4. Debit note
        cn = build_credit_note(
            invoice_id="CN-1",
            seller=SELLER,
            buyer=BUYER,
            invoice_date=date(2026, 8, 10),
            currency="USD",
            target_invoice_ids=(final_inv.invoice_id,),
            reason="Agreed quality allowance rebate",
            line_items=(
                InvoiceLineItem(
                    line_item_id="CNL1",
                    kind=InvoiceLineKind.CREDIT,
                    description="Quality rebate credit",
                    currency="USD",
                    gross_amount=Decimal("15000"),
                ),
            ),
        )
        assert cn.invoice_type is InvoiceType.CREDIT_NOTE
        assert cn.net_payable_amount == Decimal("-15000")

        dn = build_debit_note(
            invoice_id="DN-1",
            seller=SELLER,
            buyer=BUYER,
            invoice_date=date(2026, 8, 11),
            currency="USD",
            target_invoice_ids=(final_inv.invoice_id,),
            reason="Port inspection surcharge recovery",
            line_items=(
                InvoiceLineItem(
                    line_item_id="DNL1",
                    kind=InvoiceLineKind.FEE,
                    description="Inspection fee recovery",
                    currency="USD",
                    gross_amount=Decimal("5000"),
                ),
            ),
        )
        assert dn.invoice_type is InvoiceType.DEBIT_NOTE
        assert dn.net_payable_amount == Decimal("5000")

        # 5. Service invoice
        svc = build_service_invoice(
            invoice_id="SVC-1",
            service_provider=TERMINAL,
            customer=BUYER,
            invoice_date=date(2026, 8, 1),
            due_date=date(2026, 8, 20),
            currency="EUR",
            line_items=(
                InvoiceLineItem(
                    line_item_id="S1",
                    kind=InvoiceLineKind.STORAGE,
                    description="Monthly tank storage July 2026",
                    currency="EUR",
                    gross_amount=Decimal("45000"),
                ),
            ),
        )
        assert svc.invoice_type is InvoiceType.SERVICE
        assert svc.net_payable_amount == Decimal("45000")

        # 6. Instalment invoice
        inst1 = build_instalment_invoice(
            invoice_id="INST-INV-1",
            seller=SELLER,
            buyer=BUYER,
            invoice_date=date(2026, 9, 1),
            due_date=date(2026, 9, 15),
            currency="USD",
            instalment_number=1,
            total_instalments=2,
            line_items=(
                InvoiceLineItem(
                    line_item_id="I1",
                    kind=InvoiceLineKind.INSTALMENT,
                    description="Instalment 1 of 2 (50%)",
                    currency="USD",
                    gross_amount=Decimal("250000"),
                    obligation_id="OBL-TERM-1",
                ),
            ),
            linked_obligations=(
                ObligationLink(
                    obligation_id="OBL-TERM-1",
                    instrument_id="INST-TERM-1",
                    billed_amount=Decimal("250000"),
                    billing_fraction=Decimal("0.5"),
                ),
            ),
        )
        assert inst1.invoice_type is InvoiceType.INSTALMENT
        assert inst1.attributes["instalment_number"] == 1
        assert inst1.attributes["total_instalments"] == 2

        # 7. Consolidated invoice grouping two obligations
        cons = build_consolidated_invoice(
            invoice_id="CONS-1",
            seller=SELLER,
            buyer=BUYER,
            invoice_date=date(2026, 9, 30),
            due_date=date(2026, 10, 20),
            currency="USD",
            line_items=(
                InvoiceLineItem(
                    line_item_id="C1",
                    kind=InvoiceLineKind.COMMODITY,
                    description="Delivery A",
                    currency="USD",
                    gross_amount=Decimal("300000"),
                    obligation_id="OBL-A",
                ),
                InvoiceLineItem(
                    line_item_id="C2",
                    kind=InvoiceLineKind.FREIGHT,
                    description="Freight B",
                    currency="USD",
                    gross_amount=Decimal("50000"),
                    obligation_id="OBL-B",
                ),
            ),
            linked_obligations=(
                ObligationLink(obligation_id="OBL-A", instrument_id="INST-1", billed_amount=Decimal("300000")),
                ObligationLink(obligation_id="OBL-B", instrument_id="INST-2", billed_amount=Decimal("50000")),
            ),
        )
        assert cons.invoice_type is InvoiceType.CONSOLIDATED
        assert cons.net_payable_amount == Decimal("350000")
        assert len(cons.referenced_obligation_ids) == 2

        # 8. Corrected invoice superseding `cons`
        corr_res = build_corrected_invoice(
            cons,
            new_invoice_id="CONS-1-V2",
            invoice_date=date(2026, 10, 2),
            reason="Corrected freight surcharge",
            line_items=(
                cons.line_items[0],
                InvoiceLineItem(
                    line_item_id="C2",
                    kind=InvoiceLineKind.FREIGHT,
                    description="Corrected Freight B",
                    currency="USD",
                    gross_amount=Decimal("45000"),
                    obligation_id="OBL-B",
                ),
            ),
        )
        assert corr_res.corrected_invoice.invoice_type is InvoiceType.CORRECTED
        assert corr_res.corrected_invoice.version == 2
        assert corr_res.corrected_invoice.record_status is RecordStatus.AMENDED
        assert corr_res.corrected_invoice.net_payable_amount == Decimal("345000")
        assert corr_res.superseded_invoice.record_status is RecordStatus.SUPERSEDED
        assert corr_res.superseded_invoice.revision is not None
        assert corr_res.superseded_invoice.revision.superseded_by_id == corr_res.corrected_invoice.invoice_id


class TestObligationVsInvoiceVsPaymentSeparation:
    def test_one_obligation_multiple_invoices_multiple_payments_and_multi_invoice_payment(self) -> None:
        # 15.3 topology:
        #   Contractual obligation OBL-1 (1,000,000)
        #     ├── Invoice A (Provisional 600,000)
        #     │     ├── Payment allocation 1 (Payment 1: 400,000)
        #     │     └── Payment allocation 2 (Payment 2: 200,000 of a 500,000 wire)
        #     └── Invoice B (Final 1,000,000 - 600,000 = 400,000 net; + 10,000 debit note, - 30,000 credit note = 380,000)
        #           └── Payment allocation 3 (Payment 2 remaining 300,000 of the same 500,000 wire)
        inv_a = build_provisional_invoice(
            invoice_id="INV-A",
            seller=SELLER,
            buyer=BUYER,
            invoice_date=date(2026, 7, 1),
            due_date=date(2026, 7, 10),
            currency="USD",
            line_items=(
                InvoiceLineItem(
                    line_item_id="A1",
                    kind=InvoiceLineKind.COMMODITY,
                    description="Provisional billing",
                    currency="USD",
                    gross_amount=Decimal("600000"),
                    obligation_id="OBL-1",
                ),
            ),
            linked_obligations=(ObligationLink(obligation_id="OBL-1", instrument_id="INST-1"),),
        )
        inv_b = build_final_invoice(
            invoice_id="INV-B",
            seller=SELLER,
            buyer=BUYER,
            invoice_date=date(2026, 8, 1),
            due_date=date(2026, 8, 10),
            currency="USD",
            prior_provisional_invoices=(inv_a,),
            line_items=(
                InvoiceLineItem(
                    line_item_id="B1",
                    kind=InvoiceLineKind.COMMODITY,
                    description="Final billing",
                    currency="USD",
                    gross_amount=Decimal("1000000"),
                    obligation_id="OBL-1",
                ),
            ),
            linked_obligations=(ObligationLink(obligation_id="OBL-1", instrument_id="INST-1"),),
        )
        cn = build_credit_note(
            invoice_id="CN-B",
            seller=SELLER,
            buyer=BUYER,
            invoice_date=date(2026, 8, 3),
            currency="USD",
            target_invoice_ids=("INV-B",),
            reason="Moisture credit",
            line_items=(
                InvoiceLineItem(
                    line_item_id="CN1",
                    kind=InvoiceLineKind.CREDIT,
                    description="Moisture adjustment",
                    currency="USD",
                    gross_amount=Decimal("30000"),
                ),
            ),
        )
        dn = build_debit_note(
            invoice_id="DN-B",
            seller=SELLER,
            buyer=BUYER,
            invoice_date=date(2026, 8, 4),
            currency="USD",
            target_invoice_ids=("INV-B",),
            reason="Surveyor fee",
            line_items=(
                InvoiceLineItem(
                    line_item_id="DN1",
                    kind=InvoiceLineKind.FEE,
                    description="Surveyor share",
                    currency="USD",
                    gross_amount=Decimal("10000"),
                ),
            ),
        )

        ledger = (
            InvoicingLedger()
            .with_obligation(
                ObligationRecord(
                    obligation_id="OBL-1",
                    instrument_id="INST-1",
                    currency="USD",
                    amount=Decimal("1000000"),
                )
            )
            .with_invoice(inv_a)
            .with_invoice(inv_b)
            .with_invoice(cn)
            .with_invoice(dn)
            .with_note_application(
                NoteApplication(
                    application_id="NA-1",
                    note_invoice_id="CN-B",
                    target_invoice_id="INV-B",
                    applied_amount=Decimal("30000"),
                    currency="USD",
                    application_date=date(2026, 8, 5),
                )
            )
            .with_note_application(
                NoteApplication(
                    application_id="NA-2",
                    note_invoice_id="DN-B",
                    target_invoice_id="INV-B",
                    applied_amount=Decimal("10000"),
                    currency="USD",
                    application_date=date(2026, 8, 5),
                )
            )
            .with_payment(
                PaymentRecord(
                    payment_id="PAY-1",
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=date(2026, 7, 9),
                    amount=Decimal("400000"),
                    currency="USD",
                )
            )
            .with_payment(
                PaymentRecord(
                    payment_id="PAY-2",
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=date(2026, 8, 8),
                    amount=Decimal("500000"),
                    currency="USD",
                )
            )
            .with_allocation(
                PaymentAllocation(
                    allocation_id="ALLOC-1",
                    payment_id="PAY-1",
                    invoice_id="INV-A",
                    allocated_amount=Decimal("400000"),
                    currency="USD",
                    allocation_date=date(2026, 7, 9),
                )
            )
            .with_allocation(
                PaymentAllocation(
                    allocation_id="ALLOC-2",
                    payment_id="PAY-2",
                    invoice_id="INV-A",
                    allocated_amount=Decimal("200000"),
                    currency="USD",
                    allocation_date=date(2026, 8, 8),
                )
            )
            .with_allocation(
                PaymentAllocation(
                    allocation_id="ALLOC-3",
                    payment_id="PAY-2",
                    invoice_id="INV-B",
                    allocated_amount=Decimal("300000"),
                    currency="USD",
                    allocation_date=date(2026, 8, 8),
                )
            )
        )

        # Zero duplicate obligations created despite 4 invoice records
        assert len(ledger.obligations) == 1

        bal_a = ledger.invoice_balance("INV-A")
        assert bal_a.outstanding_amount == Decimal("0")
        assert bal_a.payment_status is PaymentStatus.PAID
        assert len(bal_a.payment_ids) == 2

        bal_b = ledger.invoice_balance("INV-B")
        assert bal_b.adjusted_payable == Decimal("380000")
        assert bal_b.allocated_payments == Decimal("300000")
        assert bal_b.outstanding_amount == Decimal("80000")
        assert bal_b.payment_status is PaymentStatus.PARTIALLY_PAID

        # Single payment PAY-2 covers both INV-A (200k) and INV-B (300k)
        pay2 = ledger.payment_summary("PAY-2")
        assert pay2.total_allocated == Decimal("500000")
        assert pay2.unallocated_amount == Decimal("0")
        assert len(pay2.invoice_ids) == 2

        # Obligation summary sums provisional (600k) + final net (400k) = 1,000k (no double-counting!)
        obl = ledger.obligation_summary("OBL-1")
        assert obl.total_invoiced_amount == Decimal("1000000")
        assert obl.unbilled_amount == Decimal("0")
        assert obl.total_paid_amount == Decimal("900000")
        assert obl.remaining_unpaid_amount == Decimal("100000")

        # Over-allocating PAY-2 beyond 500,000 must raise ValueError
        with pytest.raises(ValueError, match="exceeds unallocated balance"):
            ledger.with_allocation(
                PaymentAllocation(
                    allocation_id="ALLOC-OVER",
                    payment_id="PAY-2",
                    invoice_id="INV-B",
                    allocated_amount=Decimal("1"),
                    currency="USD",
                    allocation_date=date(2026, 8, 9),
                )
            )

    def test_generate_invoice_from_existing_cashflows_does_not_duplicate_obligations(self) -> None:
        cf_commodity = CashFlow(
            cashflow_id="CF-COM-1",
            instrument_id="INST-PHYS-1",
            obligation_id="OBL-COM-1",
            cashflow_type=CashFlowType.DELIVERY_PAYMENT,
            amount=KnownAmount(value=Decimal("500000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 10, 20),
            payer=BUYER,
            receiver=SELLER,
        )
        cf_freight = CashFlow(
            cashflow_id="CF-FRT-1",
            instrument_id="INST-PHYS-1",
            obligation_id="OBL-FRT-1",
            cashflow_type=CashFlowType.FREIGHT,
            amount=KnownAmount(value=Decimal("40000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 10, 20),
            payer=BUYER,
            receiver=SELLER,
        )
        cf_rebate = CashFlow(
            cashflow_id="CF-REB-1",
            instrument_id="INST-PHYS-1",
            obligation_id="OBL-REB-1",
            cashflow_type=CashFlowType.REBATE,
            amount=KnownAmount(value=Decimal("10000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 10, 20),
            payer=SELLER,
            receiver=BUYER,
        )

        # Register existing cashflows in ledger BEFORE generating the invoice
        ledger = (
            InvoicingLedger()
            .with_cashflow_obligation(cf_commodity)
            .with_cashflow_obligation(cf_freight)
            .with_cashflow_obligation(cf_rebate)
        )
        assert len(ledger.obligations) == 3

        gen = generate_invoice_from_cashflows(
            (cf_commodity, cf_freight, cf_rebate),
            invoice_id="INV-CONS-CF-1",
            seller=SELLER,
            buyer=BUYER,
            invoice_date=date(2026, 10, 5),
            due_date=date(2026, 10, 20),
        )
        assert gen.created_duplicate_obligations is False
        assert gen.invoice.invoice_type is InvoiceType.CONSOLIDATED
        # 500,000 + 40,000 - 10,000 credit = 530,000
        assert gen.invoice.net_payable_amount == Decimal("530000")
        assert all(cf.metadata.invoice_reference is not None for cf in gen.linked_cashflows)
        assert gen.linked_cashflows[0].metadata.invoice_reference.invoice_id == gen.invoice.invoice_id

        # Registering the invoice into the ledger keeps obligations count strictly at 3
        ledger = ledger.with_invoice(gen.invoice)
        assert len(ledger.obligations) == 3
        assert ledger.obligation_summary("OBL-COM-1").total_invoiced_amount == Decimal("500000")
        assert ledger.obligation_summary("OBL-FRT-1").total_invoiced_amount == Decimal("40000")
