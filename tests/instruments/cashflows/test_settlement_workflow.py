"""Tests for payment records, instructions, allocation queries, partial payments, outstanding, failures and reversals."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import PartyReference
from commodex.instruments.cashflows.exceptions import PaymentReconciliationError
from commodex.instruments.cashflows.settlement import (
    AllocationStrategy,
    PaymentEventKind,
    PaymentLifecycleState,
    SettlementObligation,
    SettlementPaymentEvent,
    ageing_ladder,
    allocate_settlement_payments,
    allocation_totals,
    allocations_by_event,
    build_payment_records,
    check_allocation_integrity,
    explicit_allocation_plan,
    failed_payments,
    instructed_event,
    instruction_status,
    instructions_for,
    link_reversals,
    outstanding_by_counterparty,
    overpaid_positions,
    partially_paid,
    payment_history,
    records_in_state,
    reversal_issues,
    reverse_payment,
    unretried_failures,
)

BUYER = PartyReference(party_id="BUYER", role="payer")
SELLER = PartyReference(party_id="SELLER", role="receiver")
T0 = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
AS_OF = date(2026, 9, 15)


def _ev(eid: str, pid: str, kind: PaymentEventKind, amount: str, minutes: int = 0, **kw) -> SettlementPaymentEvent:
    base = dict(
        event_id=eid, payment_id=pid, kind=kind, event_timestamp=T0 + timedelta(minutes=minutes),
        amount=Decimal(amount), currency="USD", payer=BUYER, receiver=SELLER, source_system="SWIFT",
    )
    base.update(kw)
    return SettlementPaymentEvent(**base)


def _ob(key: str, amount: str, due: date | None, **kw) -> SettlementObligation:
    return SettlementObligation(obligation_key=key, cashflow_id=key, currency="USD", due_amount=Decimal(amount),
                                due_date=due, payer=BUYER, receiver=SELLER, **kw)


K = PaymentEventKind


class TestPaymentRecords:
    def test_states_follow_the_event_stream(self) -> None:
        records = build_payment_records([
            _ev("a1", "P-A", K.PAYMENT_INSTRUCTED, "100", 0),
            _ev("a2", "P-A", K.PARTIAL_PAYMENT, "40", 5),
            _ev("b1", "P-B", K.PAYMENT_INITIATED, "50", 1),
            _ev("c1", "P-C", K.PAYMENT_INITIATED, "50", 2),
            _ev("c2", "P-C", K.PAYMENT_REJECTED, "50", 3, reason="bad IBAN"),
            _ev("d1", "P-D", K.PAYMENT_CONFIRMED, "70", 4),
            _ev("d2", "P-D", K.PAYMENT_RETURNED, "70", 9),
            _ev("e1", "P-E", K.PAYMENT_CANCELLED, "10", 6),
        ])
        states = {str(pid): r.state for pid, r in records.items()}
        assert states == {
            "P-A": PaymentLifecycleState.PARTIALLY_SETTLED, "P-B": PaymentLifecycleState.PENDING,
            "P-C": PaymentLifecycleState.FAILED, "P-D": PaymentLifecycleState.REVERSED,
            "P-E": PaymentLifecycleState.CANCELLED,
        }
        a = records["P-A"]
        assert (a.net_amount, a.remaining_to_settle) == (Decimal("40"), Decimal("60"))
        assert records["P-C"].failure_reason == "bad IBAN"
        assert [str(r.payment_id) for r in records_in_state(records, "failed", "reversed")] == ["P-C", "P-D"]

    def test_events_of_one_payment_must_share_parties_and_currency(self) -> None:
        with pytest.raises(PaymentReconciliationError, match="currency"):
            build_payment_records([_ev("x1", "P", K.PAYMENT_INITIATED, "1"),
                                   _ev("x2", "P", K.PAYMENT_CONFIRMED, "1", 1, currency="EUR")])
        with pytest.raises(PaymentReconciliationError, match="Duplicate"):
            build_payment_records([_ev("x1", "P", K.PAYMENT_INITIATED, "1"), _ev("x1", "Q", K.PAYMENT_INITIATED, "1")])


class TestInstructions:
    def test_instructions_cover_only_what_is_outstanding_and_track_progress(self) -> None:
        obs = [_ob("CF-1", "1000", date(2026, 8, 1)), _ob("CF-2", "500", date(2026, 8, 1))]
        result = allocate_settlement_payments(
            obs, [_ev("p1", "P-1", K.PAYMENT_CONFIRMED, "1000", target_cashflow_id="CF-1")],
            strategy=AllocationStrategy.SPECIFIC_CASHFLOW, as_of_date=AS_OF,
        )
        (ins,) = instructions_for(obs, result)
        assert (ins.obligation_key, ins.amount, ins.value_date) == ("CF-2", Decimal("500"), date(2026, 8, 1))
        event = instructed_event(ins, event_timestamp=T0, source_system="TMS")
        assert event.kind is K.PAYMENT_INSTRUCTED and str(event.target_cashflow_id) == "CF-2"
        records = build_payment_records([event, _ev("p2", str(ins.payment_id), K.PARTIAL_PAYMENT, "200", 10)])
        progress = instruction_status([ins], records, as_of=AS_OF)[ins.instruction_id]
        assert progress.state is PaymentLifecycleState.PARTIALLY_SETTLED
        assert (progress.remaining_amount, progress.is_late) == (Decimal("300"), True)

    def test_missing_value_date_raises(self) -> None:
        with pytest.raises(ValueError, match="no due date"):
            instructions_for([_ob("CF-1", "10", None)])


class TestAllocationQueriesAndPartialPayments:
    def _result(self):
        obs = [_ob("CF-1", "1000", date(2026, 8, 1)), _ob("CF-2", "500", date(2026, 9, 1))]
        events = [
            _ev("p1", "P-1", K.PAYMENT_CONFIRMED, "300", 0, target_cashflow_id="CF-1"),
            _ev("p2", "P-2", K.PAYMENT_CONFIRMED, "200", 5, target_cashflow_id="CF-1"),
            _ev("r2", "P-2", K.PAYMENT_REVERSED, "200", 9, prior_event_id="p2"),
            _ev("p3", "P-3", K.PAYMENT_CONFIRMED, "600", 12, target_cashflow_id="CF-2"),
        ]
        return obs, allocate_settlement_payments(obs, events, strategy=AllocationStrategy.SPECIFIC_CASHFLOW,
                                                 as_of_date=AS_OF)

    def test_integrity_totals_and_indexes(self) -> None:
        _, result = self._result()
        assert check_allocation_integrity(result) == ()
        assert allocation_totals(result)["USD"] == (Decimal("1100"), Decimal("200"), Decimal("0"))
        assert [e.signed_amount for e in allocations_by_event(result)["r2"]] == [Decimal("-200")]

    def test_integrity_detects_tampered_position(self) -> None:
        import dataclasses
        _, result = self._result()
        bad = dict(result.positions)
        bad["CF-1"] = dataclasses.replace(bad["CF-1"], outstanding_amount=Decimal("0"))
        issues = check_allocation_integrity(dataclasses.replace(result, positions=bad))
        assert any("CF-1: outstanding_amount" in i for i in issues)

    def test_history_shows_running_balance(self) -> None:
        _, result = self._result()
        hist = payment_history(result, "CF-1")
        assert [s.balance_after for s in hist.steps] == [Decimal("700"), Decimal("500"), Decimal("700")]
        assert (hist.receipt_count, hist.paid_ratio) == (2, Decimal("0.3"))
        assert [h.obligation_key for h in partially_paid(result)] == ["CF-1"]
        with pytest.raises(KeyError):
            payment_history(result, "NOPE")

    def test_outstanding_and_ageing_keep_overpaid_separate(self) -> None:
        obs, result = self._result()
        (bal,) = outstanding_by_counterparty(obs, result)
        assert (bal.outstanding, bal.overpaid) == (Decimal("700"), Decimal("100"))
        assert [p.obligation_key for p in overpaid_positions(result)] == ["CF-2"]
        ladder = {b.label: b.amount for b in ageing_ladder(result)["USD"]}
        assert ladder == {"current": 0, "1-30": 0, "31-60": Decimal("700"), "61-90": 0, "90+": 0, "undated": 0}
        with pytest.raises(ValueError):
            ageing_ladder(result, bounds=(60, 30))

    def test_explicit_plan_is_sorted_and_drops_zero(self) -> None:
        plan = explicit_allocation_plan("p1", {"CF-2": "5", "CF-1": "3", "CF-3": 0})
        assert [(i.target_obligation_key, i.allocated_amount) for i in plan] == [("CF-1", 3), ("CF-2", 5)]


class TestFailuresAndReversals:
    def test_failure_retried_by_later_payment(self) -> None:
        events = [
            _ev("f1", "P-1", K.PAYMENT_INSTRUCTED, "100", 0, target_cashflow_id="CF-1"),
            _ev("f2", "P-1", K.PAYMENT_FAILED, "100", 1, reason="insufficient funds"),
            _ev("g1", "P-2", K.PAYMENT_FAILED, "50", 2, target_cashflow_id="CF-9"),
            _ev("h1", "P-3", K.PAYMENT_CONFIRMED, "100", 5, target_cashflow_id="CF-1"),
        ]
        fails = failed_payments(events)
        assert [(str(f.payment_id), f.retried_by) for f in fails] == [("P-1", ("P-3",)), ("P-2", ())]
        assert fails[0].reason == "insufficient funds" and fails[0].attempted_amount == Decimal("100")
        assert [str(f.payment_id) for f in unretried_failures(events)] == ["P-2"]

    def test_reverse_payment_links_and_validates(self) -> None:
        original = _ev("c1", "P-1", K.PAYMENT_CONFIRMED, "100", 0, target_cashflow_id="CF-1")
        rev = reverse_payment(original, event_id="rv1", event_timestamp=T0 + timedelta(hours=1), amount="40")
        assert (rev.prior_event_id, rev.payment_id, rev.target_cashflow_id) == ("c1", original.payment_id, "CF-1")
        with pytest.raises(PaymentReconciliationError):
            reverse_payment(original, event_id="rv2", event_timestamp=T0, amount="101")
        with pytest.raises(PaymentReconciliationError):
            reverse_payment(_ev("i1", "P-9", K.PAYMENT_INITIATED, "5"), event_id="rv3", event_timestamp=T0)

    def test_links_and_issues(self) -> None:
        events = [
            _ev("c1", "P-1", K.PAYMENT_CONFIRMED, "100", 0),
            _ev("r1", "P-1", K.PAYMENT_REVERSED, "60", 1),
            _ev("r2", "P-1", K.PAYMENT_RETURNED, "60", 2),
            _ev("r3", "P-2", K.PAYMENT_REVERSED, "10", 3),
            _ev("i1", "P-3", K.PAYMENT_INITIATED, "10", 4),
            _ev("r4", "P-3", K.PAYMENT_REVERSED, "10", 5, prior_event_id="i1"),
        ]
        links = {l.reversal.event_id: l for l in link_reversals(events)}
        assert links["r1"].linked_by == "payment_id" and not links["r1"].is_full
        assert links["r3"].is_orphan
        codes = [(i.event_id, i.code) for i in reversal_issues(events)]
        assert codes == [("r2", "exceeds_original"), ("r3", "orphan"), ("r4", "prior_not_executed")]
