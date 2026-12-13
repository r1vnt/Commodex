from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime

import pytest

from commodex.core.calendar.types import CalendarVersion
from commodex.instruments.lifecycle import amendments, history as h, obligations, payments
from commodex.instruments.lifecycle.events.types import ObservedEvent, ScheduledEvent
from commodex.instruments.lifecycle.processing import ProcessingEngine
from commodex.instruments.lifecycle.state import InstrumentState
from commodex.instruments.lifecycle.types import LifecycleSchedule
from commodex.instruments.specifications.base import ProductSpecification
from commodex.instruments.specifications.versioning import SpecificationVersionStore


def day(n):
    return date(2027, 3, n)


def stamp(n, hour=0):
    return datetime(2027, 3, n, hour, tzinfo=UTC)


def start():
    return h.LifecycleHistory("L", InstrumentState(instrument_id="I", contractual="effective"))


def planned():
    event = ScheduledEvent(instrument_id="I", event_id="D", event_type="delivery_start",
                           scheduled_at=day(20), calendar_id="CAL")
    return LifecycleSchedule("S", "L", "I", (event.to_lifecycle_event(),),
                             specification_version="1", calendar_versions={"CAL": "v1"})


def observed(key, kind="trading_open", **terms):
    return ObservedEvent(event_id=key, instrument_id="I", occurred_at=day(2), event_type=kind,
                         source_id="venue", **terms)


def test_march_retroactive_amendment_respects_publication_and_recording():
    original = planned()
    change = amendments.delivery_amendment(
        {"D": day(23)}, amendment_id="A", reason="revised schedule", effective_at=day(1),
        published_at=stamp(15), recorded_at=stamp(16, 10),
    )
    result = amendments.apply_amendment(original, change)
    baseline = start().append_schedule(original, known_at=day(1))
    history = baseline.append_schedule(result)
    before = history.snapshot(day(10))
    assert before == baseline.snapshot(day(10))
    assert before.fingerprint == baseline.snapshot(day(10)).fingerprint
    assert before.schedule == original and not before.revisions
    assert history.snapshot(day(10), known_at=stamp(16, 9)).schedule == original
    after = history.snapshot(day(10), known_at=stamp(16, 10))
    assert after.schedule == result.amended_schedule
    assert after.revisions == (result.revision,)
    assert after.scheduled_events[0].scheduled_at == day(23)
    assert after.references.calendar_versions == {"CAL": "v1"}
    assert after.references.specification_version == "1"
    diff = h.compare_snapshots(before, after)
    assert diff.schedule_changed and diff.removed_event_ids == ("D",)
    assert not diff.identical and not diff.state_changed
    assert history.fingerprint() != baseline.fingerprint()
    with pytest.raises(ValueError):
        start().append_schedule(result)


def test_retroactive_correction_and_replay_are_append_only():
    original = observed("O", recorded_at=stamp(3))
    amended = observed("C", "trading_close", recorded_at=stamp(14), published_at=stamp(15),
                       supersedes_event_id="O")
    old = start().append_event(original)
    log = old.append_event(amended)
    assert h.get_state_as_of(log, day(10)).trading == "open"
    assert log.snapshot(day(10), known_at=day(14)).state.trading == "open"
    later = log.snapshot(day(10), known_at=day(15))
    assert later.state.trading == "closed"
    assert later.observed_events == (amended.to_lifecycle_event(),)
    assert len(h.event_trail(log, later.point)) == 2
    assert log.snapshot(day(1), known_at=day(20)).state.trading == "pre_trading"
    assert old.snapshot(day(20)).state.trading == "open"
    with pytest.raises(ValueError):
        log.append_event(original)
    with pytest.raises(ValueError):
        log.append_event(replace(amended, event_id="fork"))
    with pytest.raises(FrozenInstanceError):
        log.entries = ()


def test_processing_receipts_keep_commit_time_and_exclude_simulation():
    engine = ProcessingEngine(start().initial)
    with pytest.raises(ValueError):
        start().append_result(engine.simulate_event(observed("A")))
    log = start().append_result(engine.process_event(observed("A"), as_of=stamp(15)))
    assert log.snapshot(day(10)).state == engine.initial
    assert log.snapshot(day(10), known_at=day(15)).state == engine.state
    assert h.compare_snapshots(log.snapshot(day(15)), log.snapshot(day(15))).identical


def test_historical_obligation_balance_with_late_payment_evidence():
    cash = payments.CashObligation(obligation_id="O", contract_id="C", payer_id="A", receiver_id="B",
                                   due_date=day(20), amount=100, currency="USD", convention_id="TEST",
                                   reference_version="1")
    linked = obligations.link_obligation(obligations.ObligationState("I"), cash,
                                         event=observed("origin", "cash_settlement"))
    scheduled = payments.schedule_payment(payments.PaymentState("I"), cash)
    partial = payments.record_partial_payment(scheduled, record_id="P", source_id="bank",
                                              occurred_at=day(5), amount=25, obligation_id="O")
    updated = obligations.record_partial_discharge(linked, "O", event=partial.event)
    log = start().append_obligations(linked, known_at=day(2)).append_obligations(updated, known_at=day(15))
    before = log.snapshot(day(10))
    later = log.snapshot(day(10), known_at=day(16))
    assert before.balances[0].residual == 100 and later.balances[0].residual == 75
    assert log.snapshot(day(4), known_at=day(16)).balances[0].residual == 100
    assert later.state.has_outstanding_obligations
    assert h.compare_snapshots(before, later).changed_obligation_ids == ("O",)
    with pytest.raises(ValueError):
        log.append_obligations(linked, known_at=day(17))


def test_historical_spec_and_calendar_stores():
    store = SpecificationVersionStore()
    spec = ProductSpecification(specification_id="TEST", version="1", product_id="P",
                                commodity_id="X", instrument_type="future", name="Test future",
                                market_type="exchange", venue_id="EX", quotation={"currency": "USD"},
                                quantity={"lot_size": 1}, settlement={"settlement_type": "cash"},
                                lifecycle={"expiry": "monthly"})
    entry = store.register_version(spec, published_at=stamp(1), recorded_at=stamp(3),
                                   calendar_references={"CAL": "v1"})
    calendar = CalendarVersion(calendar_id="CAL", version_id="v1", effective_from=day(1),
                               effective_to=None, recorded_at=stamp(2), published_at=stamp(1),
                               superseded_at=None, status="confirmed", content_hash="digest")
    sources = dict(specification_id="TEST", specification_store=store, calendars={"CAL": [calendar]})
    with pytest.raises(LookupError):
        start().snapshot(day(2), **sources)
    view = start().snapshot(day(10), **sources)
    assert view.references.specification_fingerprint == entry.record.specification_fingerprint
    assert view.references.calendar_hashes == {"CAL": "digest"}
    with pytest.raises(TypeError):
        view.references.calendar_versions["CAL"] = "v2"


def test_known_future_plan_is_distinct_from_a_future_occurrence():
    scheduled = ScheduledEvent(event_id="P", instrument_id="I", event_type="trading_open",
                               scheduled_at=day(20))
    fact = observed("OBS", scheduled_event_id="P")
    log = start().append_event(scheduled, known_at=day(1)).append_event(fact, known_at=day(1))
    forecast = log.snapshot(day(20), known_at=day(1))
    assert len(forecast.scheduled_events) == 1 and not forecast.observed_events
    assert forecast.state.trading == "pre_trading"
    assert log.snapshot(day(20), known_at=day(2)).state.trading == "open"
    with pytest.raises(ValueError):
        start().append_event(scheduled)


def test_versioned_obligation_terms_need_actual_origin_and_known_amendment():
    cash = payments.CashObligation(obligation_id="O", contract_id="C", payer_id="A", receiver_id="B",
                                   due_date=day(20), amount=100, currency="USD", convention_id="TEST",
                                   reference_version="1")
    version = amendments.LifecycleVersion(planned(), (amendments.ObligationLink(cash, ("D",)),))
    change = amendments.partial_termination(["D"], {"O": 25}, amendment_id="A", reason="agreed",
                                            effective_at=day(5), published_at=stamp(15))
    log = start().append_schedule(version, known_at=day(1))
    log = log.append_schedule(amendments.apply_amendment(version, change))
    assert not log.snapshot(day(16)).balances
    linked = obligations.link_obligation(obligations.ObligationState("I"), cash,
                                         event=observed("origin", "cash_settlement"))
    log = log.append_obligations(linked, known_at=day(2))
    assert log.snapshot(day(4), known_at=day(16)).balances[0].residual == 100
    assert log.snapshot(day(10)).balances[0].residual == 100
    assert log.snapshot(day(10), known_at=day(16)).balances[0].residual == 75
    assert log.fingerprint() == h.lifecycle_fingerprint(log)


def test_fingerprint_is_independent_of_mapping_order():
    a = start().append_event(observed("open", payload={"a": 1, "b": 2}), known_at=day(2))
    b = start().append_event(observed("open", payload={"b": 2, "a": 1}), known_at=day(2))
    assert a.fingerprint() == b.fingerprint()
    assert a.snapshot(day(5)).fingerprint == b.snapshot(day(5)).fingerprint
