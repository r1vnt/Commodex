from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta

import pytest

from commodex.instruments.lifecycle import processing as p
from commodex.instruments.lifecycle.events.base import has_event_occurred
from commodex.instruments.lifecycle.events.types import ObservedEvent, ScheduledEvent
from commodex.instruments.lifecycle.state import InstrumentState, transition_event
from commodex.instruments.lifecycle.types import LifecycleCondition, LifecycleDependency, LifecycleEvent

DAY = date(2027, 1, 10)
NEXT = DAY + timedelta(days=1)
STAMP = datetime(2027, 1, 10, 10, tzinfo=UTC)


def engine(*events):
    return p.ProcessingEngine(InstrumentState(instrument_id="I", contractual="effective"), events)


def observed(key, kind="trading_open", when=DAY, **terms):
    return ObservedEvent(event_id=key, instrument_id="I", event_type=kind,
                         occurred_at=when, source_id="venue", **terms)


def schedule(key, kind="payment_due", when=DAY, **terms):
    return ScheduledEvent(event_id=key, instrument_id="I", event_type=kind,
                          scheduled_at=when, **terms)


def test_explicit_schedule_and_no_fabricated_observations():
    due = schedule("due", when=STAMP)
    receipt = schedule("receipt", "payment_received", STAMP)
    run = engine(receipt, due)
    assert run.evaluate_due_events(STAMP - timedelta(seconds=1)) == ()
    assert run.advance_to(DAY) == ()
    assert run.state.payment == "pending"
    assert len(run.evaluate_due_events(STAMP)) == 2
    assert not run.history
    results = run.advance_to(STAMP)
    assert {r.event_id: r.status for r in results} == {"due": "processed", "receipt": "deferred"}
    assert run.state.payment == "due"
    assert not has_event_occurred(run.replay_events()[0])
    assert run.get_pending_events() == (receipt.to_lifecycle_event(),)
    assert run.advance_to(STAMP)[0].status == "deferred"
    with pytest.raises(ValueError):
        run.advance_to(None)


def test_idempotency_and_collision():
    run = engine()
    event = observed("open")
    accepted = run.process_event(event)
    assert accepted.status == "processed" and run.state.trading == "open"
    assert run.process_event(event).status == "previously_processed"
    assert run.process_event(observed("open", "trading_close")).status == "rejected"
    assert run.history == (accepted,)
    with pytest.raises(FrozenInstanceError):
        accepted.status = "failed"


def test_dependency_retries_and_conditions():
    run = engine()
    close = observed("C", "trading_close", NEXT, dependencies=("O",))
    assert run.process_event(close).status == "blocked"
    assert run.get_blocked_events(NEXT) == (close.to_lifecycle_event(),)
    assert run.process_event(observed("O")).status == "processed"
    assert not run.get_blocked_events(NEXT)
    assert run.advance_to(NEXT)[0].status == "processed"
    assert run.state.trading == "closed"
    condition = LifecycleCondition(condition_id="eligible", condition_type="external")
    milestone = schedule("M", "maturity", NEXT, conditions=(condition,))
    assert run.process_event(milestone, as_of=NEXT).status == "blocked"
    assert run.advance_to(NEXT, facts={"eligible": True})[0].status == "processed"
    assert run.state.contractual == "matured"


def test_prerequisite_must_have_occurred_and_lag_must_be_respected():
    run = engine(schedule("P"))
    run.advance_to(DAY)
    child = observed("C", dependencies=("P",))
    assert run.process_event(child).status == "blocked"
    link = LifecycleDependency(source_event_id="A", target_event_id="B", min_lag=timedelta(days=2))
    run.process_event(observed("A", "registration"))
    other = replace(observed("B", when=NEXT).to_lifecycle_event(), dependency_links=(link,))
    assert run.process_event(other).status == "blocked"


def test_batch_order_cycle_and_failure_isolation():
    first = observed("O")
    close = observed("C", "trading_close", NEXT, dependencies=("O",))
    bad = transition_event("I", "payment", "paid", event_id="bad", occurred_at=NEXT)
    a = observed("a", dependencies=("b",))
    b = observed("b", dependencies=("a",))
    for batch in ((close, bad, a, first, b, first), (first, first, a, b, close, bad)):
        run = engine()
        receipts = run.process_events(batch)
        assert [r.status for r in receipts] == [
            "rejected", "rejected", "processed", "previously_processed", "processed", "rejected",
        ]
        assert [r.event_id for r in run.history] == ["O", "C"]
        assert run.state.payment == "pending" and run.state.trading == "closed"
        assert run.state == run.rebuild_state()


def test_handler_replay_and_simulation_are_isolated():
    run = engine()
    custom = LifecycleEvent(event_id="X", instrument_id="I", event_type="custom_open",
                            occurred_at=DAY, status="completed", payload={"source_id": "custom"})

    def handler(context):
        assert context.state.trading == "pre_trading"
        return transition_event("I", "trading", "open", event_id=context.event.event_id, occurred_at=DAY)

    p.register_handler(run, "custom_open", handler)
    with pytest.raises(ValueError):
        run.register_handler("custom_open", handler)
    result = run.simulate_event(custom)
    assert result.simulated and result.after.trading == "open"
    trial = run.simulate_lifecycle([custom, observed("C", "trading_close", NEXT)])
    assert trial[-1].simulated and trial[-1].after.trading == "closed"
    assert not run.history and run.state.trading == "pre_trading"
    assert run.process_event(custom).after.trading == "open"
    assert run.unregister_handler("custom_open") is handler
    assert run.rebuild_state() == run.state
    assert run.rebuild_state(as_of=DAY - timedelta(days=1)) == run.initial


def test_handler_failure_rollback_and_retry():
    run = engine()
    def fail(context):
        raise RuntimeError("unavailable")
    run.register_handler("trading_open", fail)
    failed = run.process_event(observed("O"))
    assert failed.status == "rejected" and "unavailable" in failed.reason
    assert failed.before == failed.after == run.initial and not run.history
    run.unregister_handler("trading_open")
    assert run.process_event(observed("O")).status == "processed"


def test_late_evidence_and_historical_replacement():
    run = engine()
    event = observed("O", recorded_at=STAMP)
    assert run.process_event(event, as_of=STAMP - timedelta(seconds=1)).status == "deferred"
    assert run.advance_to(STAMP)[0].status == "processed"
    correction = observed("REV", "trading_close", supersedes_event_id="O",
                          recorded_at=STAMP + timedelta(days=1))
    assert run.process_event(correction).status == "processed"
    assert run.rebuild_state(as_of=STAMP).trading == "open"
    assert run.rebuild_state().trading == "closed"


def test_confirmation_releases_schedule_dependency_without_faking_an_occurrence():
    condition = LifecycleCondition(condition_id="approved", condition_type="contract")
    expected = schedule("S", "trading_open", conditions=(condition,))
    run = engine(expected)
    actual = observed("O", scheduled_event_id="S")
    assert run.process_event(actual).status == "blocked"
    assert run.process_event(actual, facts={"approved": True}).status == "processed"
    assert not run.get_pending_events()
    assert run.process_event(expected).status == "previously_processed"
    child = observed("C", "trading_close", NEXT, dependencies=("S",))
    assert run.process_event(child).status == "processed"


def test_guard_failure_does_not_publish_handler_candidate():
    run = engine()
    run.register_handler("trading_open", lambda ctx: transition_event(
        "I", "payment", "paid", event_id=ctx.event.event_id, occurred_at=DAY,
    ))
    result = run.process_event(observed("O"))
    assert result.status == "rejected" and "payment_confirmed" in result.reason
    assert run.replay_events() == () and run.state == run.initial


def test_simulated_advance_is_repeatable_and_input_times_are_explicit():
    run = engine(schedule("M", "maturity"))
    first = run.simulate_lifecycle(as_of=DAY)
    assert first == run.simulate_lifecycle(as_of=DAY)
    assert first[0].after.contractual == "matured"
    assert run.state.contractual == "effective"
    assert run.advance_to(DAY)[0].after == first[0].after
    assert run.advance_to(NEXT) == ()


def test_duplicate_conflicts_do_not_choose_a_winner_and_other_items_commit():
    run = engine()
    results = run.process_events([observed("X"), observed("X", "maturity"), observed("A")])
    assert [r.status for r in results] == ["rejected", "rejected", "processed"]
    assert run.state.trading == "open" and run.state.contractual == "effective"


def test_linked_observation_cannot_bypass_same_batch_schedule_conditions():
    condition = LifecycleCondition(condition_id="permission", condition_type="contract")
    expected = schedule("S", "trading_open", NEXT, conditions=(condition,))
    actual = observed("O", scheduled_event_id="S")
    for batch in ((actual, expected), (expected, actual)):
        run = engine()
        results = run.process_events(batch, as_of=NEXT)
        assert {r.status for r in results} == {"blocked"}
        assert {e.event_id for e in run.get_blocked_events(NEXT)} == {"S", "O"}
        assert run.state.trading == "pre_trading"
        run.advance_to(NEXT, facts={"permission": True})
        assert run.state.trading == "open"
        assert not run.get_pending_events()


def test_observation_precedes_same_time_consumer_of_scheduled_id():
    run = engine(schedule("S", "registration"))
    actual = observed("Z", "registration", scheduled_event_id="S")
    child = observed("A", "registration", dependencies=("S",))
    results = run.process_events([child, actual])
    assert [r.event_id for r in results] == ["Z", "A"]
    assert all(r.status == "processed" for r in results)


def test_mixed_precision_observation_does_not_wait_forever():
    run = engine()
    event = observed("O", recorded_at=STAMP)
    assert run.process_event(event).status == "processed"
    assert run.rebuild_state(as_of=STAMP - timedelta(seconds=1)) == run.initial


def test_replay_preserves_linked_order_over_default_trading_priority():
    run = p.ProcessingEngine(InstrumentState(instrument_id="I", trading="open"),
                             [schedule("S", "trading_close")])
    close = observed("close", "trading_close", scheduled_event_id="S")
    reopen = observed("open", "trading_open", dependencies=("S",))
    results = run.process_events([reopen, close])
    assert [r.event_id for r in results] == ["close", "open"]
    assert all(r.status == "processed" for r in results)
    assert run.state.trading == run.rebuild_state().trading == "open"


def test_conflicting_schedule_cannot_be_bypassed_by_linked_observation():
    run = engine()
    results = run.process_events([schedule("S", "trading_open"), schedule("S", "trading_close"),
                                  observed("actual", scheduled_event_id="S")])
    assert len(results) == 3
    assert all(r.status == "rejected" for r in results)
    assert not run.history
