"""Comprehensive tests for commodex.instruments.lifecycle.events (Section 4)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal
import pytest

from commodex.core.calendar.enums import CalendarType
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    HolidayRule,
    SessionTemplate,
    WeekMask,
)
from commodex.instruments.lifecycle.enums import (
    EventRelationship,
    LifecycleEventStatus,
    LifecycleEventType,
    LifecycleTriggerType,
)
from commodex.instruments.lifecycle.events import (
    CorrelationKind,
    DependencyGraph,
    EventClass,
    EventOrderingPolicy,
    ExchangeOrderingProfile,
    ObservedEvent,
    RecurrenceFrequency,
    RecurrenceRule,
    ScheduledEvent,
    add_dependency,
    assert_event_occurred,
    can_transition_status,
    compare_events,
    correlate_scheduled_and_observed,
    create_derived_event,
    create_observed_event,
    create_scheduled_event,
    detect_dependency_cycles,
    evaluate_conditions,
    evaluate_trigger,
    event_fingerprint,
    event_from_json,
    event_to_json,
    expand_recurrence_dates,
    find_correlated_events,
    find_unmatched_scheduled_events,
    generate_recurring_events,
    get_blocking_dependencies,
    get_correction_chain,
    get_dependants,
    get_event_class,
    get_event_definition,
    get_prerequisites,
    has_event_occurred,
    is_dependency_satisfied,
    is_occurrence_confirmed,
    order_events,
    remove_dependency,
    resolve_dependencies,
    resolve_latest_event,
    supersede_event,
    topological_sort,
    validate_dependency_graph,
    validate_event,
    validate_event_ordering,
    validate_events,
    validate_status_transition,
)
from commodex.instruments.lifecycle.types import (
    LifecycleCondition,
    LifecycleDependency,
    LifecycleEvent,
    LifecycleTrigger,
)


def _sample_calendar() -> CalendarDefinition:
    return CalendarDefinition(
        calendar_id="LC_EVT_CAL",
        name="Lifecycle Event Calendar",
        calendar_type=CalendarType.EXCHANGE,
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=(HolidayRule(name="May Bank Holiday", month=5, day=3),),
        session_templates=(
            SessionTemplate(
                name="reg",
                open_local=time(8, 0),
                close_local=time(17, 0),
                applicable_weekdays=WeekMask.MON_FRI,
            ),
        ),
        overrides=(),
        valid_from=date(2020, 1, 1),
        valid_to=date(2030, 12, 31),
        version="1.0.0",
        provenance=CalendarProvenance(source="unit-test"),
    )


def test_section_4_2_scheduled_observed_derived_and_payment_occurrence_guard() -> None:
    # A scheduled payment date is NOT proof that payment was received!
    sched_pay = create_scheduled_event(
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.PAYMENT_DUE,
        scheduled_at=date(2027, 5, 25),
        status=LifecycleEventStatus.DUE,
        calendar_id="LC_EVT_CAL",
    )
    assert get_event_class(sched_pay) is EventClass.SCHEDULED
    assert has_event_occurred(sched_pay) is False
    assert is_occurrence_confirmed(sched_pay.status) is False
    with pytest.raises(ValueError, match="NOT confirmed as occurred"):
        assert_event_occurred(sched_pay)

    # ScheduledEvent cannot be constructed with OCCURRED/COMPLETED status
    with pytest.raises(ValueError, match="ObservedEvent"):
        ScheduledEvent(
            event_id="EVT.BAD.SCHED",
            instrument_id="COMMODEX:CL:2027M06",
            event_type=LifecycleEventType.PAYMENT_DUE,
            scheduled_at=date(2027, 5, 25),
            status=LifecycleEventStatus.OCCURRED,
        )

    # Real-world confirmation requires an explicit ObservedEvent linked to the scheduled event
    obs_pay = create_observed_event(
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.PAYMENT_RECEIVED,
        occurred_at=datetime(2027, 5, 25, 14, 30, tzinfo=UTC),
        source_id="clearing_bank_feed",
        scheduled_event_id=sched_pay.event_id,
        confirmed_by="settlement_ops",
        evidence_reference="SWIFT-MT103-9988",
        status=LifecycleEventStatus.COMPLETED,
    )
    assert get_event_class(obs_pay) is EventClass.OBSERVED
    assert has_event_occurred(obs_pay) is True
    assert_event_occurred(obs_pay)

    # Derived event created from observed exercise/payment
    der_discharge = create_derived_event(
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.DISCHARGE,
        source_event_ids=(obs_pay.event_id,),
        derivation_rule_id="RULE.DISCHARGE_ON_PAYMENT",
        effective_at=datetime(2027, 5, 25, 14, 31, tzinfo=UTC),
    )
    assert get_event_class(der_discharge) is EventClass.DERIVED
    assert obs_pay.event_id in der_discharge.source_event_ids

    # Correlation links Scheduled <-> Observed <-> Derived & finds unmatched scheduled events
    sched_unmatched = create_scheduled_event(
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.EXPIRY,
        scheduled_at=date(2027, 5, 20),
    )
    idx = correlate_scheduled_and_observed((sched_pay, obs_pay, der_discharge, sched_unmatched))
    assert obs_pay.event_id in find_correlated_events(idx, sched_pay.event_id, kind=CorrelationKind.SCHEDULED_TO_OBSERVED)
    assert der_discharge.event_id in find_correlated_events(idx, obs_pay.event_id, kind=CorrelationKind.SOURCE_TO_DERIVED)
    unmatched = find_unmatched_scheduled_events((sched_pay, obs_pay, der_discharge, sched_unmatched), index=idx)
    assert [e.event_id for e in unmatched] == [sched_unmatched.event_id]

    # Status transition table validation
    assert can_transition_status(LifecycleEventStatus.SCHEDULED, LifecycleEventStatus.DUE) is True
    assert can_transition_status(LifecycleEventStatus.SUPERSEDED, LifecycleEventStatus.COMPLETED) is False
    with pytest.raises(ValueError):
        validate_status_transition(LifecycleEventStatus.SUPERSEDED, LifecycleEventStatus.SCHEDULED)


def test_section_4_3_dependency_dag_chains_cycles_and_blocking() -> None:
    # Chain 1: Final fixing -> Final price determination -> Final settlement -> Payment -> Discharge
    g = DependencyGraph()
    chain_pairs = [
        ("EVT.FINAL_FIXING", "EVT.PRICE_DET"),
        ("EVT.PRICE_DET", "EVT.FINAL_SETTLE"),
        ("EVT.FINAL_SETTLE", "EVT.PAYMENT"),
        ("EVT.PAYMENT", "EVT.DISCHARGE"),
    ]
    for src, tgt in chain_pairs:
        g = add_dependency(g, LifecycleDependency(source_event_id=src, target_event_id=tgt))

    validate_dependency_graph(g)
    assert get_prerequisites(g, "EVT.DISCHARGE") == ("EVT.PAYMENT",)
    assert get_prerequisites(g, "EVT.DISCHARGE", transitive=True) == (
        "EVT.FINAL_FIXING",
        "EVT.FINAL_SETTLE",
        "EVT.PAYMENT",
        "EVT.PRICE_DET",
    )
    assert get_dependants(g, "EVT.FINAL_FIXING") == ("EVT.PRICE_DET",)
    assert get_dependants(g, "EVT.FINAL_FIXING", transitive=True) == (
        "EVT.DISCHARGE",
        "EVT.FINAL_SETTLE",
        "EVT.PAYMENT",
        "EVT.PRICE_DET",
    )
    assert resolve_dependencies(g, "EVT.DISCHARGE") == (
        "EVT.FINAL_FIXING",
        "EVT.PRICE_DET",
        "EVT.FINAL_SETTLE",
        "EVT.PAYMENT",
        "EVT.DISCHARGE",
    )
    assert topological_sort(g) == (
        "EVT.FINAL_FIXING",
        "EVT.PRICE_DET",
        "EVT.FINAL_SETTLE",
        "EVT.PAYMENT",
        "EVT.DISCHARGE",
    )

    # Remove & re-check
    g_removed = remove_dependency(g, "EVT.PAYMENT", "EVT.DISCHARGE")
    assert get_prerequisites(g_removed, "EVT.DISCHARGE") == ()

    # Blocking dependency check: scheduled prerequisite is NOT satisfied until observed!
    ev_fix_sched = create_scheduled_event(
        event_id="EVT.FINAL_FIXING",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.LAST_FIXING,
        scheduled_at=date(2027, 5, 20),
        status=LifecycleEventStatus.DUE,
    )
    dep_fix = LifecycleDependency(source_event_id="EVT.FINAL_FIXING", target_event_id="EVT.PRICE_DET")
    assert is_dependency_satisfied(dep_fix, {"EVT.FINAL_FIXING": ev_fix_sched}) is False
    assert len(get_blocking_dependencies(g, "EVT.PRICE_DET", {"EVT.FINAL_FIXING": ev_fix_sched})) == 1

    ev_fix_obs = create_observed_event(
        event_id="EVT.FINAL_FIXING",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.LAST_FIXING,
        occurred_at=datetime(2027, 5, 20, 16, 30, tzinfo=UTC),
        source_id="pra_feed",
        status=LifecycleEventStatus.COMPLETED,
    )
    assert is_dependency_satisfied(dep_fix, {"EVT.FINAL_FIXING": ev_fix_obs}) is True
    assert get_blocking_dependencies(g, "EVT.PRICE_DET", {"EVT.FINAL_FIXING": ev_fix_obs}) == ()

    # Cycle detection rejects normal cycles, while explicitly modelled recurring links are permitted
    g_cyc = add_dependency(g, LifecycleDependency(source_event_id="EVT.DISCHARGE", target_event_id="EVT.FINAL_FIXING"))
    cycles = detect_dependency_cycles(g_cyc)
    assert len(cycles) == 1
    with pytest.raises(ValueError, match="Circular lifecycle dependency"):
        validate_dependency_graph(g_cyc)

    g_recurring = add_dependency(
        g,
        LifecycleDependency(
            source_event_id="EVT.DISCHARGE",
            target_event_id="EVT.FINAL_FIXING",
            relationship=EventRelationship.SUBSEQUENT_CONTRACT,
        ),
    )
    assert detect_dependency_cycles(g_recurring, ignore_recurring=True) == ()
    validate_dependency_graph(g_recurring, ignore_recurring=True)


def test_section_4_4_deterministic_ordering_independent_of_insertion_order() -> None:
    # Same date (2027-05-20) shared by 4 events: must order by dependencies, priority, exchange profile, sequence, supersession
    d = date(2027, 5, 20)
    ev_last_trade = create_scheduled_event(
        event_id="EVT.1.LTD",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.LAST_TRADE,
        scheduled_at=d,
        effective_at=d,
    ).to_lifecycle_event()
    ev_expiry = create_scheduled_event(
        event_id="EVT.2.EXP",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.EXPIRY,
        scheduled_at=d,
        effective_at=d,
        dependencies=("EVT.1.LTD",),
    ).to_lifecycle_event()
    ev_settle = create_scheduled_event(
        event_id="EVT.3.FSD",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.FINAL_SETTLEMENT,
        scheduled_at=d,
        effective_at=d,
        dependencies=("EVT.2.EXP",),
    ).to_lifecycle_event()
    corr = supersede_event(
        ev_settle,
        new_event_id="EVT.4.FSD.REV1",
        reason="Settlement price correction",
        published_at=datetime(2027, 5, 20, 20, 0, tzinfo=UTC),
        recorded_at=datetime(2027, 5, 20, 20, 1, tzinfo=UTC),
    )
    assert get_correction_chain((ev_settle, corr.replacement_event), "EVT.3.FSD") == (
        ev_settle,
        corr.replacement_event,
    )
    assert resolve_latest_event((ev_settle, corr.replacement_event), "EVT.3.FSD") == corr.replacement_event

    # Shuffled permutations produce identical deterministic ordering
    perm_a = order_events((corr.replacement_event, ev_expiry, ev_last_trade, corr.superseded_original))
    perm_b = order_events((ev_last_trade, corr.superseded_original, corr.replacement_event, ev_expiry))
    expected_ids = ["EVT.1.LTD", "EVT.2.EXP", "EVT.3.FSD", "EVT.4.FSD.REV1"]
    assert [str(e.event_id) for e in perm_a] == expected_ids
    assert [str(e.event_id) for e in perm_b] == expected_ids
    validate_event_ordering(perm_a)

    # Exchange-defined ordering profile overrides default priority for independent same-day events
    ev_notice = create_scheduled_event(
        event_id="EVT.NOTICE",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.FIRST_NOTICE,
        scheduled_at=d,
        effective_at=d,
    ).to_lifecycle_event()
    ev_fix = create_scheduled_event(
        event_id="EVT.FIX",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.FIXING,
        scheduled_at=d,
        effective_at=d,
    ).to_lifecycle_event()
    # Default: FIXING (520) precedes FIRST_NOTICE (760)
    assert compare_events(ev_fix, ev_notice) < 0
    ex_profile = ExchangeOrderingProfile(
        profile_id="EX.CUSTOM",
        event_priorities={LifecycleEventType.FIRST_NOTICE: 10, LifecycleEventType.FIXING: 20},
    )
    pol = EventOrderingPolicy(exchange_profile=ex_profile)
    assert [str(e.event_id) for e in order_events((ev_fix, ev_notice), policy=pol)] == [
        "EVT.NOTICE",
        "EVT.FIX",
    ]


def test_triggers_conditions_recurrence_validation_and_lossless_serialisation() -> None:
    # Triggers & conditions
    trig = LifecycleTrigger(
        trigger_id="TRG.DATE",
        trigger_kind=LifecycleTriggerType.DATE_BASED,
        event_type=LifecycleEventType.EXPIRY,
        triggered_at=date(2027, 5, 20),
    )
    assert evaluate_trigger(trig, current_time=date(2027, 5, 19)).fired is False
    assert evaluate_trigger(trig, current_time=date(2027, 5, 20)).fired is True

    conds = (
        LifecycleCondition("C1", "notice", required=True, satisfied=None),
        LifecycleCondition("C2", "optional_note", required=False, satisfied=False),
    )
    assert evaluate_conditions(conds, facts={"C1": False}).all_required_satisfied is False
    assert evaluate_conditions(conds, facts={"C1": True}).all_required_satisfied is True

    # Recurrence using Core Calendar business days (excludes May 3 holiday + weekend)
    cal = _sample_calendar()
    rule = RecurrenceRule(
        rule_id="DAILY.VM",
        event_type=LifecycleEventType.DAILY_SETTLEMENT,
        frequency=RecurrenceFrequency.BUSINESS_DAILY,
        calendar_id="LC_EVT_CAL",
    )
    dates = expand_recurrence_dates(rule, start_date=date(2027, 4, 30), end_date=date(2027, 5, 5), calendar=cal)
    assert date(2027, 5, 3) not in dates  # holiday skipped
    assert date(2027, 5, 1) not in dates  # Saturday skipped
    assert dates == (date(2027, 4, 30), date(2027, 5, 4), date(2027, 5, 5))
    recurring_events = generate_recurring_events(
        rule,
        instrument_id="COMMODEX:CL:2027M06",
        start_date=date(2027, 4, 30),
        end_date=date(2027, 5, 5),
        calendar=cal,
    )
    assert len(recurring_events) == 3
    assert validate_events(recurring_events).is_valid is True

    # Definitions & validation
    assert get_event_definition(LifecycleEventType.FINAL_SETTLEMENT).default_class is EventClass.DERIVED
    bad_ev = LifecycleEvent(
        event_id="EVT.BAD",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.PAYMENT_DUE,
        status=LifecycleEventStatus.OCCURRED,
        scheduled_at=date(2027, 5, 25),
        payload={"event_class": "scheduled"},
    )
    val_res = validate_event(bad_ev)
    assert val_res.is_valid is False
    assert any(i.code == "LC_EVT_SCHEDULED_MARKED_OCCURRED" for i in val_res.issues)

    # Lossless JSON serialisation preserves exact date-only precision & Decimal payload
    sched = create_scheduled_event(
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.EXPIRY,
        scheduled_at=date(2027, 5, 20),
        published_at=datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
        payload={"strike_reference": Decimal("75.25")},
    )
    raw_json = event_to_json(sched)
    restored = event_from_json(raw_json)
    assert type(restored.scheduled_at) is date
    assert restored.scheduled_at == date(2027, 5, 20)
    assert restored.payload["strike_reference"] == Decimal("75.25")
    assert event_fingerprint(sched) == event_fingerprint(restored)
