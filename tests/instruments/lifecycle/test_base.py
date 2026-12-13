"""Unit tests for commodex.instruments.lifecycle.base."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from commodex.instruments.lifecycle.base import (
    BaseLifecycle,
    InstrumentLifecycle,
    LifecycleEvent,
    LifecycleProcessor,
    LifecycleResult,
    LifecycleSnapshot,
    LifecycleTransition,
)
from commodex.instruments.lifecycle.enums import (
    CalendarLifecycleState,
    LifecycleEventStatus,
    LifecycleEventType,
)
from commodex.instruments.lifecycle.types import LifecycleContext, LifecycleState


@dataclass(frozen=True)
class _MockObligation:
    obligation_id: str
    status: str
    recorded_at: datetime | None = None


class _FixingProcessor(LifecycleProcessor):
    """Processor requiring benchmark fixing observations (different inputs from exercise/delivery)."""

    def supported_event_types(self) -> frozenset[LifecycleEventType]:
        return frozenset({LifecycleEventType.FIXING})

    def validate_inputs(
        self,
        event: LifecycleEvent,
        inputs: Mapping[str, object],
        context: LifecycleContext | None = None,
    ) -> None:
        super().validate_inputs(event, inputs, context)
        if "observed_price" not in inputs:
            raise ValueError("FIXING event requires 'observed_price'")

    def process_event(
        self,
        lifecycle: BaseLifecycle,
        event: LifecycleEvent,
        *,
        inputs: Mapping[str, object] | None = None,
        context: LifecycleContext | None = None,
    ) -> LifecycleResult:
        data = dict(inputs or {})
        self.validate_inputs(event, data, context)
        prior = lifecycle.get_state()
        new_state = LifecycleState(
            lifecycle_id=lifecycle.lifecycle_id,
            instrument_id=lifecycle.instrument_id,
            state=CalendarLifecycleState.FIXING_COMPLETE,
            completed_event_ids=(*prior.completed_event_ids, event.event_id),
        )
        return LifecycleResult(
            result_id=f"RES.{event.event_id}",
            lifecycle_id=lifecycle.lifecycle_id,
            instrument_id=lifecycle.instrument_id,
            event=event,
            prior_state=prior,
            new_state=new_state,
            processed_at=datetime(2027, 5, 20, 16, 0, tzinfo=UTC),
        )


def _sample_lifecycle() -> InstrumentLifecycle:
    e_trade = LifecycleEvent(
        event_id="EVT.FTD",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.FIRST_TRADE,
        status=LifecycleEventStatus.COMPLETED,
        scheduled_at=date(2026, 6, 1),
        occurred_at=date(2026, 6, 1),
        published_at=datetime(2026, 5, 1, tzinfo=UTC),
    )
    e_ltd = LifecycleEvent(
        event_id="EVT.LTD",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.LAST_TRADE,
        status=LifecycleEventStatus.SCHEDULED,
        scheduled_at=date(2027, 5, 20),
        dependencies=("EVT.FTD",),
        published_at=datetime(2026, 5, 1, tzinfo=UTC),
    )
    e_fsd = LifecycleEvent(
        event_id="EVT.FSD",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.FINAL_SETTLEMENT,
        status=LifecycleEventStatus.SCHEDULED,
        scheduled_at=date(2027, 5, 25),
        dependencies=("EVT.LTD",),
        published_at=datetime(2026, 5, 1, tzinfo=UTC),
    )
    tr1 = LifecycleTransition(
        transition_id="TR.1",
        lifecycle_id="LC.CL.2027M06",
        instrument_id="COMMODEX:CL:2027M06",
        from_state=CalendarLifecycleState.LISTED,
        to_state=CalendarLifecycleState.TRADING,
        trigger_event_id="EVT.FTD",
        effective_at=date(2026, 6, 1),
        occurred_at=date(2026, 6, 1),
        recorded_at=datetime(2026, 6, 1, 8, 0, tzinfo=UTC),
    )
    return InstrumentLifecycle(
        lifecycle_id="LC.CL.2027M06",
        instrument_id="COMMODEX:CL:2027M06",
        version="1.0.0",
        specification_version="1.0.0",
        initial_state=CalendarLifecycleState.LISTED,
        events=(e_fsd, e_trade, e_ltd),
        transitions=(tr1,),
        obligations=(
            _MockObligation("OB.SETTLED", "settled", datetime(2026, 6, 2, tzinfo=UTC)),
            _MockObligation("OB.OPEN", "pending", datetime(2027, 5, 20, tzinfo=UTC)),
        ),
    )


def test_base_lifecycle_required_functionality() -> None:
    lc = _sample_lifecycle()
    lc.validate()

    # Deterministic event ordering & dependencies
    events = lc.get_events()
    assert [str(e.event_id) for e in events] == ["EVT.FTD", "EVT.LTD", "EVT.FSD"]
    deps = lc.get_dependencies()
    assert len(deps) == 2
    assert len(lc.get_dependencies("EVT.FSD")) == 1
    assert lc.get_dependencies("EVT.FSD")[0].source_event_id == "EVT.LTD"

    # Current state & point-in-time historical state
    cur_state = lc.get_state()
    assert cur_state.state is CalendarLifecycleState.TRADING
    assert "EVT.FTD" in cur_state.completed_event_ids
    assert "EVT.LTD" in cur_state.pending_event_ids

    hist_state = lc.get_state_as_of(datetime(2026, 5, 15, tzinfo=UTC))
    assert hist_state.state is CalendarLifecycleState.LISTED  # before TR.1 on 2026-06-01

    # Next & previous event navigation
    nxt = lc.get_next_event(date(2027, 1, 1))
    assert nxt is not None and str(nxt.event_id) == "EVT.LTD"
    prev = lc.get_previous_event(date(2027, 1, 1))
    assert prev is not None and str(prev.event_id) == "EVT.FTD"

    # Active / complete / terminated predicates
    assert lc.is_active() is True
    assert lc.is_complete() is False
    assert lc.is_terminated() is False

    # Outstanding obligations (filters out settled obligations & respects as_of)
    open_obs = lc.get_outstanding_obligations()
    assert len(open_obs) == 1 and open_obs[0].obligation_id == "OB.OPEN"
    assert lc.get_outstanding_obligations(as_of=datetime(2027, 1, 1, tzinfo=UTC)) == ()

    # Deterministic fingerprint & snapshot/schedule projections
    lc2 = _sample_lifecycle()
    assert lc.fingerprint() == lc2.fingerprint()
    assert len(lc.fingerprint()) == 64

    snap = lc.to_snapshot("SNAP.1", as_of=datetime(2027, 1, 1, tzinfo=UTC))
    assert isinstance(snap, LifecycleSnapshot)
    assert snap.state.state is CalendarLifecycleState.TRADING


def test_lifecycle_validation_cycles_completion_termination_and_processor() -> None:
    # Dependency cycle rejected
    e_a = LifecycleEvent(
        event_id="EVT.A",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.FIRST_NOTICE,
        status=LifecycleEventStatus.SCHEDULED,
        dependencies=("EVT.B",),
    )
    e_b = LifecycleEvent(
        event_id="EVT.B",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.FIRST_DELIVERY,
        status=LifecycleEventStatus.SCHEDULED,
        dependencies=("EVT.A",),
    )
    cyclic = InstrumentLifecycle(
        lifecycle_id="LC.CYCLIC",
        instrument_id="COMMODEX:CL:2027M06",
        events=(e_a, e_b),
    )
    with pytest.raises(ValueError, match="Circular lifecycle event dependency"):
        cyclic.validate()

    # Completed and terminated lifecycles
    completed_lc = InstrumentLifecycle(
        lifecycle_id="LC.DONE",
        instrument_id="COMMODEX:CL:2027M06",
        events=(
            LifecycleEvent(
                event_id="EVT.DISCHARGE",
                instrument_id="COMMODEX:CL:2027M06",
                event_type=LifecycleEventType.DISCHARGE,
                status=LifecycleEventStatus.COMPLETED,
                occurred_at=date(2027, 6, 1),
            ),
        ),
    )
    assert completed_lc.is_complete() is True
    assert completed_lc.is_active() is False

    terminated_lc = InstrumentLifecycle(
        lifecycle_id="LC.TERM",
        instrument_id="COMMODEX:CL:2027M06",
        events=(
            LifecycleEvent(
                event_id="EVT.EARLY",
                instrument_id="COMMODEX:CL:2027M06",
                event_type=LifecycleEventType.EARLY_TERMINATION,
                status=LifecycleEventStatus.COMPLETED,
                occurred_at=date(2027, 3, 1),
            ),
        ),
    )
    assert terminated_lc.is_terminated() is True
    assert terminated_lc.is_active() is False

    # Event-specific LifecycleProcessor enforces event type and required inputs
    proc = _FixingProcessor()
    fixing_ev = LifecycleEvent(
        event_id="EVT.FIX.1",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.FIXING,
        status=LifecycleEventStatus.DUE,
        scheduled_at=date(2027, 5, 20),
    )
    exercise_ev = LifecycleEvent(
        event_id="EVT.EX.1",
        instrument_id="COMMODEX:CL:2027M06",
        event_type=LifecycleEventType.EXERCISE,
        status=LifecycleEventStatus.DUE,
        scheduled_at=date(2027, 5, 20),
    )
    assert proc.can_process(fixing_ev) is True
    assert proc.can_process(exercise_ev) is False

    lc = _sample_lifecycle()
    with pytest.raises(ValueError, match="observed_price"):
        proc.process_event(lc, fixing_ev, inputs={})
    with pytest.raises(ValueError, match="cannot process"):
        proc.process_event(lc, exercise_ev, inputs={"observed_price": Decimal("75")})

    res = proc.process_event(lc, fixing_ev, inputs={"observed_price": Decimal("75.25")})
    assert res.new_state is not None and res.new_state.state is CalendarLifecycleState.FIXING_COMPLETE
