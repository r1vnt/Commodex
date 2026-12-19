"""Comprehensive tests for Section 34: Evaluation Engine (payoffs/evaluation/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import pytest

from commodex.core.conventions.enums import RoundingMode
from commodex.instruments.payoffs.conditional import (
    ComparisonCondition,
    ComparisonOperator,
    IfElsePayoff,
)
from commodex.instruments.payoffs.context import PayoffContext
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus
from commodex.instruments.payoffs.evaluation import (
    EvaluationAdjustmentSpec,
    EvaluationBackendKind,
    EvaluationCache,
    EvaluationErrorPolicy,
    EvaluationOptions,
    PayoffEvaluationEngine,
    evaluate,
    evaluate_composite,
    evaluate_conditional,
    evaluate_many,
    evaluate_path,
    evaluate_periodic,
    evaluate_scenario,
    evaluate_scenarios,
    evaluate_stateful,
    evaluate_symbolically,
    evaluate_terminal,
    get_evaluation_trace,
    get_missing_inputs,
    get_required_inputs,
    partially_evaluate,
    validate_evaluation_context,
)
from commodex.instruments.payoffs.expressions.aggregation import ArithmeticMean, Sum
from commodex.instruments.payoffs.expressions.arithmetic import Add, Divide, Multiply, PositivePart, Subtract
from commodex.instruments.payoffs.expressions.constants import Constant
from commodex.instruments.payoffs.expressions.variables import ContractParameter, ObservableValue
from commodex.instruments.payoffs.path_dependent import ExtremaKind, RunningExtremaPayoff
from commodex.instruments.payoffs.primitives.types import DimensionalValue
from commodex.instruments.payoffs.results import MonetaryResultComponent
from commodex.instruments.payoffs.settlement import CashSettlementOutcome
from commodex.instruments.payoffs.state_dependent import (
    AccumulationTransitionModel,
    StepInput,
    derive_realised_state_record,
)
from commodex.instruments.payoffs.strategies import CollarPayoff, MultiPeriodStrategyPayoff, StrategyPeriodLeg
from commodex.instruments.payoffs.types import PayoffState
from commodex.instruments.payoffs.vanilla.call import CallPayoff

_UTC = timezone.utc
_T0 = datetime(2026, 6, 1, 16, 0, tzinfo=_UTC)
_T1 = datetime(2026, 6, 2, 16, 0, tzinfo=_UTC)


def _ctx(
    obs: dict[str, Any] | None = None,
    *,
    mode: EvaluationMode = EvaluationMode.SCENARIO,
    state: PayoffState | None = None,
) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=mode,
        effective_at=_T0,
        knowledge_time=_T0,
        hypothetical_observations=obs or {},
        contractual_state=state,
    )


# ---------------------------------------------------------------------------
# 1. All 24 Section 34.1 modules are importable
# ---------------------------------------------------------------------------
_EVAL_MODULES = (
    "__init__",
    "base",
    "types",
    "engine",
    "evaluator",
    "dispatcher",
    "context_resolution",
    "requirement_resolution",
    "dependency_resolution",
    "scalar",
    "terminal",
    "periodic",
    "path",
    "stateful",
    "conditional",
    "composite",
    "partial",
    "symbolic",
    "scenario",
    "replay",
    "caching",
    "tracing",
    "error_policy",
    "validation",
)


@pytest.mark.parametrize("mod_name", _EVAL_MODULES)
def test_all_24_evaluation_modules_importable(mod_name: str) -> None:
    fq = (
        "commodex.instruments.payoffs.evaluation"
        if mod_name == "__init__"
        else f"commodex.instruments.payoffs.evaluation.{mod_name}"
    )
    assert importlib.import_module(fq) is not None


# ---------------------------------------------------------------------------
# 2. Section 34.4 Partial Evaluation: Asian Option S1+S2=150 -> (150+S3+S4)/4
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("variant", ("nested_add", "sum_node", "arithmetic_mean"))
def test_section_34_4_asian_partial_evaluation(variant: str) -> None:
    """Pi = Q * max((S1 + S2 + S3 + S4) / 4 - K, 0); S1=70, S2=80 => (150 + S3 + S4) / 4."""
    q = ContractParameter("Q")
    k = ContractParameter("K")
    s1, s2, s3, s4 = (
        ObservableValue("S1"),
        ObservableValue("S2"),
        ObservableValue("S3"),
        ObservableValue("S4"),
    )
    if variant == "nested_add":
        avg = Divide(Add(Add(Add(s1, s2), s3), s4), Constant(DimensionalValue(4)))
    elif variant == "sum_node":
        avg = Divide(Sum((s1, s2, s3, s4)), Constant(DimensionalValue(4)))
    else:
        avg = ArithmeticMean((s1, s2, s3, s4))

    expr = Multiply(q, PositivePart(Subtract(avg, k)))

    # Only S1=70 and S2=80 have fixed (sum = 150); S3, S4, Q, K remain unresolved
    out = partially_evaluate(expr, {"S1": Decimal("70"), "S2": Decimal("80")})
    assert out.backend is EvaluationBackendKind.PARTIAL
    assert out.result.evaluation_status is EvaluationStatus.PARTIAL
    assert out.residual_expression is not None
    assert out.symbolic_representation is not None
    assert "150" in out.symbolic_representation
    assert "S3" in out.symbolic_representation and "S4" in out.symbolic_representation
    assert "S1" not in out.symbolic_representation and "S2" not in out.symbolic_representation

    missing_names = {r.input_name for r in out.result.outstanding_requirements}
    assert {"S3", "S4", "Q", "K"}.issubset(missing_names)

    # Later evaluate the residual AST once S3=90, S4=100, Q=10, K=75 arrive:
    # (150 + 90 + 100) / 4 = 85; 10 * max(85 - 75, 0) = 100
    full_from_residual = evaluate(
        out.residual_expression,
        {"S3": Decimal("90"), "S4": Decimal("100"), "Q": Decimal("10"), "K": Decimal("75")},
    )
    assert full_from_residual.result.is_complete
    assert full_from_residual.result.components[0].value == Decimal("100")  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# 3. 7-Stage Pipeline, Tracing, Adjustments (FX + Rounding + Settlement)
# ---------------------------------------------------------------------------
def test_pipeline_tracing_adjustments_and_caching() -> None:
    call = CallPayoff(
        payoff_id="wti_call",
        currency="USD",
        reference_price_key="WTI",
        strike_price=Decimal("75"),
        quantity=Decimal("100"),
    )
    assert "WTI" in get_required_inputs(call)
    assert get_missing_inputs(call, _ctx({})) == ("WTI",)
    assert get_missing_inputs(call, _ctx({"WTI": Decimal("90")})) == ()

    # Evaluate with FX conversion USD -> EUR @ 0.91234 and HALF_UP rounding to 2 decimals
    opts = EvaluationOptions(
        enable_tracing=True,
        enable_caching=True,
        adjustments=EvaluationAdjustmentSpec(
            target_currency="EUR",
            fx_rate=Decimal("0.91234"),
            fx_reference="ECB_SPOT",
            round_decimals=2,
            rounding_mode=RoundingMode.HALF_UP,
            map_to_settlement=True,
        ),
    )
    engine = PayoffEvaluationEngine(cache=EvaluationCache(max_entries=16))
    ctx = _ctx({"WTI": Decimal("90")})

    out1 = engine.evaluate(call, ctx, options=opts)
    assert not out1.from_cache
    assert out1.result.is_complete
    # 100 * (90 - 75) = 1500 USD * 0.91234 = 1368.51 EUR
    mc = out1.result.components[0]
    assert isinstance(mc, MonetaryResultComponent)
    assert mc.currency == "EUR" and mc.amount == Decimal("1368.51")
    assert isinstance(out1.settlement_outcome, CashSettlementOutcome)
    assert out1.settlement_outcome.currency == "EUR" and out1.settlement_outcome.amount == Decimal("1368.51")

    trace = get_evaluation_trace(out1)
    assert trace is not None
    assert trace.stage_names == (
        "payoff_definition",
        "resolve_dependencies",
        "validate_inputs",
        "check_completeness",
        "evaluate_expression",
        "apply_contractual_adjustments",
        "return_typed_result",
    )

    # Second identical call hits deterministic cache
    out2 = engine.evaluate(call, ctx, options=opts)
    assert out2.from_cache
    assert engine.cache.hits == 1 and engine.cache.misses == 1


# ---------------------------------------------------------------------------
# 4. All Specialised Section 34.3 Backends
# ---------------------------------------------------------------------------
def test_all_section_34_3_specialized_backends() -> None:
    # Terminal
    call = CallPayoff(payoff_id="c1", currency="USD", reference_price_key="WTI", strike_price=Decimal("70"), quantity=Decimal("10"))
    out_term = evaluate_terminal(call, _ctx({"WTI": Decimal("85")}))
    assert out_term.backend is EvaluationBackendKind.TERMINAL
    assert out_term.result.components[0].amount == Decimal("150")  # type: ignore[attr-defined]

    # Composite (Collar preserving constituent legs)
    collar = CollarPayoff(payoff_id="col1", currency="USD", reference_price_key="WTI", floor_strike=Decimal("60"), cap_strike=Decimal("90"), quantity=Decimal("10"), include_underlying_exposure=True)
    out_comp = evaluate_composite(collar, _ctx({"WTI": Decimal("50")}))
    assert out_comp.backend is EvaluationBackendKind.COMPOSITE
    assert len(out_comp.result.components) == 3

    # Periodic (Multi-period strip)
    strip = MultiPeriodStrategyPayoff(
        payoff_id="strip1",
        currency="USD",
        periods=(
            StrategyPeriodLeg(period_id="M1", strategy=CollarPayoff(payoff_id="c_m1", currency="USD", reference_price_key="S_M1", floor_strike=Decimal("60"), cap_strike=Decimal("90"), quantity=Decimal("10"))),
            StrategyPeriodLeg(period_id="M2", strategy=CollarPayoff(payoff_id="c_m2", currency="USD", reference_price_key="S_M2", floor_strike=Decimal("60"), cap_strike=Decimal("90"), quantity=Decimal("10"))),
        ),
    )
    out_per = evaluate_periodic(strip, _ctx({"S_M1": Decimal("50"), "S_M2": Decimal("100")}))
    assert out_per.backend is EvaluationBackendKind.PERIODIC
    assert len(out_per.result.components) == 2

    # Path
    ext_p = RunningExtremaPayoff(payoff_id="max_p", path_key="P", extrema_kind=ExtremaKind.MAXIMUM, currency="USD", quantity=Decimal("5"))
    out_path = evaluate_path(ext_p, _ctx({"P": [Decimal("10"), Decimal("18"), Decimal("14")]}))
    assert out_path.backend is EvaluationBackendKind.PATH
    assert out_path.result.components[0].amount == Decimal("90")  # type: ignore[attr-defined]

    # Stateful (via transition model replay)
    model = AccumulationTransitionModel(state_key="vol", increment_key="q", price_key="S", strike=Decimal("50"), currency="USD")
    init_rec = derive_realised_state_record(state=PayoffState(state_id="S0", as_of=_T0, values={"vol": Decimal("0")}), lifecycle_snapshot_id="LC_1")
    out_st = evaluate_stateful(
        model,
        initial_state=init_rec,
        step_inputs=[StepInput(step_id="d1", timestamp=_T1, observations={"S": Decimal("65")}, actions={"q": Decimal("20")})],
    )
    assert out_st.backend is EvaluationBackendKind.STATEFUL
    assert out_st.result.components[0].amount == Decimal("300")  # type: ignore[attr-defined]
    assert out_st.result.state_after is not None and out_st.result.state_after.values["vol"] == Decimal("20")

    # Conditional (propagates UNKNOWN on missing observation)
    cond_p = IfElsePayoff(
        payoff_id="if1",
        condition=ComparisonCondition(operator=ComparisonOperator.GE, left_key="WTI", right_value=Decimal("80")),
        currency="USD",
        if_true_amount=Decimal("500"),
        if_false_amount=Decimal("0"),
    )
    out_cond_u = evaluate_conditional(cond_p, _ctx({}))
    assert out_cond_u.result.is_unresolved and not out_cond_u.result.is_zero
    out_cond_t = evaluate_conditional(cond_p, _ctx({"WTI": Decimal("85")}))
    assert out_cond_t.result.components[0].amount == Decimal("500")  # type: ignore[attr-defined]

    # Symbolic
    out_sym = evaluate_symbolically(call)
    assert out_sym.backend is EvaluationBackendKind.SYMBOLIC
    assert out_sym.result.evaluation_mode is EvaluationMode.SYMBOLIC
    assert out_sym.symbolic_representation is not None and "WTI" in out_sym.symbolic_representation

    # Scenario & batch scenarios
    out_sc = evaluate_scenario(call, {"WTI": Decimal("80")})
    assert out_sc.backend is EvaluationBackendKind.SCENARIO
    assert out_sc.result.is_simulated_or_scenario and not out_sc.result.is_realised

    sc_set = evaluate_scenarios(call, {"low": {"WTI": Decimal("65")}, "mid": {"WTI": Decimal("80")}, "high": {"WTI": Decimal("95")}})
    assert not sc_set.is_realised
    assert sc_set.get("low").components[0].amount == Decimal("0")  # type: ignore[attr-defined]
    assert sc_set.get("high").components[0].amount == Decimal("250")  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# 5. Context Validation & Error Policies in evaluate_many
# ---------------------------------------------------------------------------
def test_context_validation_and_batch_error_policies() -> None:
    assert validate_evaluation_context(_ctx({"WTI": Decimal("80")})).is_valid
    val_rep = validate_evaluation_context(object())
    assert not val_rep.is_valid
    assert any(i.code == "UNSUPPORTED_CONTEXT_TYPE" for i in val_rep.issues)

    # Batch with COLLECT_AND_CONTINUE collects errors without aborting remaining payoffs
    good_call = CallPayoff(payoff_id="good", currency="USD", reference_price_key="WTI", strike_price=Decimal("70"), quantity=Decimal("10"))
    broken_payoff = object()  # has no .evaluate()
    batch = evaluate_many(
        (good_call, broken_payoff),
        _ctx({"WTI": Decimal("80")}),
        options=EvaluationOptions(error_policy=EvaluationErrorPolicy.COLLECT_AND_CONTINUE),
    )
    assert batch.success_count == 1 and batch.failure_count == 1
    assert batch.outcomes[0].result.is_complete
    assert batch.outcomes[1].result.evaluation_status is EvaluationStatus.INVALID
