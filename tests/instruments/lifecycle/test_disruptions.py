from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions.delivery import DeliveryNominationConvention
from commodex.core.conventions.settlement.exceptions_policy import (
    DisruptionEvent, DisruptionRule, SettlementExceptionsPolicy,
)
from commodex.instruments.lifecycle import disruptions as d, payments as p
from commodex.instruments.lifecycle.delivery.types import DeliveryObligationState, DeliveryRecord
from commodex.instruments.lifecycle.fixing.types import FixingState, ScheduledFixingSlot
from commodex.instruments.lifecycle.nominations import NominationState, submit_initial_nomination
from commodex.instruments.lifecycle.trading.trading_status import TradingLifecycleRecord
from commodex.instruments.lifecycle.types import LifecycleEvent, LifecycleSchedule

TODAY = date(2027, 2, 10)
NEXT = date(2027, 2, 11)


def report(kind, action, *, rule=None, facts=None, **scope):
    return d.DisruptionCase(
        instrument_id="I", source_id="operator", evidence_reference="notice",
        policy=SettlementExceptionsPolicy(
            policy_id="P", rules=(DisruptionRule(disruption=kind, action=action, **(rule or {})),),
        ),
        facts=DisruptionEvent(event_id="D", contract_id="C", disruption=kind,
                              occurred_on=TODAY, reason="reported", **(facts or {})),
        **scope,
    )


def schedule():
    event = LifecycleEvent(event_id="E", instrument_id="I", event_type="fixing",
                           status="scheduled", scheduled_at=TODAY, calendar_id="CAL",
                           payload={"benchmark_id": "B"})
    return LifecycleSchedule(schedule_id="S", lifecycle_id="L", instrument_id="I", events=(event,))


def test_closure():
    case = report("exchange_closure", "adjust_calendar", affected_event_ids=("E",),
                  rule={"calendar_id": "CAL"}, facts={"adjusted_date": NEXT})
    result = d.apply_market_closure(case, schedule())
    assert result.original_schedule.events[0].scheduled_at == TODAY
    event = result.amended_schedule.events[0]
    assert event.scheduled_at == NEXT and event.supersedes_event_id == "E"
    assert event.payload["disruption_evidence"]["policy_id"] == "P"
    with pytest.raises(ValueError):
        d.apply_market_closure(replace(case, instrument_id="other"), schedule())


def test_defer():
    case = report("exchange_closure", "defer", affected_event_ids=("E",))
    result = d.apply_market_closure(case, schedule())
    assert result.amended_schedule.events[0].status == "deferred"
    with pytest.raises(ValueError):
        d.postpone_events(replace(case, permanent=True), schedule())
    recovery = d.record_recovery(case, event_id="R", occurred_on=NEXT,
                                 source_id="venue", evidence_reference="reopening")
    assert recovery.payload["disruption_evidence"]["disruption_id"] == "D"


def test_missing():
    state = FixingState(instrument_id="I", benchmark_id="B", scheduled_fixings=(
        ScheduledFixingSlot(instrument_id="I", fixing_id="F", benchmark_id="B", fixing_date=TODAY),
    ))
    options = dict(benchmark_id="B", rule={"fallback_reference": "X", "requires_authorisation": True})
    with pytest.raises(ValueError, match="authorisation"):
        report("missing_benchmark", "use_fallback", **options)
    case = report("missing_benchmark", "use_fallback", facts={"authorised_by_contract": True}, **options)
    result = d.apply_missing_benchmark(case, state, fixing_id="F")
    assert result.state.get_slot("F").substitute_benchmark_id == "X"
    assert not result.state.observations
    waiting = report("missing_benchmark", "defer", benchmark_id="B")
    assert d.apply_missing_benchmark(waiting, state, fixing_id="F").state.get_slot("F").status == "missing"
    with pytest.raises(ValueError):
        d.resolve_fallback(waiting)


def test_cessation():
    case = report("benchmark_discontinued", "substitute_benchmark", benchmark_id="B",
                  rule={"fallback_reference": "X"}, affected_event_ids=("E",), permanent=True)
    result = d.apply_benchmark_cessation(case, schedule())
    assert result.amended_schedule.events[0].payload["benchmark_id"] == "X"
    with pytest.raises(ValueError):
        d.apply_benchmark_cessation(replace(case, benchmark_id="other"), schedule())


def test_trading():
    record = TradingLifecycleRecord(instrument_id="I", status="close_only")
    halt = d.record_trading_halt(record, suspended_at=TODAY, source_id="venue", reason="halt")
    assert halt.suspension.record.status == "suspended"
    assert d.lift_trading_halt(halt, resumed_at=NEXT, source_id="venue").record.status == "close_only"
    with pytest.raises(ValueError):
        d.lift_trading_halt(halt, resumed_at=date(2026, 1, 1), source_id="venue")


def test_payment():
    cash = p.CashObligation(obligation_id="O", contract_id="C", payer_id="A", receiver_id="B",
                            due_date=TODAY, amount=100, currency="USD", convention_id="TEST",
                            reference_version="1")
    state = p.schedule_payment(p.PaymentState("I"), cash)
    case = report("failed_payment", "record_failure_status", facts={"affected_obligation_ids": ("O",)})
    result = d.apply_payment_failure(case, state, obligation_id="O")
    assert result.state.reconcile().balance("O").outstanding == 100
    assert result.state.reconcile().balance("O").failed


def test_delivery():
    case = report("failed_delivery", "record_failure_status", facts={"affected_obligation_ids": ("O",)})
    state = DeliveryObligationState(instrument_id="I", obligation_id="O",
                                    contracted_quantity=Decimal("10"), quantity_unit="MWh")
    assert d.apply_delivery_disruption(case, state).state == state
    record = DeliveryRecord(instrument_id="I", delivery_id="R", quantity=Decimal("2"),
                            quantity_unit="MWh", delivery_location="hub", delivered_at=TODAY)
    assert d.apply_delivery_disruption(case, state, partial=record).state.records == (record,)


def test_force_majeure():
    with pytest.raises((TypeError, ValueError)):
        report("force_majeure", "require_contractual_resolution")
    case = report("force_majeure", "require_contractual_resolution", permanent=True,
                  contractual_status="reported")
    assert d.record_force_majeure(case).payload["contractual_status"] == "reported"
    terms = dict(event_id="R", occurred_on=NEXT, source_id="party", evidence_reference="agreement",
                 contractual_resolution="replacement")
    with pytest.raises(ValueError):
        d.record_recovery(case, **terms)
    authorised = replace(case, facts=replace(case.facts, authorised_by_contract=True))
    assert d.record_recovery(authorised, **terms).event_type == "contractual_resolution"


def test_rejection():
    state = NominationState(instrument_id="I", quantity_unit="MWh", contracted_quantity=Decimal("10"),
                            convention=DeliveryNominationConvention(notice_days=1))
    submitted = submit_initial_nomination(state, nomination_id="N", nominating_party_id="A",
                                          nominated_quantity=Decimal("10"), submitted_at=TODAY)
    result = d.record_nomination_failure(submitted.state, nomination_id="N", rejected_at=NEXT,
                                         source_id="operator", evidence_reference="notice", reason="limit")
    assert result.state.get_nomination("N").status == "rejected"
    assert result.state.active_nomination() is None
