from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from commodex.core.calendar.enums import CalendarType
from commodex.core.calendar.types import CalendarDefinition, CalendarProvenance, HolidayRule, WeekMask
from commodex.core.conventions.settlement import CashObligation, PhysicalObligation, SettlementPeriod
from commodex.instruments.lifecycle import amendments as a
from commodex.instruments.lifecycle.events.types import ObservedEvent
from commodex.instruments.lifecycle.schedules import AnchorValues, DeadlineRule, EventAnchorRule, WindowRule
from commodex.instruments.lifecycle.schedules.windows import build_schedule_windows
from commodex.instruments.lifecycle.schedules.deadlines import build_schedule_deadlines
from commodex.instruments.lifecycle.types import LifecycleDependency, LifecycleEvent, LifecycleSchedule
from commodex.instruments.specifications import SpecificationReference


def day(n):
    return date(2027, 1, n)


def event(key, kind, n, *dependencies, **kwargs):
    return LifecycleEvent(event_id=key, event_type=kind, status="scheduled", instrument_id="I",
                          scheduled_at=day(n), dependencies=dependencies, **kwargs)


def schedule(*events):
    return LifecycleSchedule("S", "L", "I", events)


DETAILS = dict(amendment_id="A1", reason="New terms", recorded_at=datetime(2027, 1, 1, tzinfo=UTC))
TERMS = dict(obligation_id="O", contract_id="C", payer_id="BUY", receiver_id="SELL", due_date=day(7),
             convention_id="TEST", reference_version="1")
CASH = CashObligation(**TERMS, amount=100, currency="USD")
RULES = tuple(EventAnchorRule(rule_id=key, event_type=kind, anchor="previous_event", anchor_event_type=previous,
                              offset=1, offset_unit="calendar_days") for key, kind, previous in (
    ("F", "last_fixing", "expiry"), ("S", "final_settlement", "last_fixing"),
    ("P", "payment_due", "final_settlement"),
))


def baseline():
    events = schedule(
        event("E", "expiry", 4), event("F", "last_fixing", 5, "E"),
        event("S", "final_settlement", 6, dependency_links=(LifecycleDependency("F", "S"),)),
        event("P", "payment_due", 7, "S", payload={"obligation_id": "O", "amount": 100}),
        event("X", "listing", 1),
    )
    return a.LifecycleVersion(events, (a.ObligationLink(CASH, ("P",), "P"),))


def test_preview_regeneration_and_supersession_chain():
    original = baseline()
    amendment = a.expiry_amendment("E", day(6), **DETAILS)
    preview = a.preview_amendment(original, amendment)
    assert preview.affected_event_ids == ("E", "F", "S", "P")
    assert preview.requires_dates == ("F", "S", "P")
    assert a.get_affected_obligations(original, amendment) == ("O",)
    with pytest.raises(ValueError, match="rule"):
        a.apply_amendment(original, amendment)
    result = a.apply_amendment(original, amendment, rules=RULES)
    assert result.original_version is original
    assert result.amended_version.previous is original
    assert result.revision.supersedes_revision_id == "S"
    assert result.revision.affected_event_ids == preview.affected_event_ids
    x, expiry, fixing, settlement, payment = result.amended_schedule.events
    assert x is original.schedule.events[0]
    assert [e.scheduled_at for e in (expiry, fixing, settlement, payment)] == list(map(day, range(6, 10)))
    assert fixing.dependencies == (expiry.event_id,)
    assert settlement.dependency_links == (LifecycleDependency(fixing.event_id, settlement.event_id),)
    assert payment.dependencies == (settlement.event_id,)
    assert payment.supersedes_event_id == "P"
    assert original.schedule.events[-1].scheduled_at == day(7)
    assert result.amended_version.obligations[0].obligation.due_date == day(9)
    assert original.obligations[0].obligation.due_date == day(7)
    diff = a.compare_lifecycle_versions(original, result.amended_version)
    assert diff.changed_obligation_ids == ("O",)
    assert len(diff.supersessions) == 4
    extension = a.extend_payment(payment.event_id, day(12), amendment_id="A2", reason="Deferred")
    next_result = a.apply_amendment(result.amended_version, extension)
    assert next_result.revision.supersedes_revision_id == "A1"
    assert next_result.amended_version.previous.previous is original
    assert ("P", "P@A1@A2") in a.compare_lifecycle_versions(
        original, next_result.amended_version).supersessions
    assert next_result.amended_version.obligations[0].obligation.due_date == day(12)
    with pytest.raises(ValueError, match="Duplicate"):
        a.apply_amendment(next_result.amended_version, amendment)


def test_obligations_and_partial_termination():
    version = baseline()
    change = a.novate_contract(["P"], "BUY", "OTHER", **DETAILS)
    novated = a.apply_amendment(version, change).amended_version
    assert novated.obligations[0].obligation.payer_id == "OTHER"
    cut = a.partial_termination(["P"], {"O": 40}, **DETAILS)
    result = a.apply_amendment(version, cut)
    assert result.amended_version.obligations[0].obligation.amount == 60
    assert result.amended_schedule.events[-1].payload["amount"] == 60
    with pytest.raises(ValueError, match="positive remainder"):
        a.validate_amendment(version, a.partial_termination(["P"], {"O": 100}, **DETAILS))
    with pytest.raises(ValueError, match="scope"):
        a.apply_amendment(version, a.partial_termination(["X"], {"O": 1}, **DETAILS))


def test_delivery_and_quantity():
    physical = PhysicalObligation(**TERMS, quantity=20, quantity_unit="tonne", commodity_id="OIL",
                                  delivery_location="HUB", delivery_period=SettlementPeriod(day(5), day(8)))
    version = a.LifecycleVersion(schedule(event("D", "delivery_start", 5)),
                                 (a.ObligationLink(physical, ("D",)),))
    quantity = a.quantity_amendment(["D"], {"O": 25}, **DETAILS)
    assert a.apply_amendment(version, quantity).amended_version.obligations[0].obligation.quantity == 25
    moved = a.delivery_amendment({"D": day(6)}, **DETAILS)
    assert a.apply_amendment(version, moved).amended_schedule.events[0].scheduled_at == day(6)


def test_benchmark_and_replacement():
    version = baseline()
    changed = a.apply_amendment(version, a.benchmark_amendment(["F"], "NEW", **DETAILS))
    assert changed.amended_schedule.events[-2].payload["benchmark_id"] == "NEW"
    change = a.replace_product(["E"], SpecificationReference("TEST", "2"), **DETAILS)
    result = a.apply_amendment(version, change)
    assert result.amended_schedule.specification_version == "2"
    assert result.amended_schedule.events[-1].payload["specification_id"] == "TEST"


def test_historical_correction():
    observed = ObservedEvent(event_id="FIX", instrument_id="I", event_type="fixing",
                             source_id="vendor", occurred_at=day(3), payload={"value": 20}).to_lifecycle_event()
    original = schedule(observed)
    change = a.correct_event("FIX", payload={"value": 21}, occurred_at=day(4),
                             amendment_id="CORR", reason="Revised")
    result = a.apply_amendment(original, change)
    assert observed.payload["value"] == 20
    revised, = result.amended_schedule.events
    assert revised.payload["value"] == 21 and revised.occurred_at == day(4)
    assert revised.supersedes_event_id == "FIX"
    with pytest.raises(ValueError, match="Historical"):
        a.apply_amendment(original, a.benchmark_amendment(["FIX"], "NEW", **DETAILS))


def test_holiday_amendment_uses_calendar():
    calendar = CalendarDefinition(
        calendar_id="CAL", name="Test", calendar_type=CalendarType.EXCHANGE, timezone="UTC",
        weekmask=WeekMask.MON_FRI, holiday_rules=(HolidayRule(name="Closure", month=1, day=4),),
        session_templates=(), overrides=(), valid_from=date(2020, 1, 1), valid_to=date(2030, 1, 1),
        version="2", provenance=CalendarProvenance(source="test"),
    )
    original = schedule(event("E", "expiry", 4, calendar_id="CAL"))
    change = a.holiday_amendment(original, "CAL", "2", **DETAILS)
    result = a.regenerate_dependencies(
        original, change, rules=[EventAnchorRule(rule_id="R", event_type="expiry",
                                                 anchor="expiry_date", calendar_id="CAL")],
        anchor_values=AnchorValues(expiry_date=day(4)), calendars={"CAL": calendar},
    )
    assert result.amended_schedule.events[0].scheduled_at == day(5)
    assert result.amended_schedule.calendar_versions["CAL"] == "2"


def test_extension_validation():
    original = schedule(event("M", "maturity", 12))
    with pytest.raises(ValueError, match="forward"):
        a.apply_amendment(original, a.extend_contract("M", day(10), **DETAILS))
    change = a.extend_contract("M", day(15), **DETAILS)
    assert a.apply_amendment(original, change).amended_schedule.events[0].scheduled_at == day(15)
    with pytest.raises(ValueError, match="Stale"):
        a.apply_amendment(original, replace(change, expected_version="OTHER"))


def test_windows_and_deadlines_use_replacement_events():
    original = baseline().schedule
    windows = (WindowRule(window_id="W", window_type="settlement", start_event_type="last_fixing",
                          end_event_type="payment_due"),)
    deadlines = (DeadlineRule(deadline_id="D", event_type="payment_due"),)
    original = replace(original, windows=build_schedule_windows(original.events, windows),
                       deadlines=build_schedule_deadlines(original.events, deadlines))
    proposal = a.expiry_amendment("E", day(6), **DETAILS)
    result = a.apply_amendment(original, proposal, rules=RULES, window_rules=windows,
                               deadline_rules=deadlines)
    amended = result.amended_schedule
    assert (amended.windows[0].start, amended.windows[0].end) == (day(7), day(9))
    assert amended.deadlines[0].deadline_at == day(9)
    assert amended.deadlines[0].event_id == amended.events[-1].event_id
    assert original.deadlines[0].event_id == "P"


def test_historical_dependant_cannot_be_rescheduled_implicitly():
    observed = ObservedEvent(event_id="F", instrument_id="I", event_type="fixing",
                             dependencies=("E",), source_id="provider",
                             occurred_at=day(7)).to_lifecycle_event()
    original = schedule(event("E", "expiry", 4), observed)
    with pytest.raises(ValueError, match="Historical"):
        a.apply_amendment(original, a.expiry_amendment("E", day(5), **DETAILS))
