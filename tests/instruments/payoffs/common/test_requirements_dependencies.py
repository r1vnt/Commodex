from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.instruments.observables import (
    ObservableReference, Observation, ObservationKey, ObservationRequirement, ObservationSnapshot,
    ObservationValue,
)
from commodex.instruments.observables.derived.types import DerivedObservableDefinition
from commodex.instruments.payoffs.context import ExerciseDecision, PayoffContext, PayoffParameters
from commodex.instruments.payoffs.dependencies import (
    CircularPayoffDependencyError, StateTransition, build_dependency_graph, dependency_order,
    detect_dependency_cycles, get_missing_dependencies, get_transitive_dependencies, validate_dependencies,
)
from commodex.instruments.payoffs.evaluation import get_missing_inputs, get_required_inputs
from commodex.instruments.payoffs.evaluation.dependency_resolution import resolve_evaluation_dependencies
from commodex.instruments.payoffs.expressions.arithmetic import Add
from commodex.instruments.payoffs.expressions.functions import FunctionRegistry, RegisteredFunction, RegisteredFunctionSpec
from commodex.instruments.payoffs.expressions.references import ExpressionReference
from commodex.instruments.payoffs.expressions.state import StateVariable
from commodex.instruments.payoffs.expressions.temporal import HistoricalObservation
from commodex.instruments.payoffs.expressions.variables import ContractParameter, ObservableValue
from commodex.instruments.payoffs.requirements import (
    RequirementKind, get_requirements, get_required_observables, get_required_parameters,
    get_required_decisions, get_required_state, merge_requirements, resolve_requirements,
    get_unresolved_requirements, validate_requirements,
)
from commodex.instruments.payoffs.types import (
    PayoffComponent, PayoffDefinition, PayoffDependency, PayoffExpression, PayoffNumericalPolicy,
    PayoffRequirement, PayoffState, PayoffVariable,
)
from commodex.instruments.payoffs.vanilla import CallPayoff

T = datetime(2027, 1, 1, tzinfo=UTC)


def req(name, kind, **terms):
    return PayoffRequirement(requirement_id=f"{kind}:{name}", input_name=name, kind=kind, **terms)


def dep(name, kind="payoff", **terms):
    return PayoffDependency(dependency_id=f"{kind}:{name}", target_reference=name,
                            dependency_kind=kind, **terms)


def definition(name, *edges, **terms):
    return PayoffDefinition(payoff_id=name, payoff_type="composite", dependencies=edges, **terms)


def test_preflight_all_categories_and_namespace_isolation():
    inputs = [req(k.value, k) for k in RequirementKind]
    assert len(get_requirements(inputs)) == 12
    assert len(get_required_observables(inputs)) == 4
    assert len(get_required_parameters(inputs)) == 3
    assert len(get_required_decisions(inputs)) == len(get_required_state(inputs)) == 1
    assert resolve_requirements(inputs, {k.value: False for k in RequirementKind}).is_complete
    shared = [req("x", k) for k in ("state", "parameter", "observable")]
    assert len(get_unresolved_requirements(shared, {"x": 1})) == 3
    report = resolve_requirements(shared, {("state", "x"): 0, ("observable", "x"): -1})
    assert report.unresolved == (shared[1],)
    with pytest.raises(TypeError):
        report.values["x"] = 1


def test_payoff_context():
    call = CallPayoff(payoff_id="C", reference_price_key="S", currency="USD",
                      quantity_reference="Q", strike_reference="strike")
    ctx = PayoffContext(evaluation_mode="scenario", effective_at=T, knowledge_time=T,
                        contractual_parameters=PayoffParameters(strike=Decimal(0)),
                        hypothetical_observations={"S": -1, "Q": 2},
                        exercise_decisions=(ExerciseDecision(decision_id="exercise", exercised=False,
                                                             decision_time=T),),
                        contractual_state=PayoffState(state_id="s", as_of=T, inventory_level=Decimal(0)),
                        numerical_policy=PayoffNumericalPolicy())
    assert get_missing_inputs(call, ctx) == ()
    assert get_required_observables(call)[0].input_name == "S"
    declarations = [call, req("inventory_level", "state"), req("exercise", "exercise_decision"),
                    req("precision", "numerical_policy")]
    assert resolve_requirements(declarations, ctx).is_complete
    assert get_missing_inputs(call, replace(ctx, contractual_parameters=None)) == ("strike",)


def test_declarative_parameters_and_optional_merge():
    formula = PayoffExpression(expression_id="expr", formula="S-K",
                               variables=(PayoffVariable(name="S"), PayoffVariable(name="K", variable_kind="parameter")))
    p = definition("p", expression=formula, parameters={"K": 0})
    assert get_required_inputs(p) == ("S", "K")
    assert get_missing_inputs(p, {}) == ("S",)
    assert resolve_requirements(p, {"S": 0}).is_complete
    item = req("X", "observable", currency="USD")
    optional = replace(item, required=False)
    assert not get_unresolved_requirements([optional])
    assert merge_requirements([optional], [item]) == (item,)
    for other in [replace(item, currency="EUR"), replace(item, input_name="Y")]:
        assert not validate_requirements([item, other]).is_valid
        with pytest.raises(ValueError):
            merge_requirements(item, other)
    assert not validate_requirements([None]).is_valid


def test_expression_dates_and_external_functions():
    expr = Add(HistoricalObservation("OIL", observation_date=date(2027, 1, 1)),
               HistoricalObservation("OIL", observation_date=date(2027, 1, 2)))
    assert len(get_required_observables(expr)) == 2
    assert len(get_unresolved_requirements(expr, {("observable", "OIL"): 0})) == 2
    report = resolve_requirements(expr, {("observable", "OIL", "2027-01-01"): 0})
    assert [r.detail for r in report.unresolved] == ["2027-01-02"]
    roots = {"inner": Add(ContractParameter("strike"), ObservableValue("S")),
             "outer": RegisteredFunction("abs", Add(ExpressionReference("inner"), StateVariable("balance")))}
    assert dependency_order(roots) == ("inner", "outer")
    assert {r.input_name for r in get_requirements("outer", registry=roots)} == {
        "strike", "S", "balance", "inner", "abs"}
    assert validate_dependencies("outer", roots, resources={("parameter", "strike"): 1,
                                                         ("observable", "S"): 0, ("state", "balance"): 2})
    assert resolve_requirements("outer", {"S": 2, "strike": 1, "balance": 0}, registry=roots).is_complete
    with pytest.raises(CircularPayoffDependencyError):
        dependency_order(dict(roots, inner=ExpressionReference("outer")))


def test_payoff_graph_versions_and_external_resources():
    child = definition("child", dep("OIL", "observable"), dep("T+2", "settlement_convention", version="1"))
    root = definition("root", components=(PayoffComponent(component_id="c", payoff_reference=child.to_reference()),))
    graph = build_dependency_graph([root, child])
    assert dependency_order(graph) == ("child", "root")
    assert [d.target_reference for d in get_transitive_dependencies("root", graph)] == ["OIL", "T+2", "child"]
    assert validate_dependencies("root", graph, resources={("observable", "OIL"): 0,
                                                          ("settlement_convention", "T+2", "1"): "rule"})
    assert resolve_evaluation_dependencies(root, registry={}).missing_references == ("child",)
    with pytest.raises(ValueError, match="version"):
        get_requirements(root, registry={"child": replace(child, version="wrong")})
    with pytest.raises(KeyError):
        validate_dependencies("root", [root])


def test_state_recurrence_cannot_hide_cycles():
    storage = definition("storage", dep("inventory", "state"))
    step = StateTransition(payoff_id="storage", state_variable="inventory", from_step=2, to_step=3)
    graph = build_dependency_graph([storage], transitions=[step])
    assert not detect_dependency_cycles(graph)
    assert dependency_order(graph) == ("storage",)
    with pytest.raises(ValueError):
        replace(step, to_step=2)
    loop = replace(storage, dependencies=storage.dependencies + (dep("other"),))
    cycle = build_dependency_graph([loop, definition("other", dep("storage"))], transitions=[step])
    assert detect_dependency_cycles(cycle)
    with pytest.raises(CircularPayoffDependencyError):
        get_transitive_dependencies("storage", cycle)


def test_derived_dependency_graph():
    derived = DerivedObservableDefinition(derived_id="MID", kind="midpoint", input_dependencies=("BID", "ASK"),
                                          output_unit="USD/bbl")
    root = definition("p", dep("MID", "derived_observable"))
    missing = get_missing_dependencies("p", [root], derived_observables=[derived],
                                       resources={("observable", "BID"): 10})
    assert [e.target_reference for e in missing] == ["ASK"]


def test_contractual_series_needs_every_key_at_cutoff():
    ref = ObservableReference(observable_id="OIL", version="v1")
    keys = tuple(ObservationKey(observation_date=(T+timedelta(days=i)).date()) for i in range(2))
    req = ObservationRequirement(requirement_id="fixings", observable_reference=ref, observation_keys=keys)
    records = tuple(Observation(observation_id=str(i), observable_reference=ref, observation_key=key,
                                available_at=T+timedelta(days=i), status="final",
                                value=ObservationValue(value_type="decimal", value=Decimal(i)))
                    for i, key in enumerate(keys))
    assert not resolve_requirements(req, {"OIL": records[:1]}).is_complete
    assert resolve_requirements(req, {"OIL": records}).is_complete
    for n in (1, 2):
        now = T+timedelta(days=n-1)
        snapshot = ObservationSnapshot(snapshot_id="s", as_of=now, observations=records[:n])
        context = PayoffContext(evaluation_mode="realised", effective_at=now, knowledge_time=now,
                                observation_snapshot=snapshot)
        assert resolve_requirements(req, context).is_complete == (n == 2)


def test_registered_calculation_is_inspected_without_invocation():
    functions = FunctionRegistry(include_defaults=False)
    expression = RegisteredFunction("custom", ObservableValue("OIL"))
    resources = {("observable", "OIL"): 1}
    assert not resolve_requirements(expression, {"OIL": 1, "custom": True}, functions=functions).is_complete
    functions.register(RegisteredFunctionSpec("custom", lambda x: pytest.fail("unexpected invocation")))
    assert resolve_requirements(expression, {"OIL": 1}, functions=functions).is_complete
    assert validate_dependencies("p", {"p": expression}, resources=resources, functions=functions)
