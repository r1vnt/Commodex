"""Comprehensive tests for Sections 31–33: Path-Dependent, State-Dependent, Settlement Outcomes, and Payoff Results."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import pytest

from commodex.core.conventions.enums import RoundingMode
from commodex.instruments.observables.types import ObservationReference
from commodex.instruments.payoffs.conditional.comparison import ComparisonOperator
from commodex.instruments.payoffs.context import PayoffContext
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus, PayoffOutcomeType
from commodex.instruments.payoffs.path_dependent import (
    CrossingDirection,
    CrossingPayoff,
    CumulativePathPayoff,
    ExtremaKind,
    OccupationTimePayoff,
    PathCompletenessPolicy,
    PathObservationRequirement,
    ResettingPathPayoff,
    RollingAveragePayoff,
    RunningAveragePayoff,
    RunningExtremaPayoff,
    SequencePathPayoff,
    SequenceStepPredicate,
    build_historical_path_state,
    check_path_requirements,
    compute_occupation,
    compute_running_average,
    compute_running_extrema,
    continue_path_from_history,
    detect_threshold_crossings,
    evaluate_partial_path,
    validate_path_dependent_payoff,
)
from commodex.instruments.payoffs.results import (
    ConditionalResultComponent,
    ConsumedObservationRecord,
    DiagnosticSeverity,
    EntitlementResultComponent,
    IncompatibleAggregationError,
    MonetaryResultComponent,
    PayoffDiagnostic,
    PayoffResult as StructuredPayoffResult,
    PhysicalResultComponent,
    PositionResultComponent,
    QuantityResultComponent,
    ScalarResultComponent,
    ScenarioResultEntry,
    ScenarioResultSet,
    ServiceResultComponent,
    aggregate_monetary_components,
    aggregate_payoff_results,
    aggregate_quantity_components,
    build_composite_result,
    build_partial_result,
    build_unresolved_result,
    group_compatible_components,
    validate_payoff_result,
)
from commodex.instruments.payoffs.settlement import (
    CashSettlementOutcome,
    ConditionalSettlementOutcome,
    EntitlementSettlementOutcome,
    HybridSettlementOutcome,
    InstrumentCreationOutcome,
    NoFurtherObligationOutcome,
    ObligationDirection,
    PhysicalSettlementOutcome,
    PositionCreationOutcome,
    PositionDirection,
    ProvisionalSettlementOutcome,
    ResidualSettlementOutcome,
    ServiceSettlementOutcome,
    apply_settlement_rounding,
    convert_cash_settlement_currency,
    map_payoff_result_to_settlement_outcome,
    validate_settlement_outcome,
)
from commodex.instruments.payoffs.state_dependent import (
    AccumulationTransitionModel,
    CallableStateTransition,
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
from commodex.instruments.payoffs.types import (
    PayoffReference,
    PayoffRequirement,
    PayoffResult as CorePayoffResult,
    PayoffState,
)

_UTC = timezone.utc
_T0 = datetime(2026, 6, 1, 16, 0, tzinfo=_UTC)
_T1 = datetime(2026, 6, 2, 16, 0, tzinfo=_UTC)
_T2 = datetime(2026, 6, 3, 16, 0, tzinfo=_UTC)
_T3 = datetime(2026, 6, 4, 16, 0, tzinfo=_UTC)


def _ctx(obs: dict[str, Any]) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=_T0,
        knowledge_time=_T0,
        hypothetical_observations=obs,
    )


# ---------------------------------------------------------------------------
# 1. All 62 required modules across Sections 31, 32, 33 are importable
# ---------------------------------------------------------------------------
_MODULE_LIST = (
    *(
        f"commodex.instruments.payoffs.path_dependent.{m}" if m != "__init__" else "commodex.instruments.payoffs.path_dependent"
        for m in (
            "__init__",
            "base",
            "path_requirements",
            "extrema",
            "cumulative",
            "running_average",
            "rolling_average",
            "crossing",
            "occupation",
            "sequence",
            "reset",
            "historical_state",
            "partial_path",
            "continuation",
            "validation",
        )
    ),
    *(
        f"commodex.instruments.payoffs.state_dependent.{m}" if m != "__init__" else "commodex.instruments.payoffs.state_dependent"
        for m in (
            "__init__",
            "base",
            "state",
            "state_variables",
            "transitions",
            "accumulation",
            "depletion",
            "exercise_history",
            "inventory_state",
            "target_state",
            "termination_state",
            "replay",
            "validation",
        )
    ),
    *(
        f"commodex.instruments.payoffs.settlement.{m}" if m != "__init__" else "commodex.instruments.payoffs.settlement"
        for m in (
            "__init__",
            "types",
            "cash",
            "physical",
            "entitlement",
            "position_creation",
            "instrument_creation",
            "service",
            "hybrid",
            "conditional",
            "provisional",
            "residual",
            "rounding",
            "currency_conversion",
            "outcome_mapping",
            "validation",
        )
    ),
    *(
        f"commodex.instruments.payoffs.results.{m}" if m != "__init__" else "commodex.instruments.payoffs.results"
        for m in (
            "__init__",
            "base",
            "types",
            "scalar",
            "monetary",
            "quantity",
            "physical",
            "entitlement",
            "position",
            "service",
            "composite",
            "conditional",
            "partial",
            "unresolved",
            "scenario",
            "aggregation",
            "diagnostics",
            "validation",
        )
    ),
)


@pytest.mark.parametrize("mod_path", _MODULE_LIST)
def test_all_section_31_to_33_modules_importable(mod_path: str) -> None:
    assert importlib.import_module(mod_path) is not None


# ---------------------------------------------------------------------------
# 2. Section 31.1: Path-Dependent Infrastructure
# ---------------------------------------------------------------------------
def test_path_extrema_cumulative_running_and_rolling_averages() -> None:
    path = [Decimal("100"), Decimal("120"), Decimal("90"), Decimal("110")]
    ctx = _ctx({"P": path})

    ext = compute_running_extrema(path)
    assert ext.running_max == Decimal("120") and ext.running_min == Decimal("90")
    assert ext.max_drawdown == Decimal("30") and ext.max_runup == Decimal("20")

    ext_p = RunningExtremaPayoff(
        payoff_id="dd_payoff", path_key="P", extrema_kind=ExtremaKind.MAX_DRAWDOWN, currency="USD", quantity=Decimal("10")
    )
    assert ext_p.evaluate(ctx).value == Decimal("300")

    cum_p = CumulativePathPayoff(
        payoff_id="cum_p", path_key="P", currency="USD", strike=Decimal("400"), multiplier=Decimal("5"), cap=Decimal("150")
    )
    assert cum_p.evaluate(ctx).value == Decimal("100")  # (420 - 400) * 5 = 100

    w_avg = compute_running_average([Decimal("10"), Decimal("20")], weights=[Decimal("1"), Decimal("3")])
    assert w_avg.final_average == Decimal("17.5")

    run_p = RunningAveragePayoff(payoff_id="run_avg", path_key="P", currency="USD", strike=Decimal("100"), is_option=True, quantity=Decimal("20"))
    assert run_p.evaluate(ctx).value == Decimal("100")  # mean 105 - 100 = 5 * 20

    roll_p = RollingAveragePayoff(payoff_id="roll_avg", path_key="P", window_size=2, currency="USD", selection="max")
    # 2-step rolling averages: 110, 105, 100 -> max = 110
    assert roll_p.evaluate(ctx).value == Decimal("110")
    assert validate_path_dependent_payoff(roll_p).is_valid


def test_path_crossing_occupation_sequence_reset_and_continuation() -> None:
    path = [Decimal("75"), Decimal("85"), Decimal("82"), Decimal("78"), Decimal("92")]
    ctx = _ctx({"P": path})

    cross = detect_threshold_crossings(path, level=Decimal("80"), direction=CrossingDirection.UPWARD, strict_transition=True)
    assert cross.crossing_count == 2 and cross.first_crossing_index == 1  # 75->85 and 78->92

    cross_p = CrossingPayoff(
        payoff_id="cross_p", path_key="P", level=Decimal("80"), currency="USD", strict_transition=True, payout_per_crossing=Decimal("50")
    )
    assert cross_p.evaluate(ctx).value == Decimal("100")

    occ = compute_occupation(path, lower_bound=Decimal("78"), upper_bound=Decimal("85"))
    assert occ.occupied_steps == 3 and occ.max_consecutive_steps == 3
    occ_p = OccupationTimePayoff(
        payoff_id="occ_p", path_key="P", currency="USD", lower_bound=Decimal("78"), upper_bound=Decimal("85"), notional=Decimal("1000")
    )
    assert occ_p.evaluate(ctx).value == Decimal("600")  # 3/5 * 1000

    seq_p = SequencePathPayoff(
        payoff_id="seq_p",
        path_key="P",
        currency="USD",
        predicates=(
            SequenceStepPredicate(step_label="spike", operator=ComparisonOperator.GE, threshold=Decimal("85")),
            SequenceStepPredicate(step_label="dip", operator=ComparisonOperator.LE, threshold=Decimal("78")),
            SequenceStepPredicate(step_label="breakout", operator=ComparisonOperator.GE, threshold=Decimal("90")),
        ),
        payout_if_matched=Decimal("250"),
    )
    assert seq_p.evaluate(ctx).value == Decimal("250")

    reset_p = ResettingPathPayoff(
        payoff_id="cliquet_p",
        path_key="P",
        currency="USD",
        notional=Decimal("10"),
        local_floor=Decimal("0"),
        local_cap=Decimal("8"),
        global_cap=Decimal("15"),
    )
    # Changes: +10->cap 8, -3->floor 0, -4->floor 0, +14->cap 8 -> sum 16 -> global cap 15 -> 150
    assert reset_p.evaluate(ctx).value == Decimal("150")

    # Partial path & continuation (strictly preserves realised history separation!)
    req = PathObservationRequirement(requirement_id="R1", path_key="P", expected_length=10, completeness_policy=PathCompletenessPolicy.STRICT_COMPLETE)
    chk = check_path_requirements(req, ctx)
    assert not chk.is_satisfied and chk.remaining_observations == 5

    part = evaluate_partial_path(ctx, "P", expected_length=10, as_of=_T1, is_realised=True)
    assert part.status is EvaluationStatus.PARTIAL and part.remaining_count == 5
    assert part.historical_state is not None and part.historical_state.is_realised

    cont = continue_path_from_history(
        part.historical_state,
        [Decimal("100"), Decimal("105")],
        as_of=_T2,
        continuation_mode=EvaluationMode.SIMULATED,
    )
    assert part.historical_state.observation_count == 5  # Prior realised history unmutated!
    assert cont.continued_state.observation_count == 7
    assert cont.continued_state.running_max == Decimal("105")
    assert cont.contains_hypothetical_data and not cont.continued_state.is_realised


# ---------------------------------------------------------------------------
# 3. Section 31.2 & 31.3: State-Dependent Transitions & Lifecycle Separation
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# 4. Section 32: Settlement Outcome Infrastructure
# ---------------------------------------------------------------------------
def test_settlement_outcomes_section_32_2_example_rounding_fx_and_mapping() -> None:
    # Exact Section 32.2 PositionCreationOutcome example
    pos = PositionCreationOutcome(
        underlying_reference="FUTURE.CRUDE.2027Z",
        direction=PositionDirection.LONG,
        quantity=Decimal("10"),
        contractual_entry_price=Decimal("75"),
        price_currency="USD",
        clearing_convention_reference="CME_FUTURES_EXERCISE",
    )
    assert pos.direction is PositionDirection.LONG and pos.quantity == Decimal("10") and pos.contractual_entry_price == Decimal("75")
    assert validate_settlement_outcome(pos).is_valid

    # Hybrid physical + cash + entitlement + instrument + service + provisional + residual + no obligation
    cash = CashSettlementOutcome(outcome_id="c1", amount=Decimal("1234.567"), currency="USD", payment_schedule_reference="T+2")
    rounded_cash = apply_settlement_rounding(cash, decimals=2, rounding_mode=RoundingMode.HALF_UP)
    assert isinstance(rounded_cash, CashSettlementOutcome) and rounded_cash.amount == Decimal("1234.57")

    eur_cash = convert_cash_settlement_currency(rounded_cash, target_currency="EUR", fx_rate=Decimal("0.90"), fx_reference="ECB_FIX", round_decimals=2)
    assert eur_cash.currency == "EUR" and eur_cash.amount == Decimal("1111.11") and eur_cash.fx_reference == "ECB_FIX"

    phys = PhysicalSettlementOutcome(outcome_id="p1", commodity_reference="BRENT", quantity=Decimal("1000"), unit="bbl", delivery_location="SULLOM_VOE")
    ent = EntitlementSettlementOutcome(outcome_id="e1", entitlement_reference="EUA", quantity=Decimal("100"), unit="tCO2e", registry_reference="EU_ETS")
    inst = InstrumentCreationOutcome(outcome_id="i1", instrument_template_reference="SWAP_WTI_2027", instrument_kind="swap", direction=PositionDirection.LONG, quantity=Decimal("50000"), unit="bbl")
    svc = ServiceSettlementOutcome(outcome_id="s1", service_type="storage_capacity", facility_reference="FAC_A", quantity=Decimal("250"), unit="MWh")
    hybrid = HybridSettlementOutcome(outcome_id="h1", outcomes=(cash, phys, ent))
    prov = ProvisionalSettlementOutcome(outcome_id="pr1", provisional_outcome=hybrid, finalisation_trigger="FINAL_ASSAY")
    res = ResidualSettlementOutcome(outcome_id="rs1", original_outcome_id="p1", residual_outcome=phys, discharged_fraction=Decimal("0.4"))
    cond = ConditionalSettlementOutcome(outcome_id="cd1", condition_reference="DISRUPTION", possible_outcomes=(cash, phys))
    none_out = NoFurtherObligationOutcome(outcome_id="n1")

    for o in (hybrid, prov, res, inst, svc, none_out):
        assert validate_settlement_outcome(o).is_valid
    assert validate_settlement_outcome(cond).issues[0].code == "UNRESOLVED_CONDITIONAL_OUTCOME"

    # Mapping CorePayoffResult -> SettlementOutcome
    mapped_cash = map_payoff_result_to_settlement_outcome(
        CorePayoffResult(payoff_id="swap_1", status=EvaluationStatus.COMPLETE, outcome_type=PayoffOutcomeType.CASH, mode=EvaluationMode.REALISED, value=Decimal("50000"), currency="USD")
    )
    assert isinstance(mapped_cash, CashSettlementOutcome) and mapped_cash.amount == Decimal("50000")
    mapped_zero_none = map_payoff_result_to_settlement_outcome(
        CorePayoffResult(payoff_id="opt_exp", status=EvaluationStatus.COMPLETE, outcome_type=PayoffOutcomeType.CASH, mode=EvaluationMode.REALISED, value=Decimal("0"), currency="USD"),
        treat_zero_as_no_obligation=True,
    )
    assert isinstance(mapped_zero_none, NoFurtherObligationOutcome)


# ---------------------------------------------------------------------------
# 5. Section 33: Structured Multi-Component Payoff Results & Strict Aggregation
# ---------------------------------------------------------------------------
def test_structured_payoff_results_section_33_4_heterogeneous_and_strict_aggregation() -> None:
    ref = PayoffReference(payoff_id="hybrid_power_deal", payoff_type="composite", currency="USD")
    obs_rec = ConsumedObservationRecord(
        observation_reference=ObservationReference(observation_id="OBS_PWR_001", currency="EUR", unit="MWh"),
        observation_revision=2,
        observation_status="final",
    )

    # Section 33.4 exact example: USD 100,000 + EUR 50,000 + delivery of 10,000 MWh
    c_usd = MonetaryResultComponent(component_id="leg_usd", leg_id="L1", amount=Decimal("100000"), currency="USD", observation_revisions=(("OBS_USD", 1),))
    c_eur = MonetaryResultComponent(component_id="leg_eur", leg_id="L2", amount=Decimal("50000"), currency="EUR", observation_revisions=(("OBS_EUR", 2),))
    c_mwh = PhysicalResultComponent(component_id="leg_pwr", leg_id="L3", commodity_reference="DE_BASELOAD", quantity=Decimal("10000"), unit="MWh")

    comp_result = build_composite_result(
        payoff_reference=ref,
        components=(c_usd, c_eur, c_mwh),
        evaluation_mode=EvaluationMode.REALISED,
        consumed_observations=(obs_rec,),
        diagnostics=(PayoffDiagnostic(code="OK", message="Evaluated 3 heterogeneous legs", severity=DiagnosticSeverity.INFO),),
        context_fingerprint="sha256:ctx123",
    )
    assert len(comp_result.components) == 3
    assert comp_result.currencies == ("USD", "EUR")
    assert comp_result.leg_ids == ("L1", "L2", "L3")
    assert comp_result.is_complete and comp_result.is_realised and not comp_result.is_zero
    assert validate_payoff_result(comp_result).is_valid

    # Grouping preserves 3 separate buckets without forcing unauthorised conversion
    grouped = group_compatible_components(comp_result.components)
    assert grouped.total_bucket_count == 3
    assert len(grouped.monetary_totals) == 2 and len(grouped.physical_totals) == 1

    # Direct monetary aggregation across USD + EUR WITHOUT FX MUST fail
    with pytest.raises(IncompatibleAggregationError, match="Incompatible currencies"):
        aggregate_monetary_components((c_usd, c_eur))

    # Direct monetary aggregation including physical MWh MUST fail
    with pytest.raises(IncompatibleAggregationError, match="non-monetary"):
        aggregate_monetary_components((c_usd, c_mwh))

    # Authorised FX conversion succeeds cleanly: 100,000 + 50,000 * 1.10 = 155,000 USD
    conv_total = aggregate_monetary_components((c_usd, c_eur), target_currency="USD", fx_rates={"EUR/USD": Decimal("1.10")})
    assert conv_total.currency == "USD" and conv_total.amount == Decimal("155000.00")

    # Incompatible quantity units (bbl vs MWh) MUST fail
    with pytest.raises(IncompatibleAggregationError, match="Incompatible quantity units"):
        aggregate_quantity_components((c_mwh, QuantityResultComponent(component_id="q_bbl", quantity=Decimal("100"), unit="bbl")))

    # Distinguish ZERO from UNRESOLVED (Section 33.4)
    zero_res = StructuredPayoffResult(
        payoff_reference=ref,
        evaluation_status=EvaluationStatus.COMPLETE,
        evaluation_mode=EvaluationMode.REALISED,
        components=(MonetaryResultComponent(component_id="z", amount=Decimal("0"), currency="USD"),),
    )
    req_missing = PayoffRequirement(requirement_id="REQ1", input_name="SETTLE_PX")
    unres = build_unresolved_result(payoff_reference=ref, outstanding_requirements=(req_missing,))
    part = build_partial_result(payoff_reference=ref, known_components=(c_usd,), outstanding_requirements=(req_missing,))
    assert zero_res.is_zero
    assert unres.is_unresolved and not unres.is_zero
    assert part.is_partial and not part.is_zero

    # Distinguish REALISED from SIMULATED/SCENARIO and reject mixed-mode aggregation
    sim_res = StructuredPayoffResult(
        payoff_reference=ref,
        evaluation_status=EvaluationStatus.COMPLETE,
        evaluation_mode=EvaluationMode.SIMULATED,
        components=(
            ScalarResultComponent(component_id="sc", value=Decimal("12.5"), unit="HDD"),
            EntitlementResultComponent(component_id="en", entitlement_reference="EUA", quantity=Decimal("10"), unit="tCO2e"),
            PositionResultComponent(component_id="po", underlying_reference="WTI_27Z", direction=PositionDirection.LONG, quantity=Decimal("5"), contractual_entry_price=Decimal("75")),
            ServiceResultComponent(component_id="sv", service_type="pipeline", facility_reference="PIPE_1", quantity=Decimal("50"), unit="MMBtu"),
            ConditionalResultComponent(component_id="co", condition_reference="COND_1", possible_components=(c_usd, c_eur), selected_component=c_usd),
        ),
    )
    assert sim_res.is_simulated_or_scenario and not sim_res.is_realised
    sc_set = ScenarioResultSet(set_id="MC_1", entries=(ScenarioResultEntry(scenario_id="path_1", result=sim_res),))
    assert not sc_set.is_realised and sc_set.get("path_1") == sim_res

    with pytest.raises(ValueError, match="SCENARIO or SIMULATED"):
        ScenarioResultEntry(scenario_id="bad_realised", result=zero_res)

    with pytest.raises(IncompatibleAggregationError, match="mixed evaluation modes"):
        aggregate_payoff_results((zero_res, sim_res))
