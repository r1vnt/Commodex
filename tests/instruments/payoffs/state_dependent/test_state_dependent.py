"""Synthetic state dependent payoff tests."""
from __future__ import annotations
from datetime import datetime, timezone
from decimal import Decimal
import pytest
from commodex.instruments.payoffs.state_dependent import (
    AccumulationTransitionModel,
    DepletionTransitionModel,
    ExerciseHistoryState,
    ExerciseRecord,
    InventoryState,
    StateOrigin,
    StateVariableKind,
    StateVariableSchema,
    StateVariableSpec,
    StepInput,
    TargetRedemptionState,
    TerminationReason,
    TerminationState,
    apply_inventory_step,
    apply_target_step,
    branch_hypothetical_state_record,
    derive_realised_state_record,
    record_exercise,
    replay_state_transitions,
    trigger_termination,
    validate_state_record,
)
from commodex.instruments.payoffs.types import PayoffState


_UTC = timezone.utc


_T0 = datetime(2026, 6, 1, 16, 0, tzinfo=_UTC)


_T1 = datetime(2026, 6, 2, 16, 0, tzinfo=_UTC)


_T2 = datetime(2026, 6, 3, 16, 0, tzinfo=_UTC)


_T3 = datetime(2026, 6, 4, 16, 0, tzinfo=_UTC)


def test_state_transitions_replay_and_lifecycle_separation() -> None:
    schema = StateVariableSchema(
        schema_id="swing_schema",
        variables=(
            StateVariableSpec(name="cum_qty", kind=StateVariableKind.CUMULATIVE_QUANTITY, initial_value=Decimal("0"), lower_bound=Decimal("0"), upper_bound=Decimal("100"), unit="MWh"),
        ),
    )
    init_state = PayoffState(state_id="S0", as_of=_T0, values=schema.initial_values())
    realised_rec = derive_realised_state_record(
        state=init_state,
        lifecycle_snapshot_id="LC_SNAP_001",
        lifecycle_event_ids=("EV_001",),
    )
    assert validate_state_record(realised_rec, schema=schema).is_valid

    # Fork hypothetical state from realised state -> cannot promote back to REALISED_LIFECYCLE!
    hyp_rec = branch_hypothetical_state_record(realised_rec, new_state_id="SIM_0", as_of=_T0)
    assert not hyp_rec.is_realised and hyp_rec.lifecycle_snapshot_id is None
    with pytest.raises(ValueError, match="Cannot promote"):
        hyp_rec.with_updated_values(new_state_id="BAD", as_of=_T1, updates={}, origin=StateOrigin.REALISED_LIFECYCLE)

    # Replay AccumulationTransitionModel (Swing: q_t * (S_t - K), max_cumulative=100)
    model = AccumulationTransitionModel(
        state_key="cum_qty",
        increment_key="exercise_qty",
        max_cumulative=Decimal("100"),
        price_key="S",
        strike=Decimal("50"),
        currency="USD",
    )
    replay = replay_state_transitions(
        model,
        realised_rec,
        [
            StepInput(step_id="d1", timestamp=_T1, observations={"S": Decimal("60")}, actions={"exercise_qty": Decimal("40")}, lifecycle_event_id="EV_D1"),
            StepInput(step_id="d2", timestamp=_T2, observations={"S": Decimal("70")}, actions={"exercise_qty": Decimal("60")}, lifecycle_event_id="EV_D2"),
            StepInput(step_id="d3", timestamp=_T3, observations={"S": Decimal("80")}, actions={"exercise_qty": Decimal("10")}, lifecycle_event_id="EV_D3"),
        ],
    )
    # Hits max_cumulative=100 at d2 -> terminates early before d3!
    assert replay.terminated_early and len(replay.steps) == 2
    assert replay.total_payoff == Decimal("40") * Decimal("10") + Decimal("60") * Decimal("20")  # 400 + 1200 = 1600
    assert replay.final_state.state.values["cum_qty"] == Decimal("100")
    assert replay.is_realised

    # Depletion, ExerciseHistory, InventoryState, TargetRedemptionState, TerminationState
    dep_model = DepletionTransitionModel(state_key="rem", draw_key="draw", clamp_at_zero=True)
    dep_init = derive_realised_state_record(state=PayoffState(state_id="D0", as_of=_T0, values={"rem": Decimal("50")}), lifecycle_snapshot_id="LC_D")
    dep_rep = replay_state_transitions(
        dep_model,
        dep_init,
        [StepInput(step_id="s1", timestamp=_T1, actions={"draw": Decimal("30")}), StepInput(step_id="s2", timestamp=_T2, actions={"draw": Decimal("30")})],
    )
    assert dep_rep.total_payoff == Decimal("50") and dep_rep.final_state.state.values["rem"] == Decimal("0")

    eh = record_exercise(
        ExerciseHistoryState(max_exercises=2, max_cumulative_quantity=Decimal("100")),
        ExerciseRecord(decision_id="EX1", exercised_at=_T1, quantity=Decimal("40"), lifecycle_event_id="LC_EX1"),
    )
    assert eh.exercise_count == 1 and eh.remaining_exercises == 1 and eh.remaining_quantity == Decimal("60")

    inv = apply_inventory_step(
        InventoryState(inventory_level=Decimal("100"), unit="MWh", min_inventory=Decimal("0"), max_inventory=Decimal("500"), injection_efficiency=Decimal("0.9"), withdrawal_efficiency=Decimal("0.8")),
        injected=Decimal("100"),
        withdrawn=Decimal("40"),
        losses=Decimal("5"),
    )
    # 100 + 0.9*100 - 40/0.8 - 5 = 100 + 90 - 50 - 5 = 135
    assert inv.inventory_level == Decimal("135")

    tarn, paid1 = apply_target_step(TargetRedemptionState(target_cap=Decimal("100"), currency="USD"), Decimal("60"))
    tarn2, paid2 = apply_target_step(tarn, Decimal("60"))
    assert paid1 == Decimal("60") and paid2 == Decimal("40") and tarn2.is_knocked_out and tarn2.remaining_target == Decimal("0")

    term = trigger_termination(TerminationState(), reason=TerminationReason.AUTOCALL, terminated_at=_T2, lifecycle_event_id="LC_AC")
    assert term.terminated and term.reason is TerminationReason.AUTOCALL
