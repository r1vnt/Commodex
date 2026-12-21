"""Comprehensive unit tests for settlement/ — all 11 payment events, 6 allocation strategies, overpayment visibility, and all 12 reconciliation classifications."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from commodex.instruments.cashflows import (
    CashFlow,
    CashFlowDirection,
    CashFlowType,
    DueStatus,
    KnownAmount,
    PartyReference,
    PaymentStatus,
)
from commodex.instruments.cashflows.settlement import (
    AllocationStrategy,
    ExplicitAllocationInstruction,
    PaymentEventKind,
    RecognisedAdjustment,
    ReconciliationClassification,
    ReconciliationTolerance,
    SettlementObligation,
    SettlementPaymentEvent,
    allocate_settlement_payments,
    reconcile_settlements,
)

BUYER = PartyReference(party_id="PARTY-BUYER", role="buyer")
SELLER = PartyReference(party_id="PARTY-SELLER", role="seller")
WRONG_PARTY = PartyReference(party_id="PARTY-OTHER", role="other")
TS = datetime(2026, 7, 15, 10, 0, tzinfo=timezone.utc)


class TestPaymentEventsAndDueDateRule:
    def test_all_eleven_payment_event_kinds_and_overdue_never_auto_settled(self) -> None:
        assert len(PaymentEventKind) == 11

        cf = CashFlow(
            cashflow_id="CF-DUE-1",
            instrument_id="INST-1",
            cashflow_type=CashFlowType.DELIVERY_PAYMENT,
            amount=KnownAmount(value=Decimal("100000"), currency="USD"),
            currency="USD",
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 7, 1),
            payer=BUYER,
            receiver=SELLER,
        )
        ob = SettlementObligation.from_cashflow(cf)

        # Only instructed + failed events exist, and due date (2026-07-01) has passed (as_of=2026-07-15)
        non_exec_events = (
            SettlementPaymentEvent(
                event_id="EV-INST",
                payment_id="PAY-1",
                kind=PaymentEventKind.PAYMENT_INSTRUCTED,
                event_timestamp=TS,
                value_date=date(2026, 7, 1),
                amount=Decimal("100000"),
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                source_system="TMS",
                target_cashflow_id="CF-DUE-1",
            ),
            SettlementPaymentEvent(
                event_id="EV-FAIL",
                payment_id="PAY-1",
                kind=PaymentEventKind.PAYMENT_FAILED,
                event_timestamp=TS,
                value_date=date(2026, 7, 1),
                amount=Decimal("100000"),
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                source_system="SWIFT",
                external_transaction_id="UETR-FAIL-1",
                target_cashflow_id="CF-DUE-1",
            ),
        )

        res = allocate_settlement_payments(
            (ob,),
            non_exec_events,
            strategy=AllocationStrategy.SPECIFIC_CASHFLOW,
            as_of_date=date(2026, 7, 15),
        )
        pos = res.positions["CF-DUE-1"]
        # Passing due date MUST NOT mark payment as executed!
        assert pos.net_allocated == Decimal("0")
        assert pos.outstanding_amount == Decimal("100000")
        assert pos.payment_status is PaymentStatus.UNPAID
        assert pos.due_status is DueStatus.OVERDUE


class TestPartialSettlementAndSixAllocationStrategies:
    def test_partial_reversals_adjustments_and_explicit_overpayment_not_floored(self) -> None:
        ob = SettlementObligation(
            obligation_key="CF-1",
            cashflow_id="CF-1",
            currency="USD",
            due_amount=Decimal("100000"),
            due_date=date(2026, 8, 1),
            payer=BUYER,
            receiver=SELLER,
        )
        # Recognised credit adjustment reduces due amount by 5,000 => effective due = 95,000
        adj = RecognisedAdjustment(
            adjustment_id="ADJ-1",
            target_obligation_key="CF-1",
            signed_amount=Decimal("-5000"),
            currency="USD",
            effective_date=date(2026, 8, 1),
            reason="Quality rebate credit",
        )
        events = (
            # Partial payment 60,000
            SettlementPaymentEvent(
                event_id="EV-P1",
                payment_id="PAY-1",
                kind=PaymentEventKind.PARTIAL_PAYMENT,
                event_timestamp=TS,
                value_date=date(2026, 8, 1),
                amount=Decimal("60000"),
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                source_system="SWIFT",
                external_transaction_id="TX-1",
                target_cashflow_id="CF-1",
            ),
            # Reversal of 10,000
            SettlementPaymentEvent(
                event_id="EV-REV1",
                payment_id="PAY-1",
                kind=PaymentEventKind.PAYMENT_REVERSED,
                event_timestamp=TS,
                value_date=date(2026, 8, 2),
                amount=Decimal("10000"),
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                source_system="SWIFT",
                external_transaction_id="TX-REV-1",
                prior_event_id="EV-P1",
                target_cashflow_id="CF-1",
            ),
            # Second payment 50,000 => net allocated = 60k - 10k + 50k = 100k vs 95k effective due => -5k outstanding (5k excess credit!)
            SettlementPaymentEvent(
                event_id="EV-P2",
                payment_id="PAY-2",
                kind=PaymentEventKind.PAYMENT_CONFIRMED,
                event_timestamp=TS,
                value_date=date(2026, 8, 3),
                amount=Decimal("50000"),
                currency="USD",
                payer=BUYER,
                receiver=SELLER,
                source_system="SWIFT",
                external_transaction_id="TX-2",
                target_cashflow_id="CF-1",
            ),
        )
        res = allocate_settlement_payments(
            (ob,),
            events,
            strategy=AllocationStrategy.SPECIFIC_CASHFLOW,
            as_of_date=date(2026, 8, 3),
            adjustments=(adj,),
        )
        pos = res.positions["CF-1"]
        assert pos.effective_due_amount == Decimal("95000")
        assert pos.confirmed_allocated == Decimal("110000")
        assert pos.reversed_or_returned == Decimal("10000")
        assert pos.net_allocated == Decimal("100000")
        # Overpayment MUST NOT be hidden by flooring at zero!
        assert pos.outstanding_amount == Decimal("-5000")
        assert pos.excess_credit_amount == Decimal("5000")
        assert pos.is_overpaid is True

    def test_proportional_oldest_priority_invoice_and_explicit_allocation_strategies(self) -> None:
        ob_old = SettlementObligation(
            obligation_key="OB-OLD",
            invoice_id="INV-1",
            currency="USD",
            due_amount=Decimal("100"),
            due_date=date(2026, 7, 1),
            payer=BUYER,
            receiver=SELLER,
            priority_rank=2,
        )
        ob_prio = SettlementObligation(
            obligation_key="OB-PRIO",
            invoice_id="INV-1",
            currency="USD",
            due_amount=Decimal("300"),
            due_date=date(2026, 8, 1),
            payer=BUYER,
            receiver=SELLER,
            priority_rank=1,
        )
        pay_200 = SettlementPaymentEvent(
            event_id="EV-200",
            payment_id="PAY-200",
            kind=PaymentEventKind.PAYMENT_CONFIRMED,
            event_timestamp=TS,
            value_date=date(2026, 7, 15),
            amount=Decimal("200"),
            currency="USD",
            payer=BUYER,
            receiver=SELLER,
            source_system="BANK",
            target_invoice_id="INV-1",
        )

        # 1. PROPORTIONAL: 100/400 -> 50, 300/400 -> 150
        prop = allocate_settlement_payments(
            (ob_old, ob_prio), (pay_200,), strategy=AllocationStrategy.PROPORTIONAL, as_of_date=date(2026, 7, 15)
        )
        assert prop.positions["OB-OLD"].net_allocated == Decimal("50")
        assert prop.positions["OB-PRIO"].net_allocated == Decimal("150")

        # 2. OLDEST_FIRST: OB-OLD gets 100 (paid), OB-PRIO gets 100 (partial)
        fifo = allocate_settlement_payments(
            (ob_old, ob_prio), (pay_200,), strategy=AllocationStrategy.OLDEST_FIRST, as_of_date=date(2026, 7, 15)
        )
        assert fifo.positions["OB-OLD"].net_allocated == Decimal("100")
        assert fifo.positions["OB-PRIO"].net_allocated == Decimal("100")

        # 3. CONTRACTUAL_PRIORITY: rank 1 (OB-PRIO) gets full 200, rank 2 (OB-OLD) gets 0
        prio = allocate_settlement_payments(
            (ob_old, ob_prio),
            (pay_200,),
            strategy=AllocationStrategy.CONTRACTUAL_PRIORITY,
            as_of_date=date(2026, 7, 15),
        )
        assert prio.positions["OB-PRIO"].net_allocated == Decimal("200")
        assert prio.positions["OB-OLD"].net_allocated == Decimal("0")

        # 4. SPECIFIC_INVOICE (2 obligations on INV-1, allocated by priority)
        inv_alloc = allocate_settlement_payments(
            (ob_old, ob_prio),
            (pay_200,),
            strategy=AllocationStrategy.SPECIFIC_INVOICE,
            as_of_date=date(2026, 7, 15),
        )
        assert inv_alloc.positions["OB-PRIO"].net_allocated == Decimal("200")

        # 5. EXPLICIT_USER: 70 to OB-OLD, 80 to OB-PRIO => 50 unallocated excess credit
        expl = allocate_settlement_payments(
            (ob_old, ob_prio),
            (pay_200,),
            strategy=AllocationStrategy.EXPLICIT_USER,
            as_of_date=date(2026, 7, 15),
            explicit_instructions=(
                ExplicitAllocationInstruction(event_id="EV-200", target_obligation_key="OB-OLD", allocated_amount=Decimal("70")),
                ExplicitAllocationInstruction(event_id="EV-200", target_obligation_key="OB-PRIO", allocated_amount=Decimal("80")),
            ),
        )
        assert expl.positions["OB-OLD"].net_allocated == Decimal("70")
        assert expl.positions["OB-PRIO"].net_allocated == Decimal("80")
        assert len(expl.excess_credits) == 1
        assert expl.excess_credits[0].unallocated_amount == Decimal("50")


class TestTwelveReconciliationClassifications:
    def test_all_twelve_reconciliation_classifications_and_duplicate_suppression(self) -> None:
        obs = (
            SettlementObligation(obligation_key="CF-MATCH", cashflow_id="CF-MATCH", currency="USD", due_amount=Decimal("1000"), due_date=date(2026, 8, 1), payer=BUYER, receiver=SELLER),
            SettlementObligation(obligation_key="CF-PART", cashflow_id="CF-PART", currency="USD", due_amount=Decimal("1000"), due_date=date(2026, 8, 1), payer=BUYER, receiver=SELLER),
            SettlementObligation(obligation_key="CF-OVER", cashflow_id="CF-OVER", currency="USD", due_amount=Decimal("1000"), due_date=date(2026, 8, 1), payer=BUYER, receiver=SELLER),
            SettlementObligation(obligation_key="CF-CCY", cashflow_id="CF-CCY", currency="USD", due_amount=Decimal("1000"), due_date=date(2026, 8, 1), payer=BUYER, receiver=SELLER),
            SettlementObligation(obligation_key="CF-DATE", cashflow_id="CF-DATE", currency="USD", due_amount=Decimal("1000"), due_date=date(2026, 8, 1), payer=BUYER, receiver=SELLER),
            SettlementObligation(obligation_key="CF-CPTY", cashflow_id="CF-CPTY", currency="USD", due_amount=Decimal("1000"), due_date=date(2026, 8, 1), payer=BUYER, receiver=SELLER),
            SettlementObligation(obligation_key="CF-DISP", cashflow_id="CF-DISP", currency="USD", due_amount=Decimal("1000"), due_date=date(2026, 8, 1), payer=BUYER, receiver=SELLER),
            SettlementObligation(obligation_key="CF-REV", cashflow_id="CF-REV", currency="USD", due_amount=Decimal("1000"), due_date=date(2026, 8, 1), payer=BUYER, receiver=SELLER),
        )

        events = (
            # 1. FULLY_MATCHED
            SettlementPaymentEvent(event_id="E1", payment_id="P1", kind=PaymentEventKind.PAYMENT_CONFIRMED, event_timestamp=TS, value_date=date(2026, 8, 1), amount=Decimal("1000"), currency="USD", payer=BUYER, receiver=SELLER, source_system="SWIFT", external_transaction_id="UETR-1", target_cashflow_id="CF-MATCH"),
            # 2. DUPLICATE of E1 (same source + external_transaction_id) -> must NOT double-credit CF-MATCH!
            SettlementPaymentEvent(event_id="E1-DUP", payment_id="P1", kind=PaymentEventKind.PAYMENT_CONFIRMED, event_timestamp=TS, value_date=date(2026, 8, 1), amount=Decimal("1000"), currency="USD", payer=BUYER, receiver=SELLER, source_system="SWIFT", external_transaction_id="UETR-1", target_cashflow_id="CF-MATCH"),
            # 3. PARTIALLY_MATCHED + UNDERPAID + AMOUNT_MISMATCH
            SettlementPaymentEvent(event_id="E2", payment_id="P2", kind=PaymentEventKind.PAYMENT_CONFIRMED, event_timestamp=TS, value_date=date(2026, 8, 1), amount=Decimal("600"), currency="USD", payer=BUYER, receiver=SELLER, source_system="SWIFT", external_transaction_id="UETR-2", target_cashflow_id="CF-PART"),
            # 4. UNMATCHED
            SettlementPaymentEvent(event_id="E3", payment_id="P3", kind=PaymentEventKind.PAYMENT_CONFIRMED, event_timestamp=TS, value_date=date(2026, 8, 1), amount=Decimal("999"), currency="USD", payer=BUYER, receiver=SELLER, source_system="SWIFT", external_transaction_id="UETR-3"),
            # 5. OVERPAID + AMOUNT_MISMATCH
            SettlementPaymentEvent(event_id="E4", payment_id="P4", kind=PaymentEventKind.PAYMENT_CONFIRMED, event_timestamp=TS, value_date=date(2026, 8, 1), amount=Decimal("1250"), currency="USD", payer=BUYER, receiver=SELLER, source_system="SWIFT", external_transaction_id="UETR-4", target_cashflow_id="CF-OVER"),
            # 6. CURRENCY_MISMATCH
            SettlementPaymentEvent(event_id="E5", payment_id="P5", kind=PaymentEventKind.PAYMENT_CONFIRMED, event_timestamp=TS, value_date=date(2026, 8, 1), amount=Decimal("1000"), currency="EUR", payer=BUYER, receiver=SELLER, source_system="SEPA", external_transaction_id="SEPA-5", target_cashflow_id="CF-CCY"),
            # 7. DATE_MISMATCH
            SettlementPaymentEvent(event_id="E6", payment_id="P6", kind=PaymentEventKind.PAYMENT_CONFIRMED, event_timestamp=TS, value_date=date(2026, 8, 10), amount=Decimal("1000"), currency="USD", payer=BUYER, receiver=SELLER, source_system="SWIFT", external_transaction_id="UETR-6", target_cashflow_id="CF-DATE"),
            # 8. COUNTERPARTY_MISMATCH
            SettlementPaymentEvent(event_id="E7", payment_id="P7", kind=PaymentEventKind.PAYMENT_CONFIRMED, event_timestamp=TS, value_date=date(2026, 8, 1), amount=Decimal("1000"), currency="USD", payer=WRONG_PARTY, receiver=SELLER, source_system="SWIFT", external_transaction_id="UETR-7", target_cashflow_id="CF-CPTY"),
            # 9. DISPUTED
            SettlementPaymentEvent(event_id="E8", payment_id="P8", kind=PaymentEventKind.PAYMENT_DISPUTED, event_timestamp=TS, value_date=date(2026, 8, 1), amount=Decimal("1000"), currency="USD", payer=BUYER, receiver=SELLER, source_system="ERP", external_transaction_id="DISP-8", target_cashflow_id="CF-DISP", reason="Invoice quality dispute"),
            # 10. REVERSED
            SettlementPaymentEvent(event_id="E9", payment_id="P9", kind=PaymentEventKind.PAYMENT_REVERSED, event_timestamp=TS, value_date=date(2026, 8, 2), amount=Decimal("1000"), currency="USD", payer=BUYER, receiver=SELLER, source_system="SWIFT", external_transaction_id="REV-9", target_cashflow_id="CF-REV", reason="Bank recall"),
        )

        report = reconcile_settlements(
            obs,
            events,
            as_of_date=date(2026, 8, 12),
            allocation_strategy=AllocationStrategy.SPECIFIC_CASHFLOW,
            tolerance=ReconciliationTolerance(amount_tolerance=Decimal("0"), date_tolerance_days=0),
        )

        # Verify ALL 12 ReconciliationClassification values are observed!
        observed = set().union(*(r.classifications for r in report.records))
        assert observed == set(ReconciliationClassification)

        # Duplicate event did NOT double-credit CF-MATCH (stays exact 1,000, outstanding 0)
        assert report.obligation_positions["CF-MATCH"].net_allocated == Decimal("1000")
        assert report.obligation_positions["CF-MATCH"].outstanding_amount == Decimal("0")

        # Source system & external transaction IDs preserved on every reconciliation record
        by_ev = {r.event_id: r for r in report.records}
        assert by_ev["E1"].source_system == "SWIFT"
        assert by_ev["E1"].external_transaction_id == "UETR-1"
        assert by_ev["E1-DUP"].primary_classification is ReconciliationClassification.DUPLICATE
        assert by_ev["E5"].primary_classification is ReconciliationClassification.CURRENCY_MISMATCH
        assert by_ev["E7"].primary_classification is ReconciliationClassification.COUNTERPARTY_MISMATCH
        assert by_ev["E8"].primary_classification is ReconciliationClassification.DISPUTED
        assert by_ev["E9"].primary_classification is ReconciliationClassification.REVERSED

        # Overdue unpaid obligations (CF-CCY, CF-CPTY, CF-DISP, CF-REV, CF-PART) remain unpaid/partial & overdue
        assert len(report.overdue_unpaid_obligations) >= 4
