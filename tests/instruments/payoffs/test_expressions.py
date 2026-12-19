"""Comprehensive unit tests for Section 6 — Declarative Payoff Expressions."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

import pytest

from commodex.core.conventions.enums import RoundingMode
from commodex.instruments.observables.derived.expression import DeclarativeExpression
from commodex.instruments.payoffs.context import (
    PayoffParameters,
    create_realised_context,
)
from commodex.instruments.payoffs.expressions import (
    SCHEMA_VERSION,
    Absolute,
    Add,
    And,
    ArithmeticMean,
    Constant,
    ContractParameter,
    CurrencyConversion,
    Divide,
    Equal,
    ExpressionBuilder,
    ExpressionCycleError,
    ExpressionDependencyKind,
    ExpressionEvaluationError,
    ExpressionEvaluationStatus,
    ExpressionLimits,
    ExpressionNode,
    ExpressionReference,
    ExpressionSecurityError,
    ExpressionSerialisationError,
    ExpressionTransformer,
    ExpressionTypeError,
    ExpressionValueType,
    ExpressionVisitor,
    FunctionRegistry,
    GreaterThan,
    GreaterThanOrEqual,
    HistoricalObservation,
    IfElse,
    LessThan,
    LessThanOrEqual,
    Maximum,
    Minimum,
    Multiply,
    Negate,
    NegativePart,
    Not,
    NotEqual,
    ObservableValue,
    ObservationCount,
    Or,
    PathMaximum,
    PathMinimum,
    Piecewise,
    PiecewiseCase,
    PositivePart,
    Power,
    Product,
    QuantityConversion,
    RegisteredFunction,
    RegisteredFunctionSpec,
    Round,
    StateVariable,
    Subtract,
    Sum,
    TerminalObservation,
    Variable,
    WeightedMean,
    build_expression,
    build_expression_dependency_graph,
    compile_expression,
    deserialise_expression,
    detect_expression_cycles,
    evaluate_expression,
    fingerprint_expression,
    from_declarative_expression,
    get_expression_dependencies,
    infer_expression_dimensions,
    infer_expression_type,
    inline_references,
    parse_expression,
    partially_evaluate_expression,
    serialise_expression,
    serialise_expression_json,
    simplify_expression,
    substitute_observations,
    substitute_parameters,
    validate_expression,
)
from commodex.instruments.payoffs.primitives import (
    BooleanValue,
    DimensionalError,
    DimensionalValue,
    PrimitiveDomainError,
)
from commodex.instruments.payoffs.types import PayoffState

ALL_32_SUBMODULES = (
    "base",
    "types",
    "nodes",
    "constants",
    "variables",
    "references",
    "arithmetic",
    "comparisons",
    "logical",
    "conditional",
    "piecewise",
    "aggregation",
    "temporal",
    "path",
    "state",
    "quantities",
    "currency",
    "functions",
    "parser",
    "builder",
    "visitors",
    "walking",
    "substitution",
    "simplification",
    "type_inference",
    "dimensional_inference",
    "dependency_graph",
    "compilation",
    "evaluation",
    "validation",
    "serialisation",
    "fingerprinting",
)


def test_all_33_expression_modules_importable() -> None:
    root = importlib.import_module("commodex.instruments.payoffs.expressions")
    assert root is not None
    for mod_name in ALL_32_SUBMODULES:
        mod = importlib.import_module(f"commodex.instruments.payoffs.expressions.{mod_name}")
        assert mod is not None


# ---------------------------------------------------------------------------
# Section 6.3 & 6.4 — Vanilla call example & exact JSON schema round-trip
# ---------------------------------------------------------------------------


def test_vanilla_call_example_exact_json_schema_and_evaluation() -> None:
    payoff = Multiply(
        ContractParameter("quantity"),
        PositivePart(
            Subtract(
                ObservableValue("settlement_price"),
                ContractParameter("strike"),
            )
        ),
    )

    payload = serialise_expression(payoff)
    assert payload == {
        "schema_version": SCHEMA_VERSION,
        "expression": {
            "type": "multiply",
            "operands": [
                {"type": "contract_parameter", "name": "quantity"},
                {
                    "type": "positive_part",
                    "operand": {
                        "type": "subtract",
                        "operands": [
                            {"type": "observable", "reference": "settlement_price"},
                            {"type": "contract_parameter", "name": "strike"},
                        ],
                    },
                },
            ],
        },
    }

    # JSON string round-trip & identical SHA-256 fingerprint
    raw_json = serialise_expression_json(payoff)
    restored = deserialise_expression(raw_json)
    assert restored == payoff
    assert fingerprint_expression(restored) == fingerprint_expression(payoff)

    # Evaluate directly against PayoffContext with dimensional units: USD/bbl * bbl -> USD
    now = datetime(2026, 12, 18, 17, 0, tzinfo=timezone.utc)
    ctx = create_realised_context(
        effective_at=now,
        knowledge_time=now,
        realised_observations={"settlement_price": DimensionalValue(Decimal("92.50"), "USD/bbl")},
        contractual_parameters=PayoffParameters(
            values={
                "strike": DimensionalValue(Decimal("80.00"), "USD/bbl"),
                "quantity": DimensionalValue(Decimal("1000"), "bbl"),
            }
        ),
    )
    compiled = compile_expression(
        payoff,
        observable_units={"settlement_price": "USD/bbl"},
        parameter_units={"strike": "USD/bbl", "quantity": "bbl"},
    )
    assert compiled.inferred_type is ExpressionValueType.NUMERIC
    assert compiled.inferred_unit == "USD"
    assert compiled.evaluate(ctx) == DimensionalValue(Decimal("12500.00"), "USD")


# ---------------------------------------------------------------------------
# Section 6.2 — Coverage across all expression node families
# ---------------------------------------------------------------------------


def test_arithmetic_comparison_logical_conditional_and_piecewise_nodes() -> None:
    s = ObservableValue("S", expected_unit="USD/bbl")
    k1 = ContractParameter("K1", expected_unit="USD/bbl")
    k2 = ContractParameter("K2", expected_unit="USD/bbl")

    # Collar payoff using Piecewise + comparisons + logical ops
    collar = Piecewise(
        cases=(
            PiecewiseCase(LessThan(s, k1), NegativePart(Subtract(s, k1)), label="below_floor"),
            PiecewiseCase(
                And(GreaterThanOrEqual(s, k1), LessThanOrEqual(s, k2)),
                Constant(Decimal("0"), "USD/bbl"),
                label="inside_collar",
            ),
        ),
        default=PositivePart(Subtract(s, k2)),
    )
    params = {
        "K1": DimensionalValue(Decimal("70"), "USD/bbl"),
        "K2": DimensionalValue(Decimal("90"), "USD/bbl"),
    }
    assert evaluate_expression(collar, observations={"S": DimensionalValue(Decimal("65"), "USD/bbl")}, parameters=params) == DimensionalValue(Decimal("5"), "USD/bbl")
    assert evaluate_expression(collar, observations={"S": DimensionalValue(Decimal("80"), "USD/bbl")}, parameters=params) == DimensionalValue(Decimal("0"), "USD/bbl")
    assert evaluate_expression(collar, observations={"S": DimensionalValue(Decimal("98"), "USD/bbl")}, parameters=params) == DimensionalValue(Decimal("8"), "USD/bbl")

    # Serialisation round-trip of Piecewise
    assert deserialise_expression(serialise_expression_json(collar)) == collar

    # Power, Absolute, Minimum, Maximum, Equal, NotEqual, Or, Not
    assert evaluate_expression(Power(Constant(2), Constant(3))) == DimensionalValue(Decimal("8"), "1")
    assert evaluate_expression(Absolute(Negate(Constant(Decimal("7"), "USD")))) == DimensionalValue(Decimal("7"), "USD")
    assert evaluate_expression(Minimum(Constant(10, "USD"), Constant(4, "USD"))) == DimensionalValue(Decimal("4"), "USD")
    assert evaluate_expression(Maximum(Constant(10, "USD"), Constant(4, "USD"))) == DimensionalValue(Decimal("10"), "USD")
    assert evaluate_expression(Equal(Constant(5, "USD"), Constant(5, "USD"))) == BooleanValue(True)
    assert evaluate_expression(NotEqual(Constant(5, "USD"), Constant(6, "USD"))) == BooleanValue(True)
    assert evaluate_expression(Or(GreaterThan(Constant(1), Constant(5)), Not(Equal(Constant(1), Constant(2))))) == BooleanValue(True)


def test_aggregation_temporal_path_state_and_conversion_nodes() -> None:
    # Sum, Product, ArithmeticMean, WeightedMean
    s_node = Sum(Constant(10, "MWh"), Constant(20, "MWh"), Constant(30, "MWh"))
    assert evaluate_expression(s_node) == DimensionalValue(Decimal("60"), "MWh")

    m_node = ArithmeticMean(Constant(80, "USD/bbl"), Constant(90, "USD/bbl"), Constant(100, "USD/bbl"))
    assert evaluate_expression(m_node) == DimensionalValue(Decimal("90"), "USD/bbl")

    wm_node = WeightedMean(
        values=(Constant(50, "EUR/MWh"), Constant(100, "EUR/MWh")),
        weights=(Constant(10, "MWh"), Constant(30, "MWh")),
    )
    assert evaluate_expression(wm_node) == DimensionalValue(Decimal("87.5"), "EUR/MWh")

    p_node = Product(Constant(50, "USD/MWh"), Constant(10, "MW"), Constant(4, "hours"))
    assert evaluate_expression(p_node) == DimensionalValue(Decimal("2000"), "USD")

    # Temporal & path nodes + StateVariable
    paths = {
        "brent": [
            DimensionalValue(Decimal("75"), "USD/bbl"),
            DimensionalValue(Decimal("88"), "USD/bbl"),
            DimensionalValue(Decimal("82"), "USD/bbl"),
        ]
    }
    assert evaluate_expression(PathMaximum("brent"), paths=paths) == DimensionalValue(Decimal("88"), "USD/bbl")
    assert evaluate_expression(PathMinimum("brent"), paths=paths) == DimensionalValue(Decimal("75"), "USD/bbl")
    assert evaluate_expression(ObservationCount("brent"), paths=paths) == DimensionalValue(Decimal("3"), "1")
    assert evaluate_expression(HistoricalObservation("brent", offset=-1), paths=paths) == DimensionalValue(Decimal("88"), "USD/bbl")
    assert evaluate_expression(
        TerminalObservation("brent", observation_date=date(2026, 12, 31)),
        observations={"brent": DimensionalValue(Decimal("82"), "USD/bbl")},
    ) == DimensionalValue(Decimal("82"), "USD/bbl")

    # StateVariable via PayoffContext.contractual_state
    now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
    ctx = create_realised_context(
        effective_at=now,
        knowledge_time=now,
        contractual_state=PayoffState(
            state_id="st-1",
            as_of=now,
            cumulative_quantity=Decimal("500"),
            barrier_triggered=True,
            values={"delivered_qty": Decimal("500"), "knocked_in": True},
        ),
    )
    state_expr = IfElse(
        StateVariable("knocked_in"),
        Multiply(StateVariable("delivered_qty", expected_unit="bbl"), Constant(Decimal("10"), "USD/bbl")),
        Constant(Decimal("0"), "USD"),
    )
    assert evaluate_expression(state_expr, ctx) == DimensionalValue(Decimal("5000"), "USD")

    # QuantityConversion (Core Units) & CurrencyConversion (explicit FX)
    q_conv = QuantityConversion(Constant(Decimal("1"), "USD/kg"), target_unit="USD/tonne")
    assert evaluate_expression(q_conv) == DimensionalValue(Decimal("1000"), "USD/tonne")

    fx_conv = CurrencyConversion(
        Constant(Decimal("50"), "EUR/MWh"),
        target_currency="USD",
        fx_reference="EURUSD",
    )
    res_fx = evaluate_expression(fx_conv, fx_rates={"EURUSD": DimensionalValue(Decimal("1.10"), "USD/EUR")})
    assert res_fx.value == Decimal("55.00")
    assert res_fx.unit == "USD / MWh"

    # RegisteredFunction (builtin + custom)
    assert evaluate_expression(RegisteredFunction("sqrt", Constant(16))) == DimensionalValue(Decimal("4"), "1")
    custom_reg = FunctionRegistry(include_defaults=True)
    custom_reg.register(
        RegisteredFunctionSpec(
            name="double",
            fn=lambda x: DimensionalValue(x.value * Decimal("2"), unit=x.unit),
            min_args=1,
            max_args=1,
            preserves_first_arg_unit=True,
        )
    )
    assert evaluate_expression(
        RegisteredFunction("double", Constant(Decimal("25"), "USD")),
        function_registry=custom_reg,
    ) == DimensionalValue(Decimal("50"), "USD")


# ---------------------------------------------------------------------------
# Section 6.5 — Parser, builder, Observables bridge, substitution, partial eval
# ---------------------------------------------------------------------------


def test_parser_builder_and_observables_declarative_expression_bridge() -> None:
    # Safe string parsing (no eval/exec)
    parsed = parse_expression(
        "param('quantity') * positive_part(obs('settlement_price') - param('strike'))",
    )
    assert parsed == Multiply(
        ContractParameter("quantity"),
        PositivePart(Subtract(ObservableValue("settlement_price"), ContractParameter("strike"))),
    )

    # Bridge from observables.derived.expression.DeclarativeExpression
    decl = DeclarativeExpression(expression="max(spot - strike, 0) * qty")
    bridged = from_declarative_expression(decl, observable_names=("spot",), parameter_names=("strike", "qty"))
    res = evaluate_expression(
        bridged,
        observations={"spot": DimensionalValue(Decimal("95"), "USD/bbl")},
        parameters={
            "strike": DimensionalValue(Decimal("80"), "USD/bbl"),
            "qty": DimensionalValue(Decimal("100"), "bbl"),
        },
    )
    assert res == DimensionalValue(Decimal("1500"), "USD")

    # build_expression accepts string, JSON, dict, DeclarativeExpression, or AST
    from_str = build_expression("a + b")
    from_decl = build_expression(decl)
    assert evaluate_expression(from_str, variables={"a": Decimal("3"), "b": Decimal("4")}) == DimensionalValue(Decimal("7"), "1")
    assert len(get_expression_dependencies(from_decl)) == 3

    # ExpressionBuilder fluent check
    eb = ExpressionBuilder
    built = eb.mul(eb.param("qty"), eb.pos(eb.sub(eb.obs("S"), eb.param("K"))))
    assert built.to_symbolic() == "(param(qty) * max((obs(S) - param(K)), 0))"


def test_substitution_and_partial_evaluation_never_coerces_missing_to_zero() -> None:
    expr = Multiply(
        ContractParameter("quantity", expected_unit="bbl"),
        PositivePart(
            Subtract(
                ObservableValue("settlement_price", expected_unit="USD/bbl"),
                ContractParameter("strike", expected_unit="USD/bbl"),
            )
        ),
    )

    # Substitute parameters only -> residual still references settlement_price
    sub_p = substitute_parameters(
        expr,
        {
            "quantity": DimensionalValue(Decimal("1000"), "bbl"),
            "strike": DimensionalValue(Decimal("80"), "USD/bbl"),
        },
    )
    partial = partially_evaluate_expression(sub_p)
    assert partial.status is ExpressionEvaluationStatus.UNRESOLVED
    assert partial.value is None
    assert partial.residual is not None
    assert any(d.name == "settlement_price" for d in partial.unresolved_dependencies)

    # Full evaluation raises ExpressionEvaluationError when observable missing (never 0!)
    with pytest.raises(ExpressionEvaluationError):
        evaluate_expression(sub_p)

    # Now substitute the observation -> evaluates cleanly
    sub_obs = substitute_observations(sub_p, {"settlement_price": DimensionalValue(Decimal("85"), "USD/bbl")})
    done = partially_evaluate_expression(sub_obs)
    assert done.status is ExpressionEvaluationStatus.EVALUATED
    assert done.value == DimensionalValue(Decimal("5000"), "USD")


# ---------------------------------------------------------------------------
# Section 6.6 — Security, limits, cycles, short-circuit, conservative simplification
# ---------------------------------------------------------------------------


def test_security_allowlists_complexity_limits_and_cycle_detection() -> None:
    # Reject arbitrary code execution attempts in parser
    for malicious in (
        "__import__('os').system('echo hi')",
        "(lambda x: x)(1)",
        "obs.__class__",
        "unknown_evil_fn(1)",
        "[x for x in range(10)]",
    ):
        with pytest.raises((ExpressionSecurityError, Exception)):
            parse_expression(malicious)

    # Reject disallowed node type in deserialisation
    with pytest.raises(ExpressionSecurityError):
        deserialise_expression({"schema_version": "1.0.0", "expression": {"type": "exec_python", "code": "1+1"}})

    # Reject custom non-allowlisted ExpressionNode subclass
    class _SneakyNode(ExpressionNode):
        node_type = "sneaky"

        def children(self) -> tuple[ExpressionNode, ...]:
            return ()

        def to_symbolic(self) -> str:
            return "sneaky"

        def to_dict(self) -> dict[str, Any]:
            return {"type": "sneaky"}

    report = validate_expression(_SneakyNode())
    assert not report.is_valid
    assert report.issues[0].code == "DISALLOWED_NODE_TYPE"

    # Depth & node-count limits enforced
    deep = Constant(1)
    for _ in range(10):
        deep = Add(deep, Constant(1))
    tight_limits = ExpressionLimits(max_depth=5, max_nodes=50)
    with pytest.raises(ExpressionSecurityError):
        validate_expression(deep, limits=tight_limits, raise_on_error=True)
    with pytest.raises(ExpressionSecurityError):
        deserialise_expression(serialise_expression(deep), limits=tight_limits)

    # Cyclic ExpressionReference detection
    refs = {
        "A": Add(ExpressionReference("B"), Constant(1)),
        "B": Multiply(ExpressionReference("A"), Constant(2)),
    }
    root = ExpressionReference("A")
    cycles = detect_expression_cycles(root, refs)
    assert cycles
    graph = build_expression_dependency_graph(root, reference_registry=refs)
    assert graph.has_cycles
    with pytest.raises(ExpressionCycleError):
        validate_expression(root, reference_registry=refs, raise_on_error=True)
    with pytest.raises(ExpressionCycleError):
        inline_references(root, refs)


def test_short_circuit_evaluation_rounding_preservation_and_conservative_simplification() -> None:
    # Short-circuit IfElse: dead branch divides by zero and has an unresolved observable, yet succeeds!
    sc_expr = IfElse(
        GreaterThan(Constant(100, "USD/bbl"), Constant(80, "USD/bbl")),
        Constant(500, "USD"),
        Divide(ObservableValue("missing_obs"), Constant(0)),
    )
    assert evaluate_expression(sc_expr) == DimensionalValue(Decimal("500"), "USD")

    # Short-circuit And: False AND missing_obs -> False
    sc_and = And(Constant(False), GreaterThan(ObservableValue("missing"), Constant(0)))
    assert evaluate_expression(sc_and) == BooleanValue(False)

    # Conservative simplification MUST NOT change missing-data behaviour:
    # 0 * obs("x") MUST remain a Multiply so missing obs("x") still fails instead of silently returning 0!
    zero_times_obs = Multiply(Constant(0), ObservableValue("x"))
    simplified = simplify_expression(zero_times_obs)
    assert simplified == zero_times_obs
    with pytest.raises(ExpressionEvaluationError):
        evaluate_expression(simplified)

    # Conservative simplification MUST preserve contractual Round stages
    rounded_const = Round(Constant(Decimal("12.345"), "USD"), decimals=2, rounding_mode=RoundingMode.HALF_UP)
    assert simplify_expression(rounded_const) == rounded_const
    assert evaluate_expression(rounded_const) == DimensionalValue(Decimal("12.35"), "USD")

    # Pure constant arithmetic without rounding folds cleanly
    pure = Add(Constant(2, "USD"), Constant(3, "USD"))
    assert simplify_expression(pure) == Constant(Decimal("5"), "USD")


def test_type_dimensional_and_domain_validation_catches_errors_statically() -> None:
    # Type error: adding a boolean comparison to a number
    bad_type = Add(GreaterThan(Constant(5), Constant(3)), Constant(1))
    with pytest.raises(ExpressionTypeError):
        infer_expression_type(bad_type)

    # Dimensional error: adding USD/bbl and EUR/MWh
    bad_dim = Add(ObservableValue("oil", "USD/bbl"), ObservableValue("power", "EUR/MWh"))
    dim_res = infer_expression_dimensions(bad_dim)
    assert not dim_res.is_compatible
    with pytest.raises(DimensionalError):
        validate_expression(bad_dim, raise_on_error=True)

    # Transcendental on dimensional quantity rejected statically
    bad_ln = RegisteredFunction("ln", ObservableValue("oil", "USD/bbl"))
    dim_ln = infer_expression_dimensions(bad_ln)
    assert not dim_ln.is_compatible

    # Static domain error: division by constant zero
    bad_div = Divide(Constant(10, "USD"), Constant(0))
    with pytest.raises(PrimitiveDomainError):
        validate_expression(bad_div, raise_on_error=True)

    # Visitors & Transformer smoke test
    class _VarCollector(ExpressionVisitor):
        def __init__(self) -> None:
            self.names: list[str] = []

        def visit_variable(self, node: Variable) -> None:
            self.names.append(node.name)

    collector = _VarCollector()
    collector.visit(Add(Variable("x"), Multiply(Variable("y"), Constant(2))))
    assert collector.names == ["x", "y"]

    class _RenameX(ExpressionTransformer):
        def visit_variable(self, node: Variable) -> ExpressionNode:
            return Variable("x_new", node.expected_unit) if node.name == "x" else node

    renamed = _RenameX().visit(Add(Variable("x"), Variable("y")))
    assert renamed == Add(Variable("x_new"), Variable("y"))
