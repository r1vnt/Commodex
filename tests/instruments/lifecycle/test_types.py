"""Unit tests for commodex.instruments.lifecycle.types (Section 3.1)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from commodex.core.calendar.lifecycle.enums import (
    AmendmentPolicy,
    BoundaryPolicy,
    ContractEventType,
    CutoffType,
    EventRelationship,
    EventResolutionStatus,
    LifecycleCompleteness,
    LifecycleState as CalendarLifecycleState,
    LifecycleWindowType,
    TemporalPrecision,
)
from commodex.core.calendar.types import CalendarProvenance, UTCTimestamp
from commodex.core.conventions.types import ConventionSource, EffectivePeriod
from commodex.instruments.lifecycle.types import (
    LifecycleCondition,
    LifecycleContext,
    LifecycleDeadline,
    LifecycleDependency,
    LifecycleEvent,
    LifecycleEventId,
    LifecycleId,
    LifecycleMetadata,
    LifecycleReference,
    LifecycleResult,
    LifecycleRevision,
    LifecycleRule,
    LifecycleSchedule,
    LifecycleSnapshot,
    LifecycleState,
    LifecycleTransition,
    LifecycleTrigger,
    LifecycleWindow,
)
from commodex.instruments.specifications.types import SpecificationReference


def test_identifiers_and_six_distinct_timestamps_with_date_only_precision() -> None:
    lid = LifecycleId("LC.CL.2027M06")
    eid = LifecycleEventId("EVT.EXP.20270520")
    assert str(lid) == "LC.CL.2027M06"
    assert str(eid) == "EVT.EXP.20270520"
    with pytest.raises(ValueError):
        LifecycleId("   ")
    with pytest.raises(TypeError):
        LifecycleId(eid)  # cross-identifier type safety

    # Date-only scheduled/effective/occurred event MUST keep exact date (never invent midnight!)
    date_event = LifecycleEvent(
        event_id=eid,
        instrument_id="COMMODEX:CL:2027M06",
        event_type=ContractEventType.EXP,
        status=EventResolutionStatus.CONFIRMED,
        scheduled_at=date(2027, 5, 20),
        effective_at=date(2027, 5, 21),
        occurred_at=date(2027, 5, 20),
        published_at=datetime(2027, 5, 20, 19, 0, tzinfo=UTC),
        recorded_at=datetime(2027, 5, 20, 19, 5, tzinfo=UTC),
        processed_at=datetime(2027, 5, 20, 19, 6, tzinfo=UTC),
        calendar_id="SYNTH_EXCHANGE",
        rule_id="OIL.EXPIRY.T_MINUS_3",
        specification_version="1.0.0",
    )
    assert type(date_event.scheduled_at) is date
    assert type(date_event.effective_at) is date
    assert type(date_event.occurred_at) is date
    assert isinstance(date_event.published_at, UTCTimestamp)
    assert isinstance(date_event.recorded_at, UTCTimestamp)
    assert isinstance(date_event.processed_at, UTCTimestamp)
    assert date_event.is_date_only is True
    assert date_event.precision is TemporalPrecision.DATE

    # All 6 timestamps are stored distinctly and independently
    ts_map = date_event.timestamps
    assert set(ts_map.keys()) == {
        "scheduled_at",
        "effective_at",
        "occurred_at",
        "published_at",
        "recorded_at",
        "processed_at",
    }
    assert ts_map["scheduled_at"] == date(2027, 5, 20)
    assert ts_map["effective_at"] == date(2027, 5, 21)
    assert ts_map["published_at"] != ts_map["recorded_at"]
    assert ts_map["recorded_at"] != ts_map["processed_at"]

    # Point-in-time visibility check (retrospective publication/recording prevented from look-ahead)
    assert date_event.is_known_at(datetime(2027, 5, 20, 18, 0, tzinfo=UTC)) is False
    assert date_event.is_known_at(datetime(2027, 5, 20, 19, 10, tzinfo=UTC)) is True

    # Naive datetime is explicitly rejected (no silent timezone assumption)
    with pytest.raises(ValueError):
        LifecycleEvent(
            event_id="EVT.NAIVE",
            instrument_id="COMMODEX:CL:2027M06",
            event_type=ContractEventType.EXP,
            status=EventResolutionStatus.CALCULATED,
            scheduled_at=datetime(2027, 5, 20, 14, 30),  # naive!
        )

    # Self-dependency and self-supersession are rejected
    with pytest.raises(ValueError):
        LifecycleEvent(
            event_id="EVT.SELF",
            instrument_id="COMMODEX:CL:2027M06",
            event_type=ContractEventType.EXP,
            status=EventResolutionStatus.CALCULATED,
            dependencies=("EVT.SELF",),
        )
    with pytest.raises(ValueError):
        LifecycleEvent(
            event_id="EVT.SELF",
            instrument_id="COMMODEX:CL:2027M06",
            event_type=ContractEventType.EXP,
            status=EventResolutionStatus.CALCULATED,
            supersedes_event_id="EVT.SELF",
        )


def test_window_deadline_dependency_condition_trigger_and_rule() -> None:
    # Date-only window retains date precision and rejects implicit timestamp comparison
    win = LifecycleWindow(
        window_id="WIN.NOTICE",
        window_type=LifecycleWindowType.NOTICE,
        start=date(2027, 5, 1),
        end=date(2027, 5, 15),
        start_boundary=BoundaryPolicy.INCLUSIVE,
        end_boundary=BoundaryPolicy.EXCLUSIVE,
    )
    assert win.is_date_only is True
    assert win.contains(date(2027, 5, 1)) is True
    assert win.contains(date(2027, 5, 14)) is True
    assert win.contains(date(2027, 5, 15)) is False
    with pytest.raises(TypeError):
        win.contains(datetime(2027, 5, 10, 12, 0, tzinfo=UTC))

    # Timestamp deadline with grace period
    dl = LifecycleDeadline(
        deadline_id="DL.EXERCISE",
        event_id="EVT.EX",
        deadline_at=datetime(2027, 5, 20, 17, 0, tzinfo=UTC),
        cutoff_type=CutoffType.FIXED_UTC_TIME,
        timezone="UTC",
        grace_period=timedelta(minutes=15),
    )
    assert dl.is_date_only is False
    assert dl.is_past(datetime(2027, 5, 20, 17, 10, tzinfo=UTC)) is False
    assert dl.is_past(datetime(2027, 5, 20, 17, 20, tzinfo=UTC)) is True

    # Dependency, Condition, Trigger, Rule
    dep = LifecycleDependency(
        source_event_id="EVT.LTD",
        target_event_id="EVT.FND",
        relationship=EventRelationship.SAME_CONTRACT,
        min_lag=timedelta(days=1),
        max_lag=timedelta(days=5),
    )
    assert dep.required is True
    with pytest.raises(ValueError):
        LifecycleDependency(source_event_id="EVT.A", target_event_id="EVT.A")

    cond = LifecycleCondition(
        condition_id="COND.NOTICE_DELIVERED",
        condition_type="documentary",
        required=True,
        satisfied=True,
        evaluated_at=date(2027, 5, 2),
        parameters={"notice_form": "FND_STANDARD"},
    )
    assert type(cond.evaluated_at) is date

    trig = LifecycleTrigger(
        trigger_id="TRG.EXCHANGE.AMEND",
        trigger_kind="external",
        event_type=ContractEventType.EXP,
        triggered_at=datetime(2027, 5, 18, 10, 0, tzinfo=UTC),
        published_at=datetime(2027, 5, 18, 9, 55, tzinfo=UTC),
        recorded_at=datetime(2027, 5, 18, 10, 1, tzinfo=UTC),
        source_id="EXCHANGE_NOTICE_42",
    )
    assert trig.source_id == "EXCHANGE_NOTICE_42"

    rule = LifecycleRule(
        rule_id="RULE.OIL.EXP",
        event_type=ContractEventType.EXP,
        calendar_id="SYNTH_EXCHANGE",
        anchor_type="contract_month_start",
        offset_days=-3,
        amendment_policy=AmendmentPolicy.FREEZE_UNLESS_OFFICIAL_OVERRIDE,
        specification_version="1.0.0",
        effective_period=EffectivePeriod(start=date(2026, 1, 1)),
    )
    assert rule.offset_days == -3


def test_schedule_context_state_transition_result_revision_snapshot_and_reference() -> None:
    meta = LifecycleMetadata(
        source_type="exchange_rulebook",
        provider_id="synth_exchange",
        description="Synthetic oil futures lifecycle",
        sources=(
            CalendarProvenance(source="synth_exchange"),
            ConventionSource(provider="custom", source_id="user_defined"),
        ),
        tags=frozenset({"energy", "futures"}),
        attributes={"exchange_notice": "2027-01"},
    )
    ev1 = LifecycleEvent(
        event_id="EVT.LTD",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=ContractEventType.LTD,
        status=EventResolutionStatus.CONFIRMED,
        scheduled_at=date(2027, 5, 20),
        published_at=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
        metadata=meta,
    )
    ev2 = LifecycleEvent(
        event_id="EVT.FSD",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=ContractEventType.FSD,
        status=EventResolutionStatus.CALCULATED,
        scheduled_at=date(2027, 5, 25),
        dependencies=("EVT.LTD",),
        published_at=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
    )

    # Schedule orders deterministically regardless of insertion order
    sched = LifecycleSchedule(
        schedule_id="SCHED.CL.2027M06",
        lifecycle_id="LC.CL.2027M06",
        instrument_id="COMMODEX:CL:2027M06",
        events=(ev2, ev1),
        as_of=datetime(2027, 1, 15, tzinfo=UTC),
        calendar_versions={"SYNTH_EXCHANGE": "1.0.0"},
        completeness=LifecycleCompleteness.COMPLETE,
    )
    assert [str(e.event_id) for e in sched.events] == ["EVT.LTD", "EVT.FSD"]
    assert sched.get_event("EVT.LTD") == ev1
    assert sched.events_by_type(ContractEventType.FSD) == (ev2,)
    assert len(sched.known_as_of(datetime(2027, 1, 1, tzinfo=UTC))) == 2

    ctx = LifecycleContext(
        lifecycle_id="LC.CL.2027M06",
        instrument_id="COMMODEX:CL:2027M06",
        product_id="CL",
        commodity_id="CRUDE_OIL",
        specification_reference=SpecificationReference("SYNTH.CL.FUT", "1.0.0"),
        effective_date=date(2027, 5, 20),
        as_of=datetime(2027, 5, 20, 12, 0, tzinfo=UTC),
        processing_time=datetime(2027, 5, 20, 12, 1, tzinfo=UTC),
        timezone="UTC",
        calendar_ids=("SYNTH_EXCHANGE",),
    )
    assert ctx.effective_date == date(2027, 5, 20)

    s_before = LifecycleState(
        lifecycle_id="LC.CL.2027M06",
        instrument_id="COMMODEX:CL:2027M06",
        state=CalendarLifecycleState.TRADING,
        as_of=datetime(2027, 5, 20, 12, 0, tzinfo=UTC),
        pending_event_ids=("EVT.LTD", "EVT.FSD"),
    )
    s_after = LifecycleState(
        lifecycle_id="LC.CL.2027M06",
        instrument_id="COMMODEX:CL:2027M06",
        state=CalendarLifecycleState.TRADING_TERMINATED,
        as_of=datetime(2027, 5, 20, 21, 0, tzinfo=UTC),
        completed_event_ids=("EVT.LTD",),
        pending_event_ids=("EVT.FSD",),
    )
    trans = LifecycleTransition(
        transition_id="TR.1",
        lifecycle_id="LC.CL.2027M06",
        instrument_id="COMMODEX:CL:2027M06",
        from_state=CalendarLifecycleState.TRADING,
        to_state=CalendarLifecycleState.TRADING_TERMINATED,
        trigger_event_id="EVT.LTD",
        effective_at=date(2027, 5, 20),
        processed_at=datetime(2027, 5, 20, 21, 1, tzinfo=UTC),
        reason="Last trading date reached",
    )
    res = LifecycleResult(
        result_id="RES.1",
        lifecycle_id="LC.CL.2027M06",
        instrument_id="COMMODEX:CL:2027M06",
        event=ev1,
        prior_state=s_before,
        new_state=s_after,
        transitions=(trans,),
        processed_at=datetime(2027, 5, 20, 21, 1, tzinfo=UTC),
    )
    assert res.new_state == s_after

    rev = LifecycleRevision(
        revision_id="REV.2",
        lifecycle_id="LC.CL.2027M06",
        instrument_id="COMMODEX:CL:2027M06",
        version="2.0.0",
        supersedes_revision_id="REV.1",
        affected_event_ids=("EVT.FSD",),
        changes={"scheduled_at": "2027-05-26"},
        effective_at=date(2027, 5, 21),
        published_at=datetime(2027, 5, 21, 8, 0, tzinfo=UTC),
        recorded_at=datetime(2027, 5, 21, 8, 5, tzinfo=UTC),
        processed_at=datetime(2027, 5, 21, 8, 6, tzinfo=UTC),
        reason="Exchange settlement date amendment",
    )

    snap1 = LifecycleSnapshot(
        snapshot_id="SNAP.1",
        lifecycle_id="LC.CL.2027M06",
        instrument_id="COMMODEX:CL:2027M06",
        state=s_after,
        as_of=datetime(2027, 5, 21, 9, 0, tzinfo=UTC),
        schedule=sched,
        events=(ev2, ev1),
        transitions=(trans,),
        revisions=(rev,),
    )
    snap2 = LifecycleSnapshot(
        snapshot_id="SNAP.1",
        lifecycle_id="LC.CL.2027M06",
        instrument_id="COMMODEX:CL:2027M06",
        state=s_after,
        as_of=datetime(2027, 5, 21, 9, 0, tzinfo=UTC),
        schedule=sched,
        events=(ev1, ev2),
        transitions=(trans,),
        revisions=(rev,),
    )
    assert snap1.fingerprint == snap2.fingerprint
    assert len(snap1.fingerprint) == 64

    ref = LifecycleReference(
        lifecycle_id="LC.CL.2027M06",
        version="2.0.0",
        instrument_id="COMMODEX:CL:2027M06",
        provider_id="synth_exchange",
        effective_date=date(2027, 5, 21),
    )
    assert ref.version == "2.0.0"
