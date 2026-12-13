from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.core.conventions.settlement import SettlementPeriod
from commodex.instruments.lifecycle import delivery, payments, settlement, termination as t
from commodex.instruments.lifecycle.enums import LifecycleEventType


END = date(2027, 1, 10)
BEFORE = END - timedelta(days=1)
AFTER = END + timedelta(days=1)
TERMS = dict(contract_id="C", payer_id="BUY", receiver_id="SELL", due_date=AFTER,
             convention_id="TEST", reference_version="1")
CASH = t.CashObligation(**TERMS, obligation_id="PAY", amount=100, currency="USD")
PHYSICAL = t.PhysicalObligation(
    **TERMS, obligation_id="DEL", commodity_id="OIL", delivery_location="HUB",
    delivery_period=SettlementPeriod(END, AFTER), quantity=20, quantity_unit="tonne",
)


def state(*obligations):
    return t.TerminationState(instrument_id="I", contract_id="C", contractual_end=END,
                              obligations=obligations)


def evidence(key, at=END):
    return dict(record_id=key, occurred_at=at, source_id="ops")


def test_natural_termination_does_not_complete_open_obligations():
    original = state(CASH, PHYSICAL)
    with pytest.raises(ValueError, match="contractual end"):
        t.natural_termination(original, **evidence("EARLY", BEFORE))
    ended = t.natural_termination(original, **evidence("END"))
    assert ended.event.event_type == LifecycleEventType.NATURAL_TERMINATION
    assert original.records == ()
    assert ended.state.is_terminated and not ended.state.is_complete
    assert ended.state.residual_obligations == (CASH, PHYSICAL)
    with pytest.raises(ValueError, match="residual"):
        t.complete_contract(ended.state, **evidence("DONE"))
    with pytest.raises(ValueError, match="completion"):
        t.archive_contract(ended.state, **evidence("ARCHIVE"))
    with pytest.raises(ValueError, match="already terminated"):
        t.cancel_contract(ended.state, rule_reference="R", **evidence("CANCEL"))


@pytest.mark.parametrize("action,terms,kind", [
    (t.early_termination, {"provision_reference": "P"}, "early"),
    (t.mutual_termination, {"agreement_reference": "AGREEMENT"}, "mutual"),
    (t.cancel_contract, {"rule_reference": "VENUE"}, "cancellation"),
    (t.record_default_termination, {"default_outcome_reference": "OUTCOME"}, "default"),
    (t.automatic_termination, {"condition_reference": "TRIGGER", "condition_satisfied": True}, "automatic"),
    (t.record_replacement, {"replacement_contract_id": "NEW", "agreement_reference": "LINK"}, "replacement"),
])
def test_explicit_mechanisms_preserve_residuals(action, terms, kind):
    result = action(state(CASH), **terms, **evidence("T", BEFORE))
    assert result.record.kind == kind
    assert result.event.payload["termination_event_kind"] == kind
    assert t.get_residual_obligations(result.state) == (CASH,)
    assert not t.can_complete(result.state)


def test_partial_termination_is_cumulative_without_scaling_accrued_payments():
    first = t.partial_termination(state(CASH), fraction=Decimal(".25"), agreement_reference="A",
                                  **evidence("1", BEFORE)).state
    second = t.partial_termination(first, fraction=Decimal(".50"), agreement_reference="B",
                                   **evidence("2")).state
    assert second.remaining_fraction == Decimal(".25")
    assert second.status == t.TerminationStatus.PARTIALLY_TERMINATED
    assert second.residual_obligations[0].amount == 100
    paid = t.confirm_discharge(second, obligation_id="PAY", evidence_reference="BANK",
                               **evidence("PAID")).state
    assert not paid.residual_obligations and not t.can_complete(paid)
    with pytest.raises(ValueError, match="remainder"):
        t.partial_termination(second, fraction=Decimal(".25"), agreement_reference="C", **evidence("3"))
    assert t.natural_termination(second, **evidence("END")).state.is_terminated


def test_close_out_uses_supplied_amount_and_only_explicit_replacements():
    ended = t.record_default_termination(state(CASH, PHYSICAL), default_outcome_reference="EXT",
                                         **evidence("DEFAULT")).state
    close = replace(CASH, obligation_id="CO", amount=Decimal("7.35"))
    terms = dict(close_out_reference="STATEMENT", replaced_obligation_ids=["PAY"],
                 crystallised_obligations=[close])
    result = t.record_close_out(ended, **terms, **evidence("FINAL"))
    terms["crystallised_obligations"].clear()
    assert result.state.residual_obligations == (PHYSICAL, close)
    assert ended.residual_obligations == (CASH, PHYSICAL)
    with pytest.raises(ValueError, match="already recorded"):
        t.record_close_out(result.state, **terms, **evidence("OTHER"))
    with pytest.raises(KeyError):
        t.confirm_discharge(result.state, obligation_id="PAY", evidence_reference="BANK",
                            **evidence("PAID"))


def test_settlement_payment_failure_retry_and_archival():
    snapshot = settlement.record_cash_settlement(
        settlement.SettlementState(instrument_id="I"), record_id="SETTLE",
        dates=settlement.SettlementDateSchedule(settlement_due_date=AFTER),
        cash_obligations=[CASH], source_id="ops",
    ).state
    initial = t.termination_from_settlement(snapshot, contract_id="C", contractual_end=END)
    with pytest.raises(LookupError, match="evidence"):
        t.termination_from_settlement(snapshot, contract_id="UNKNOWN")
    ended = t.natural_termination(initial, **evidence("END")).state
    pending = payments.payment_state_from_settlement(snapshot)
    failed = payments.record_payment_failure(pending, obligation_id="PAY", reason="Rejected",
                                             **evidence("FAIL")).state
    with pytest.raises(ValueError, match="open"):
        t.confirm_payment_discharge(ended, failed, obligation_id="PAY", evidence_reference="BANK",
                                    **evidence("DISCHARGE"))
    assert [r.kind for r in ended.records] == ["natural"]
    paid = payments.confirm_payment(failed, obligation_id="PAY", amount=100,
                                    **evidence("RETRY", AFTER)).state
    with pytest.raises(ValueError, match="open"):
        t.confirm_payment_discharge(ended, paid, obligation_id="PAY", evidence_reference="BANK",
                                    **evidence("PREMATURE"))
    cleared = t.confirm_payment_discharge(ended, paid, obligation_id="PAY", evidence_reference="BANK",
                                          **evidence("DISCHARGE", AFTER)).state
    assert t.can_complete(cleared)
    done = t.complete_contract(cleared, **evidence("DONE", AFTER)).state
    archived = t.archive_contract(done, **evidence("ARCHIVE", AFTER)).state
    assert archived.status == t.TerminationStatus.ARCHIVED and archived.is_complete
    assert len(archived.records) == 4
    with pytest.raises(ValueError, match="archived"):
        t.complete_contract(archived, **evidence("MORE", AFTER))


def test_residual_delivery_requires_confirmed_completion():
    ended = t.mutual_termination(state(PHYSICAL), agreement_reference="M", **evidence("END")).state
    planned = delivery.DeliveryObligationState(obligation_id="DEL", instrument_id="I",
                                                contracted_quantity=20, quantity_unit="tonne")
    with pytest.raises(ValueError, match="not complete"):
        t.confirm_delivery_discharge(ended, planned, evidence_reference="PORT", **evidence("EARLY"))
    received = delivery.record_discrete_delivery(
        planned, delivery_id="SHIP", quantity=20, quantity_unit="tonne", delivered_at=AFTER,
        delivery_location="HUB", accepted_quantity=20, source_id="port",
    ).state
    done = delivery.complete_delivery(received, completed_at=AFTER, source_id="port").state
    wrong = replace(done, records=[replace(done.records[0], delivery_location="OTHER")])
    with pytest.raises(ValueError, match="location"):
        t.confirm_delivery_discharge(ended, wrong, evidence_reference="PORT", **evidence("BAD", AFTER))
    cleared = t.confirm_delivery_discharge(ended, done, evidence_reference="PORT",
                                           **evidence("DELIVERED", AFTER)).state
    assert t.can_complete(cleared)


def test_evidence_and_identity_guards():
    with pytest.raises(ValueError, match="trigger"):
        t.automatic_termination(state(), condition_reference="REF", condition_satisfied=False,
                                **evidence("A"))
    with pytest.raises(ValueError, match="evidence"):
        t.record_default_termination(state(), default_outcome_reference=None, **evidence("D"))
    with pytest.raises(ValueError, match="itself"):
        t.record_replacement(state(), replacement_contract_id="C", agreement_reference="S",
                             **evidence("R"))
    with pytest.raises(ValueError, match="another contract"):
        state(replace(CASH, contract_id="OTHER"))
    with pytest.raises(ValueError, match="Duplicate obligation"):
        state(CASH, CASH)


def test_dated_history_rejects_replays_and_backdating():
    at = datetime(2027, 1, 10, 16, tzinfo=UTC)
    original = replace(state(), contractual_end=at)
    ended = t.natural_termination(original, **evidence("END", at)).state
    with pytest.raises(ValueError, match="Duplicate"):
        t.complete_contract(ended, **evidence("END", at))
    with pytest.raises(ValueError, match="chronological"):
        t.complete_contract(ended, **evidence("DONE", at - timedelta(seconds=1)))
    with pytest.raises(TypeError, match="implicitly"):
        t.complete_contract(ended, **evidence("DONE"))
