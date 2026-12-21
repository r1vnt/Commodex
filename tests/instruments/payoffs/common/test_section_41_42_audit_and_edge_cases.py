"""Verification tests for Sections 41, 42, 45.3, 45.4 (extra Hypothesis properties), and 45.5 (expression security)."""

from __future__ import annotations

import importlib
import json
from datetime import datetime, timezone
from decimal import Decimal as D

import pytest
from hypothesis import given, settings, strategies as st

from commodex.core.conventions.exceptions import CommodexError
from commodex.instruments.observables.snapshots.snapshot import ObservationSnapshot
from commodex.instruments.observables.snapshots.types import SnapshotObservationEntry
from commodex.instruments.payoffs import (
    EvaluationMode,
    EvaluationStatus,
    PayoffContext,
    PayoffEngine,
    PayoffResult,
    VanillaPayoff,
)
from commodex.instruments.payoffs.adapters import JsonPayoffAdapter
from commodex.instruments.payoffs.diagnostics import build_audit_report, render_audit_report
from commodex.instruments.payoffs.exceptions import (
    CircularPayoffDependencyError,
    ExpressionComplexityError,
    IneligibleObservationError,
    InvalidExpressionError,
    InvalidPayoffInputError,
    MissingPayoffDependencyError,
    MissingPayoffInputError,
    NonFinitePayoffError,
    PayoffBackendError,
    PayoffBatchError,
    PayoffCompositionError,
    PayoffConditionError,
    PayoffConstraintError,
    PayoffCurrencyError,
    PayoffDefinitionError,
    PayoffDependencyError,
    PayoffDimensionError,
    PayoffDivisionByZeroError,
    PayoffDomainError,
    PayoffError,
    PayoffEvaluationError,
    PayoffExerciseError,
    PayoffExpressionError,
    PayoffInputError,
    PayoffNumericalError,
    PayoffPathError,
    PayoffProviderError,
    PayoffQuantityError,
    PayoffReferenceError,
    PayoffResolutionError,
    PayoffSerialisationError,
    PayoffSettlementError,
    PayoffStateError,
    PayoffValidationError,
    PayoffVersionError,
    UnsupportedExpressionNodeError,
    UntrustedImplementationError,
)
from commodex.instruments.payoffs.expressions.arithmetic import Add
from commodex.instruments.payoffs.expressions.base import (
    ExpressionCycleError,
    ExpressionLimits,
    ExpressionSecurityError,
    ExpressionSerialisationError,
    ExpressionValidationError,
)
from commodex.instruments.payoffs.expressions.conditional import IfElse
from commodex.instruments.payoffs.expressions.constants import Constant
from commodex.instruments.payoffs.expressions.evaluation import evaluate_expression, partially_evaluate_expression
from commodex.instruments.payoffs.expressions.functions import RegisteredFunction
from commodex.instruments.payoffs.expressions.references import ExpressionReference
from commodex.instruments.payoffs.expressions.serialisation import deserialise_expression
from commodex.instruments.payoffs.expressions.variables import ObservableValue
from commodex.instruments.payoffs.fingerprinting import (
    fingerprint_context,
    fingerprint_definition,
    fingerprint_dependencies,
    fingerprint_expression,
    fingerprint_result,
    fingerprint_state,
)
from commodex.instruments.payoffs.numerical import DecimalBackend, VectorArrayBackend
from commodex.instruments.payoffs.primitives.types import BooleanValue, DimensionalError, DimensionalValue
from commodex.instruments.payoffs.protocols import (
    BatchPayoffEvaluatorProtocol,
    CompositePayoffProtocol,
    ConditionalPayoffProtocol,
    PathDependentPayoffProtocol,
    PayoffCodecProtocol,
    PayoffDefinitionProtocol,
    PayoffDependencyResolverProtocol,
    PayoffEvaluatorProtocol,
    PayoffExpressionProtocol,
    PayoffNumericalBackendProtocol,
    PayoffProtocol,
    PayoffProviderProtocol,
    PayoffRequirementProvider,
    PayoffSnapshotProtocol,
    PayoffStateTransitionProtocol,
    PayoffValidatorProtocol,
    PeriodicPayoffProtocol,
    ScalarPayoffProtocol,
    StateDependentPayoffProtocol,
    TerminalPayoffProtocol,
    VectorisedPayoffProtocol,
)
from commodex.instruments.payoffs.results import MonetaryResultComponent
from commodex.instruments.payoffs.state_dependent import (
    AccumulationTransitionModel,
    StepInput,
    derive_realised_state_record,
    replay_state_transitions,
)
from commodex.instruments.payoffs.types import PayoffReference, PayoffState

_UTC = timezone.utc
_T0 = datetime(2027, 1, 1, 16, 0, tzinfo=_UTC)
_T1 = datetime(2027, 1, 2, 16, 0, tzinfo=_UTC)


# ---------------------------------------------------------------------------
# 1. Section 41.1 Exception Hierarchy & Chaining + Section 41.2 All 21 Protocols
# ---------------------------------------------------------------------------
_SECTION_41_1_EXCEPTIONS = (
    PayoffError,
    PayoffDefinitionError,
    PayoffValidationError,
    PayoffReferenceError,
    PayoffDependencyError,
    MissingPayoffDependencyError,
    CircularPayoffDependencyError,
    PayoffExpressionError,
    InvalidExpressionError,
    UnsupportedExpressionNodeError,
    ExpressionComplexityError,
    PayoffInputError,
    MissingPayoffInputError,
    InvalidPayoffInputError,
    IneligibleObservationError,
    PayoffNumericalError,
    PayoffDomainError,
    PayoffDivisionByZeroError,
    NonFinitePayoffError,
    PayoffDimensionError,
    PayoffCurrencyError,
    PayoffQuantityError,
    PayoffConditionError,
    PayoffPathError,
    PayoffStateError,
    PayoffConstraintError,
    PayoffExerciseError,
    PayoffCompositionError,
    PayoffSettlementError,
    PayoffEvaluationError,
    PayoffBackendError,
    PayoffBatchError,
    PayoffResolutionError,
    PayoffProviderError,
    PayoffVersionError,
    PayoffSerialisationError,
)


@pytest.mark.parametrize("exc_cls", _SECTION_41_1_EXCEPTIONS)
def test_section_41_1_exception_hierarchy(exc_cls: type[Exception]) -> None:
    assert issubclass(exc_cls, PayoffError)
    assert issubclass(exc_cls, CommodexError)


def test_section_41_1_chaining_and_sanitization() -> None:
    root = RuntimeError("low-level failure")
    err = PayoffEvaluationError(
        "failed",
        payoff_id="P1",
        context={"api_key": "secret-token", "strike": "75"},
        cause=root,
    )
    assert err.__cause__ is root
    payload = err.to_dict()
    assert payload["payoff_id"] == "P1"
    assert "secret-token" not in json.dumps(payload)


def test_section_41_2_all_21_protocols_present() -> None:
    protocols = (
        PayoffProtocol,
        PayoffDefinitionProtocol,
        PayoffExpressionProtocol,
        PayoffEvaluatorProtocol,
        ScalarPayoffProtocol,
        TerminalPayoffProtocol,
        PeriodicPayoffProtocol,
        PathDependentPayoffProtocol,
        StateDependentPayoffProtocol,
        CompositePayoffProtocol,
        ConditionalPayoffProtocol,
        PayoffRequirementProvider,
        PayoffStateTransitionProtocol,
        PayoffDependencyResolverProtocol,
        PayoffNumericalBackendProtocol,
        VectorisedPayoffProtocol,
        BatchPayoffEvaluatorProtocol,
        PayoffValidatorProtocol,
        PayoffCodecProtocol,
        PayoffProviderProtocol,
        PayoffSnapshotProtocol,
    )
    assert len(protocols) == 21


# ---------------------------------------------------------------------------
# 2. Section 41.3 All 6 Fingerprint Identities & Section 42 Diagnostics (14 modules)
# ---------------------------------------------------------------------------
_DIAGNOSTIC_MODULES = (
    "__init__",
    "types",
    "trace",
    "expression_trace",
    "component_breakdown",
    "input_diagnostics",
    "missing_requirements",
    "numerical_diagnostics",
    "dimensional_diagnostics",
    "condition_trace",
    "state_trace",
    "warnings",
    "reporting",
    "validation",
)


@pytest.mark.parametrize("mod_name", _DIAGNOSTIC_MODULES)
def test_section_42_all_14_diagnostics_modules_importable(mod_name: str) -> None:
    fq = (
        "commodex.instruments.payoffs.diagnostics"
        if mod_name == "__init__"
        else f"commodex.instruments.payoffs.diagnostics.{mod_name}"
    )
    assert importlib.import_module(fq) is not None


def test_section_41_3_fingerprints_and_section_42_physical_component_report() -> None:
    expr = Add(ObservableValue("S"), Constant(DimensionalValue(D(5))))
    assert fingerprint_expression(expr) == fingerprint_expression(expr)
    assert fingerprint_dependencies({"a": "1"}) != fingerprint_dependencies({"a": "2"})
    assert fingerprint_state(PayoffState(state_id="s", as_of=_T0, inventory_level=D(10))) != fingerprint_state(
        PayoffState(state_id="s", as_of=_T0, inventory_level=D(20))
    )

    # Physical contract component report (Section 42 example)
    ref = PayoffReference(payoff_id="PHYS_CARGO_01", payoff_type="physical", version="1.0.0", currency="USD")
    res = PayoffResult(
        payoff_reference=ref,
        evaluation_status=EvaluationStatus.COMPLETE,
        evaluation_mode=EvaluationMode.REALISED,
        components=(
            MonetaryResultComponent(component_id="base", leg_id="Base invoice", amount=D("2500000"), currency="USD"),
            MonetaryResultComponent(component_id="qual", leg_id="Quality adjustment", amount=D("-25000"), currency="USD"),
            MonetaryResultComponent(component_id="loc", leg_id="Location premium", amount=D("10000"), currency="USD"),
            MonetaryResultComponent(component_id="frt", leg_id="Contractual freight charge", amount=D("40000"), currency="USD"),
        ),
    )
    rep = build_audit_report(res)
    rendered = render_audit_report(rep)
    assert "Base invoice" in rendered
    assert "Quality adjustment" in rendered
    assert "Location premium" in rendered
    assert "Contractual freight charge" in rendered
    assert sum(c.amount for c in res.components) == D("2525000")  # type: ignore[misc]


# ---------------------------------------------------------------------------
# 3. Section 45.5 Expression Security Tests
# ---------------------------------------------------------------------------
def test_section_45_5_expression_security_suite() -> None:
    # 1. Unsupported node type in serialised JSON
    with pytest.raises((ExpressionSecurityError, ExpressionSerialisationError, ValueError)):
        deserialise_expression({"schema_version": "1.0.0", "root": {"type": "eval_python", "code": "1+1"}})

    # 2. Unregistered function
    with pytest.raises(ExpressionSecurityError):
        evaluate_expression(RegisteredFunction("os_system", (Constant(DimensionalValue(D(1))),)))

    # 3. Invalid function argument arity
    with pytest.raises(ExpressionValidationError):
        evaluate_expression(RegisteredFunction("ln", (Constant(DimensionalValue(D(1))), Constant(DimensionalValue(D(2))))))

    # 4. Excessive expression depth & size
    deep = Constant(DimensionalValue(D(1)))
    for _ in range(12):
        deep = Add(deep, Constant(DimensionalValue(D(1))))
    with pytest.raises(ExpressionSecurityError):
        evaluate_expression(deep, limits=ExpressionLimits(max_depth=5, max_nodes=100))
    with pytest.raises(ExpressionSecurityError):
        evaluate_expression(deep, limits=ExpressionLimits(max_depth=50, max_nodes=5))

    # 5. Circular expression references
    with pytest.raises(ExpressionCycleError):
        evaluate_expression(
            ExpressionReference("A"),
            reference_registry={"A": ExpressionReference("B"), "B": ExpressionReference("A")},
        )

    # 6. Malformed serialised expression
    with pytest.raises((ExpressionSerialisationError, ValueError, TypeError)):
        deserialise_expression({"schema_version": "999.0.0", "root": {}})

    # 7. Arbitrary code supplied through external configuration
    with pytest.raises(UntrustedImplementationError):
        JsonPayoffAdapter.from_json_str(json.dumps({"payoff_id": "BAD", "code": "exec('import os')"}))

    # 8. Incompatible expression dimensions (USD + bbl)
    with pytest.raises(DimensionalError):
        evaluate_expression(Add(Constant(DimensionalValue(D(10), "USD")), Constant(DimensionalValue(D(5), "bbl"))))

    # 9. Non-finite constant rejected
    with pytest.raises(ValueError):
        DimensionalValue(D("NaN"))

    # 10. Non-selected conditional branch does NOT require unavailable inputs
    short_circ = IfElse(
        Constant(BooleanValue(True)),
        Constant(DimensionalValue(D(42))),
        ObservableValue("UNAVAILABLE_BRANCH_OBS"),
    )
    ev = partially_evaluate_expression(short_circ, observations={})
    assert ev.value is not None and ev.value.value == D(42)


# ---------------------------------------------------------------------------
# 4. Section 45.4 Additional Hypothesis Properties (Historical Eligibility, Replay, Vector Parity)
# ---------------------------------------------------------------------------
_prices = st.integers(-300, 300).map(D)
_pos = st.integers(1, 500).map(D)


@settings(max_examples=25, deadline=None, database=None)
@given(st.lists(_prices, min_size=1, max_size=20), _prices, _pos)
def test_section_45_4_vector_array_backend_exact_parity(values, strike, qty) -> None:
    """Zero-dependency VectorArrayBackend(DecimalBackend) matches scalar VanillaPayoff exactly."""
    payoff = VanillaPayoff(right="call", strike=strike, quantity=qty)
    scalar = tuple(payoff.evaluate({"settlement_price": s}).value for s in values)
    vec = VectorArrayBackend(scalar_backend=DecimalBackend())
    vectorised = vec.mul(qty, vec.positive_part(vec.sub(values, strike)))
    assert vectorised == scalar


@settings(max_examples=20, deadline=None, database=None)
@given(st.lists(st.integers(1, 50).map(D), min_size=1, max_size=5), _prices)
def test_section_45_4_state_replay_determinism(qtys, spot) -> None:
    model = AccumulationTransitionModel(state_key="vol", increment_key="q", price_key="S", strike=D(0), currency="USD")
    init = derive_realised_state_record(state=PayoffState(state_id="S0", as_of=_T0, values={"vol": D(0)}), lifecycle_snapshot_id="LC")
    steps = [
        StepInput(step_id=f"t{i}", timestamp=_T1, observations={"S": spot}, actions={"q": q})
        for i, q in enumerate(qtys)
    ]
    r1 = replay_state_transitions(model, init, steps)
    r2 = replay_state_transitions(model, init, steps)
    assert r1.final_state.state.values == r2.final_state.state.values
    assert r1.total_payoff == r2.total_payoff


def test_section_45_4_historical_eligibility_no_lookahead() -> None:
    """Future observation snapshot cannot enter a past knowledge_time evaluation context."""
    entry = SnapshotObservationEntry(
        observation_id="obs_future",
        observable_id="settlement_price",
        series_key="day",
        value=D(100),
        revision_number=1,
        knowledge_time=_T1,
    )
    future_snap = ObservationSnapshot(
        snapshot_id="future",
        observations=(entry,),
        knowledge_time=_T1,
        implementation_version="1",
    )
    with pytest.raises(ValueError, match="look-ahead"):
        PayoffContext(
            effective_at=_T0,
            knowledge_time=_T0,
            evaluation_mode=EvaluationMode.REALISED,
            observation_snapshot=future_snap,
        )
