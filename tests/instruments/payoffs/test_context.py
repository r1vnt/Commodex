"""Unit tests for Section 4 — Payoff context (commodex.instruments.payoffs.context)."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar.types import UTCTimestamp
from commodex.instruments.base.types import InstrumentReference
from commodex.instruments.lifecycle.types import LifecycleId, LifecycleSnapshot, LifecycleState
from commodex.instruments.observables.snapshots import ObservationSnapshotBuilder
from commodex.instruments.payoffs import context as payoff_context_mod
from commodex.instruments.payoffs import types as payoff_types_mod
from commodex.instruments.payoffs.context import (
    ExerciseDecision,
    PayoffContext,
    PayoffParameters,
    create_partial_context,
    create_realised_context,
    create_scenario_context,
    create_simulated_context,
    create_symbolic_context,
    validate_payoff_context,
)
from commodex.instruments.payoffs.enums import EvaluationMode, NumericalBackend
from commodex.instruments.payoffs.types import PayoffNumericalPolicy, PayoffState
from commodex.instruments.specifications.identifiers import InstrumentId

T = datetime(2027, 7, 1, 18, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


def _lifecycle_snap(as_of: datetime) -> LifecycleSnapshot:
    lid = LifecycleId("LC.OPT.CRUDE.DEC27")
    iid = InstrumentId("OPT.CRUDE.DEC27.C80")
    return LifecycleSnapshot(
        snapshot_id="lc-snap-1",
        lifecycle_id=lid,
        instrument_id=iid,
        state=LifecycleState(lifecycle_id=lid, instrument_id=iid, state="active", as_of=UTCTimestamp(as_of)),
        as_of=UTCTimestamp(as_of),
    )


def test_unified_context_identity_and_all_five_evaluation_modes() -> None:
    assert payoff_types_mod.PayoffContext is payoff_context_mod.PayoffContext

    obs_snap = ObservationSnapshotBuilder(
        snapshot_id="obs-snap-t",
        knowledge_time=T,
        implementation_version="commodex-0.1.0",
    ).build()
    lc_snap = _lifecycle_snap(T)
    inst_ref = InstrumentReference(instrument_id=InstrumentId("OPT.CRUDE.DEC27.C80"))
    params = PayoffParameters(strike=Decimal("80.00"), quantity=Decimal("1000"), currency="USD", unit="USD/bbl")
    confirmed_ex = ExerciseDecision(
        decision_id="ex-confirmed",
        exercised=True,
        decision_time=T,
        exercise_quantity=Decimal("1000"),
        is_confirmed_realised=True,
        lifecycle_event_reference="EVT.EXERCISE.001",
    )

    # 1. REALISED mode
    ctx_real = create_realised_context(
        effective_at=T,
        knowledge_time=T,
        instrument_reference=inst_ref,
        observation_snapshot=obs_snap,
        contractual_parameters=params,
        lifecycle_snapshot=lc_snap,
        exercise_decisions=(confirmed_ex,),
        realised_observations={"FINAL_SETTLE": Decimal("86.50")},
        currency="USD",
    )
    assert ctx_real.is_realised_mode is True
    assert ctx_real.has_injected_resolver is False
    assert ctx_real.get_observation_value("FINAL_SETTLE") == (Decimal("86.50"), True, "realised")
    assert ctx_real.get_observation_value("MISSING_OBS") == (None, False, "unresolved")
    assert ctx_real.get_exercise_decision("ex-confirmed") == confirmed_ex
    assert validate_payoff_context(ctx_real).is_valid

    # 2. PARTIAL mode (known vs unresolved components without zero coercion)
    ctx_part = create_partial_context(
        effective_at=T,
        knowledge_time=T,
        realised_observations={"FIX_1": Decimal("75.00")},
    )
    assert ctx_part.is_partial_mode is True
    assert ctx_part.get_observation_value("FIX_1") == (Decimal("75.00"), True, "realised")
    assert ctx_part.get_observation_value("FIX_2") == (None, False, "unresolved")

    # 3. SCENARIO mode (hypothetical observations strictly tagged as scenario)
    ctx_scen = create_scenario_context(
        effective_at=T,
        knowledge_time=T,
        hypothetical_observations={"SPOT": Decimal("110.00")},
    )
    assert ctx_scen.is_hypothetical_mode is True
    assert ctx_scen.get_observation_value("SPOT") == (Decimal("110.00"), True, "scenario")

    # 4. SIMULATED mode (American option with explicit external exercise policy — never assumed optimal!)
    sim_ex = ExerciseDecision(
        decision_id="sim-ex-step5",
        exercised=True,
        decision_time=T + DAY,
        is_confirmed_realised=False,
        exercise_policy_reference="POLICY.LSMC.AMERICAN.V1",
    )
    ctx_sim = create_simulated_context(
        effective_at=T + DAY,
        knowledge_time=T,
        hypothetical_observations={"PATH": (Decimal("80"), Decimal("92"))},
        exercise_decisions=(sim_ex,),
        numerical_policy=PayoffNumericalPolicy(backend=NumericalBackend.FLOAT64),
    )
    assert ctx_sim.evaluation_mode is EvaluationMode.SIMULATED
    assert ctx_sim.get_exercise_decision() == sim_ex
    assert ctx_sim.get_observation_value("PATH")[2] == "simulated"

    # 5. SYMBOLIC mode (never numerically evaluates observations)
    ctx_sym = create_symbolic_context(effective_at=T, knowledge_time=T, contractual_parameters=params)
    assert ctx_sym.is_symbolic_mode is True
    assert ctx_sym.get_observation_value("FINAL_SETTLE") == (None, False, "symbolic_unevaluated")


def test_section_4_2_guarantees_pit_isolation_immutability_and_no_system_clock() -> None:
    # 1. No implicit system-clock defaults: omitting effective_at or knowledge_time raises TypeError
    with pytest.raises(TypeError):
        PayoffContext(evaluation_mode=EvaluationMode.REALISED)  # type: ignore[call-arg]

    # 2. Naive datetime rejected
    with pytest.raises((TypeError, ValueError)):
        PayoffContext(
            evaluation_mode=EvaluationMode.REALISED,
            effective_at=datetime(2027, 7, 1, 18, 0),
            knowledge_time=T,
        )

    # 3. Look-ahead observation_snapshot rejected
    future_obs_snap = ObservationSnapshotBuilder(
        snapshot_id="obs-future",
        knowledge_time=T + HOUR,
        implementation_version="commodex-0.1.0",
    ).build()
    with pytest.raises(ValueError, match="look-ahead bias is prohibited"):
        create_realised_context(effective_at=T, knowledge_time=T, observation_snapshot=future_obs_snap)

    # 4. Look-ahead lifecycle_snapshot rejected
    with pytest.raises(ValueError, match="lifecycle_snapshot as_of"):
        create_realised_context(effective_at=T, knowledge_time=T, lifecycle_snapshot=_lifecycle_snap(T + HOUR))

    # 5. Hypothetical observations rejected in REALISED and PARTIAL modes
    with pytest.raises(ValueError, match="hypothetical_observations cannot be supplied in EvaluationMode.REALISED"):
        PayoffContext(
            evaluation_mode=EvaluationMode.REALISED,
            effective_at=T,
            knowledge_time=T,
            hypothetical_observations={"SPOT": Decimal("99")},
        )
    with pytest.raises(ValueError, match="hypothetical_observations cannot be mixed into EvaluationMode.PARTIAL"):
        PayoffContext(
            evaluation_mode=EvaluationMode.PARTIAL,
            effective_at=T,
            knowledge_time=T,
            hypothetical_observations={"SPOT": Decimal("99")},
        )

    # 6. Unconfirmed simulated exercise decision rejected in REALISED mode
    unconfirmed_ex = ExerciseDecision(
        decision_id="sim-ex",
        exercised=True,
        decision_time=T,
        is_confirmed_realised=False,
    )
    with pytest.raises(ValueError, match="not confirmed realised"):
        create_realised_context(effective_at=T, knowledge_time=T, exercise_decisions=(unconfirmed_ex,))

    # 7. Future contractual state flagged by validate_payoff_context
    future_state = PayoffState(state_id="st-fut", as_of=T + DAY)
    ctx_bad_state = create_simulated_context(
        effective_at=T,
        knowledge_time=T,
        hypothetical_observations={"S": Decimal("80")},
        contractual_state=future_state,
    )
    v_rep = validate_payoff_context(ctx_bad_state)
    assert not v_rep.is_valid
    assert any(i.code == "STATE_EXCEEDS_KNOWLEDGE_TIME" for i in v_rep.errors)

    # 8. Deep immutability on context & observations mapping
    ctx = create_realised_context(effective_at=T, knowledge_time=T, realised_observations={"S": Decimal("80")})
    with pytest.raises(FrozenInstanceError):
        ctx.knowledge_time = T + DAY  # type: ignore[misc]
    with pytest.raises(TypeError):
        ctx.realised_observations["S"] = Decimal("99")  # type: ignore[index]
