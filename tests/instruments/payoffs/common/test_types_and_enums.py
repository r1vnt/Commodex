"""Unit tests for commodex.instruments.payoffs.enums and types (Sections 3.2 & 3.3)."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from commodex.core.conventions.enums import RoundingMode
from commodex.core.conventions.types import EffectivePeriod
from commodex.core.units.types import PhysicalQuantity
from commodex.instruments.base.types import (
    InstrumentConstraint,
    LegId as BaseLegId,
    PayoffReference as BasePayoffReference,
)
from commodex.instruments.observables.requirements import create_requirement
from commodex.instruments.observables.snapshots import ObservationSnapshotBuilder
from commodex.instruments.observables.types import ObservableReference, ObservationContext, ObservationKey
from commodex.instruments.payoffs.enums import (
    BoundaryTreatment,
    EvaluationMode,
    EvaluationStatus,
    ExerciseTreatment,
    NumericalBackend,
    ObservationTreatment,
    PayoffDependencyType,
    PayoffLinearity,
    PayoffOutcomeType,
    PayoffRight,
    PayoffType,
    QuantityTreatment,
)
from commodex.instruments.payoffs.types import (
    ExerciseDecision,
    LegId,
    PayoffAdjustment,
    PayoffBatchResult,
    PayoffComponent,
    PayoffCondition,
    PayoffConstraint,
    PayoffContext,
    PayoffDefinition,
    PayoffDependency,
    PayoffEvaluationTrace,
    PayoffExpression,
    PayoffId,
    PayoffLeg,
    PayoffMetadata,
    PayoffNumericalPolicy,
    PayoffParameters,
    PayoffReference,
    PayoffRequirement,
    PayoffResult,
    PayoffSnapshot,
    PayoffState,
    PayoffVariable,
)

T = datetime(2027, 7, 1, 18, 0, tzinfo=UTC)


def test_section_3_3_all_twelve_payoff_enumerations() -> None:
    assert {e.value for e in PayoffType} == {
        "fixed",
        "linear",
        "differential",
        "ratio",
        "vanilla",
        "asian",
        "digital",
        "barrier",
        "lookback",
        "spread",
        "basket",
        "rainbow",
        "exchange",
        "forward_start",
        "compound",
        "chooser",
        "cliquet",
        "range",
        "variance",
        "volatility",
        "correlation",
        "physical",
        "quantity",
        "entitlement",
        "service",
        "conditional",
        "piecewise",
        "composite",
        "custom",
        "swing",
        "storage",
        "capacity",
        "weather",
        "structured",
    }
    assert {e.value for e in PayoffLinearity} == {"constant", "linear", "piecewise_linear", "non_linear"}
    assert {e.value for e in PayoffDependencyType} == {"terminal", "periodic", "path_dependent", "state_dependent"}
    assert {e.value for e in PayoffOutcomeType} == {"cash", "quantity", "entitlement", "position_creation", "service", "composite"}
    assert {e.value for e in PayoffRight} == {"call", "put", "custom"}
    assert {e.value for e in EvaluationMode} == {"realised", "partial", "scenario", "simulated", "symbolic"}
    assert {e.value for e in EvaluationStatus} == {"complete", "partial", "unresolved", "invalid"}
    assert {e.value for e in ExerciseTreatment} == {"not_applicable", "explicit", "automatic", "conditional"}
    assert {e.value for e in BoundaryTreatment} == {"strict", "inclusive"}
    assert {e.value for e in ObservationTreatment} == {"discrete", "continuous"}
    assert {e.value for e in QuantityTreatment} == {"fixed", "rate_based", "variable", "contingent"}
    assert {e.value for e in NumericalBackend} == {"decimal", "float64", "array", "custom"}


def test_section_3_2_all_twenty_types_and_reuse_of_base_observables_core() -> None:
    # Direct reuse of Base PayoffReference and LegId (no incompatible parallel classes!)
    assert PayoffReference is BasePayoffReference
    assert LegId is BaseLegId

    pid = PayoffId("PAYOFF.CRUDE.CALL.DEC27")
    obs_ref = ObservableReference(observable_id="PRICE.CRUDE.DEC27", observation_type="price")
    obs_req = create_requirement(
        requirement_id="req-spot",
        observable_reference=obs_ref,
        observation_key=ObservationKey(observation_date=date(2027, 12, 31)),
    )

    var = PayoffVariable(name="S", observable_reference=obs_ref, unit="USD/bbl", currency="USD")
    cond = PayoffCondition(
        condition_id="cond-ko",
        expression="S < 120",
        boundary_treatment=BoundaryTreatment.STRICT,
        observation_treatment=ObservationTreatment.CONTINUOUS,
    )
    expr = PayoffExpression(
        expression_id="expr-call",
        formula="max(S - K, 0)",
        variables=(var,),
        conditions=(cond,),
        output_unit="USD/bbl",
        output_currency="USD",
    )

    base_con = InstrumentConstraint(
        constraint_id="con-cap",
        constraint_type="price",
        lower_bound=Decimal("0"),
        upper_bound=Decimal("50"),
        currency="USD",
    )
    payoff_con = PayoffConstraint.from_instrument_constraint(base_con)
    assert payoff_con.base_constraint is base_con
    assert payoff_con.upper_bound == Decimal("50")

    adj = PayoffAdjustment(
        adjustment_id="adj-qual",
        adjustment_type="quality_differential",
        amount=Decimal("0.35"),
        currency="USD",
        reason="Low sulphur premium",
    )
    req = PayoffRequirement(
        requirement_id="preq-1",
        input_name="S",
        observation_requirement=obs_req,
        variable=var,
        currency="USD",
        unit="USD/bbl",
    )
    dep = PayoffDependency(
        dependency_id="dep-1",
        dependency_kind="observable",
        target_reference="PRICE.CRUDE.DEC27",
        version="1.0",
    )
    meta = PayoffMetadata(description="Capped crude call payoff", tags=("energy", "crude"))

    child_ref = PayoffReference(payoff_id="PAYOFF.CHILD", payoff_type="vanilla", is_linear=False, currency="USD")
    comp = PayoffComponent(component_id="c1", payoff_reference=child_ref, weight=Decimal("1"), sign=1)
    leg = PayoffLeg(leg_id=LegId("LEG-1"), payoff_reference=child_ref, sign=-1, notional_multiplier=Decimal("1000"), currency="USD")

    defn = PayoffDefinition(
        payoff_id=pid,
        payoff_type=PayoffType.VANILLA,
        linearity=PayoffLinearity.NON_LINEAR,
        dependency_type=PayoffDependencyType.TERMINAL,
        outcome_type=PayoffOutcomeType.CASH,
        right=PayoffRight.CALL,
        exercise_treatment=ExerciseTreatment.AUTOMATIC,
        boundary_treatment=BoundaryTreatment.STRICT,
        observation_treatment=ObservationTreatment.DISCRETE,
        quantity_treatment=QuantityTreatment.FIXED,
        currency="USD",
        unit="USD/bbl",
        expression=expr,
        components=(comp,),
        legs=(leg,),
        requirements=(req,),
        dependencies=(dep,),
        constraints=(payoff_con,),
        adjustments=(adj,),
        parameters={"strike": Decimal("80.00")},
        effective_period=EffectivePeriod(start=date(2027, 1, 1), end=date(2027, 12, 31)),
        metadata=meta,
    )
    ref = defn.to_reference()
    assert isinstance(ref, BasePayoffReference)
    assert ref.payoff_id == str(pid)
    assert ref.is_linear is False

    # State, NumericalPolicy (reusing Core RoundingMode), Context, Trace, Result, Snapshot, BatchResult
    policy = PayoffNumericalPolicy(
        backend=NumericalBackend.DECIMAL,
        decimal_precision=28,
        rounding_mode=RoundingMode.HALF_UP,
        quantise_decimals=2,
    )
    assert policy.rounding_mode is RoundingMode.HALF_UP

    state = PayoffState(
        state_id="st-0",
        as_of=T,
        step_index=1,
        cumulative_quantity=Decimal("500"),
        inventory_level=Decimal("1200"),
        barrier_triggered=False,
    )
    obs_snap = ObservationSnapshotBuilder(
        snapshot_id="obs-snap-1",
        knowledge_time=T,
        implementation_version="commodex-0.1.0",
    ).build()
    ctx = PayoffContext(
        evaluation_mode=EvaluationMode.REALISED,
        effective_at=T,
        knowledge_time=T,
        observation_snapshot=obs_snap,
        contractual_parameters=PayoffParameters(strike=Decimal("80.00"), currency="USD"),
        exercise_decisions=(
            ExerciseDecision(
                decision_id="ex-1",
                exercised=True,
                decision_time=T,
                is_confirmed_realised=True,
            ),
        ),
        contractual_state=state,
        numerical_policy=policy,
        realised_observations={"S": Decimal("85.00")},
        observation_context=ObservationContext(as_of=T),
        currency="USD",
    )
    assert ctx.get_observation_value("S") == (Decimal("85.00"), True, "realised")
    trace = PayoffEvaluationTrace(
        payoff_id=pid,
        payoff_fingerprint="abc123",
        evaluation_time=T,
        mode=EvaluationMode.REALISED,
        numerical_policy=policy,
        inputs_used={"S": Decimal("85.00")},
        intermediate_values={"intrinsic": Decimal("5.00")},
        applied_adjustments=(adj,),
        applied_constraints=("con-cap",),
        observation_snapshot_id="obs-snap-1",
    )
    res_complete = PayoffResult(
        payoff_id=pid,
        status=EvaluationStatus.COMPLETE,
        outcome_type=PayoffOutcomeType.CASH,
        mode=EvaluationMode.REALISED,
        value=Decimal("5.35"),
        quantity=PhysicalQuantity(Decimal("1000"), "bbl"),
        currency="USD",
        unit="USD/bbl",
        resulting_state=state,
        adjustments=(adj,),
        trace=trace,
    )
    res_unres = PayoffResult(
        payoff_id=PayoffId("PAYOFF.MISSING"),
        status=EvaluationStatus.UNRESOLVED,
        value=None,
        unresolved_requirements=("req-spot",),
    )
    assert res_complete.is_complete is True
    assert res_unres.value is None and not res_unres.is_complete

    snap1 = PayoffSnapshot(
        snapshot_id="psnap-1",
        payoff_definition=defn,
        payoff_fingerprint="abc123",
        evaluation_time=T,
        implementation_version="commodex-0.1.0",
        numerical_policy=policy,
        observation_snapshot=obs_snap,
        state=state,
        exercise_decisions={"exercise": True},
    )
    snap2 = PayoffSnapshot(
        snapshot_id="psnap-2",
        payoff_definition=defn,
        payoff_fingerprint="abc123",
        evaluation_time=T,
        implementation_version="commodex-0.1.0",
        numerical_policy=policy,
        observation_snapshot=obs_snap,
        state=state,
        exercise_decisions={"exercise": True},
    )
    assert snap1.fingerprint == snap2.fingerprint
    assert snap1.observation_snapshot_id == "obs-snap-1"

    batch = PayoffBatchResult(
        batch_id="batch-1",
        evaluation_time=T,
        mode=EvaluationMode.REALISED,
        results=(res_complete, res_unres),
    )
    assert batch.complete_count == 1
    assert batch.unresolved_count == 1
    assert batch.all_complete is False


def test_strict_decimal_utc_immutability_and_bounds_guards() -> None:
    with pytest.raises(TypeError, match="not float"):
        PayoffAdjustment(adjustment_id="a", adjustment_type="fee", amount=1.25)  # type: ignore[arg-type]
    with pytest.raises((TypeError, ValueError)):
        PayoffContext(
            evaluation_mode=EvaluationMode.REALISED,
            effective_at=datetime(2027, 7, 1, 12, 0),
            knowledge_time=T,
        )  # naive datetime rejected
    with pytest.raises(ValueError, match="upper_bound"):
        PayoffConstraint(
            constraint_id="bad",
            constraint_type="price",
            lower_bound=Decimal("100"),
            upper_bound=Decimal("50"),
        )
    res = PayoffResult(payoff_id="p1", status=EvaluationStatus.COMPLETE, value=Decimal("10"))
    with pytest.raises(FrozenInstanceError):
        res.value = Decimal("20")  # type: ignore[misc]
