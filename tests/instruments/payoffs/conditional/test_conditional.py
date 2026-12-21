"""Comprehensive tests for Section 30.1: Conditional and Piecewise Payoffs (payoffs/conditional/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import pytest

from commodex.instruments.payoffs.conditional import (
    AllOfCondition,
    AnyOfCondition,
    ComparisonCondition,
    ComparisonOperator,
    ConditionalCurrencyPayoff,
    ConditionalPayoff,
    ConditionalPiecewiseBranch,
    ConditionalPiecewisePayoff,
    ConditionalQuantityPayoff,
    ConditionalSettlementOutcome,
    ConditionalSettlementPayoff,
    ConditionEvaluation,
    EventCondition,
    IfElsePayoff,
    LogicalCondition,
    LogicalOperator,
    NoneOfCondition,
    NotCondition,
    OutsideRegionPolicy,
    PiecewiseInterval,
    PiecewisePayoff,
    PiecewiseRegion,
    RangeCondition,
    SettlementBranchSpec,
    StateCondition,
    StateThresholdCondition,
    ThresholdRuleCondition,
    TruthValue,
    detect_piecewise_coverage_gaps,
    kleene_and,
    kleene_implies,
    kleene_not,
    kleene_or,
    kleene_xor,
    validate_conditional_payoff,
)
from commodex.instruments.payoffs.context import PayoffContext
from commodex.instruments.payoffs.digital.threshold import ThresholdCondition, ThresholdDirection
from commodex.instruments.payoffs.enums import (
    BoundaryTreatment,
    EvaluationMode,
    EvaluationStatus,
    PayoffOutcomeType,
)
from commodex.instruments.payoffs.linear.fixed import FixedPayoff
from commodex.instruments.payoffs.linear.floating import FloatingPayoff
from commodex.instruments.payoffs.types import PayoffState

_UTC = timezone.utc
_NOW = datetime(2026, 6, 15, 16, 0, tzinfo=_UTC)


def _ctx(
    obs: dict[str, Any] | None = None,
    *,
    state: PayoffState | None = None,
) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=_NOW,
        knowledge_time=_NOW,
        hypothetical_observations=obs or {},
        contractual_state=state,
    )


class _SpyCondition:
    """Helper condition verifying short-circuit evaluation never calls skipped operands."""

    def __init__(self, truth: TruthValue, key: str = "SPY") -> None:
        self.truth = truth
        self.key = key
        self.calls = 0

    def get_required_keys(self) -> tuple[str, ...]:
        return (self.key,)

    def evaluate_condition(self, context: Any) -> ConditionEvaluation:
        self.calls += 1
        return ConditionEvaluation(
            truth_value=self.truth,
            unresolved_keys=(self.key,) if self.truth is TruthValue.UNKNOWN else (),
            detail=f"spy={self.truth.value}",
        )


# ---------------------------------------------------------------------------
# 1. All 15 Section 30.1 modules + backward-compatible modules importable
# ---------------------------------------------------------------------------
_CONDITIONAL_MODULES = (
    "__init__",
    "base",
    "threshold",
    "event",
    "comparison",
    "logical",
    "all_of",
    "any_of",
    "none_of",
    "if_else",
    "piecewise",
    "conditional_quantity",
    "conditional_currency",
    "conditional_settlement",
    "validation",
    "conditions",
    "multi_stage",
)


@pytest.mark.parametrize("mod_name", _CONDITIONAL_MODULES)
def test_all_conditional_modules_importable(mod_name: str) -> None:
    fq = (
        "commodex.instruments.payoffs.conditional"
        if mod_name == "__init__"
        else f"commodex.instruments.payoffs.conditional.{mod_name}"
    )
    assert importlib.import_module(fq) is not None


# ---------------------------------------------------------------------------
# 2. Kleene 3-Valued Truth Tables & Short-Circuit Logical Combinators
# ---------------------------------------------------------------------------
def test_kleene_three_valued_truth_tables() -> None:
    T, F, U = TruthValue.TRUE, TruthValue.FALSE, TruthValue.UNKNOWN
    assert kleene_not(T) is F
    assert kleene_not(F) is T
    assert kleene_not(U) is U

    assert kleene_and(F, U) is F
    assert kleene_and(U, F) is F
    assert kleene_and(T, U) is U
    assert kleene_and(T, T) is T

    assert kleene_or(T, U) is T
    assert kleene_or(U, T) is T
    assert kleene_or(F, U) is U
    assert kleene_or(F, F) is F

    assert kleene_xor(T, F) is T
    assert kleene_xor(T, T) is F
    assert kleene_xor(T, U) is U

    assert kleene_implies(F, U) is T
    assert kleene_implies(U, T) is T
    assert kleene_implies(T, F) is F
    assert kleene_implies(T, U) is U


def test_short_circuit_all_of_any_of_none_of_and_logical() -> None:
    ctx = _ctx()

    # AllOf short-circuits on FALSE -> spy2 is NEVER called
    s1 = _SpyCondition(TruthValue.FALSE, "A")
    s2 = _SpyCondition(TruthValue.UNKNOWN, "B")
    ev_all = AllOfCondition(conditions=(s1, s2)).evaluate_condition(ctx)
    assert ev_all.is_false
    assert s1.calls == 1 and s2.calls == 0

    # AllOf with TRUE + UNKNOWN -> UNKNOWN (propagates unresolved key)
    s3 = _SpyCondition(TruthValue.TRUE, "C")
    s4 = _SpyCondition(TruthValue.UNKNOWN, "D")
    ev_all_u = AllOfCondition(conditions=(s3, s4)).evaluate_condition(ctx)
    assert ev_all_u.is_unknown
    assert ev_all_u.unresolved_keys == ("D",)

    # AnyOf short-circuits on TRUE -> spy6 is NEVER called
    s5 = _SpyCondition(TruthValue.TRUE, "E")
    s6 = _SpyCondition(TruthValue.UNKNOWN, "F")
    ev_any = AnyOfCondition(conditions=(s5, s6)).evaluate_condition(ctx)
    assert ev_any.is_true
    assert s5.calls == 1 and s6.calls == 0

    # AnyOf with FALSE + UNKNOWN -> UNKNOWN
    ev_any_u = AnyOfCondition(
        conditions=(_SpyCondition(TruthValue.FALSE, "G"), _SpyCondition(TruthValue.UNKNOWN, "H"))
    ).evaluate_condition(ctx)
    assert ev_any_u.is_unknown
    assert ev_any_u.unresolved_keys == ("H",)

    # NoneOf short-circuits to FALSE on TRUE
    s7 = _SpyCondition(TruthValue.TRUE, "I")
    s8 = _SpyCondition(TruthValue.UNKNOWN, "J")
    ev_none = NoneOfCondition(conditions=(s7, s8)).evaluate_condition(ctx)
    assert ev_none.is_false
    assert s7.calls == 1 and s8.calls == 0

    # NoneOf all FALSE -> TRUE; FALSE + UNKNOWN -> UNKNOWN
    assert NoneOfCondition(
        conditions=(_SpyCondition(TruthValue.FALSE), _SpyCondition(TruthValue.FALSE))
    ).evaluate_condition(ctx).is_true
    assert NoneOfCondition(
        conditions=(_SpyCondition(TruthValue.FALSE), _SpyCondition(TruthValue.UNKNOWN, "M"))
    ).evaluate_condition(ctx).is_unknown

    # LogicalCondition IMPLIES short-circuits on FALSE antecedent
    ant = _SpyCondition(TruthValue.FALSE, "P")
    con = _SpyCondition(TruthValue.UNKNOWN, "Q")
    ev_imp = LogicalCondition(operator=LogicalOperator.IMPLIES, operands=(ant, con)).evaluate_condition(ctx)
    assert ev_imp.is_true
    assert ant.calls == 1 and con.calls == 0

    # NotCondition preserves UNKNOWN
    assert NotCondition(condition=_SpyCondition(TruthValue.UNKNOWN, "Z")).evaluate_condition(ctx).is_unknown


# ---------------------------------------------------------------------------
# 3. Comparison, Range, Event, and State-Dependent Conditions
# ---------------------------------------------------------------------------
def test_comparison_range_event_and_state_conditions() -> None:
    cmp_ge = ComparisonCondition(operator=ComparisonOperator.GE, left_key="S", right_value=Decimal("80"))
    assert cmp_ge.evaluate_condition(_ctx({"S": Decimal("80")})).is_true
    assert cmp_ge.evaluate_condition(_ctx({"S": Decimal("79.99")})).is_false
    u = cmp_ge.evaluate_condition(_ctx({}))
    assert u.is_unknown and u.unresolved_keys == ("S",)

    # Two-observable comparison
    spread_cmp = ComparisonCondition(operator=ComparisonOperator.GT, left_key="BRENT", right_key="WTI")
    assert spread_cmp.evaluate_condition(_ctx({"BRENT": Decimal("82"), "WTI": Decimal("78")})).is_true
    assert spread_cmp.evaluate_condition(_ctx({"BRENT": Decimal("82")})).unresolved_keys == ("WTI",)

    # RangeCondition [60, 90)
    rng = RangeCondition(
        observable_key="S",
        lower_bound=Decimal("60"),
        upper_bound=Decimal("90"),
        include_lower=True,
        include_upper=False,
    )
    assert rng.evaluate_condition(_ctx({"S": Decimal("60")})).is_true
    assert rng.evaluate_condition(_ctx({"S": Decimal("89.99")})).is_true
    assert rng.evaluate_condition(_ctx({"S": Decimal("90")})).is_false
    assert rng.evaluate_condition(_ctx({})).is_unknown

    # EventCondition: missing -> UNKNOWN (NOT FALSE!)
    ev_cond = EventCondition(event_key="FORCE_MAJEURE")
    assert ev_cond.evaluate_condition(_ctx({})).is_unknown
    assert ev_cond.evaluate_condition(_ctx({"FORCE_MAJEURE": False})).is_false
    assert ev_cond.evaluate_condition(_ctx({"FORCE_MAJEURE": True})).is_true

    # StateCondition & StateThresholdCondition reading PayoffState
    st = PayoffState(
        state_id="S1",
        as_of=_NOW,
        inventory_level=Decimal("250"),
        barrier_triggered=True,
        values={"regime": "STRESSED"},
    )
    assert StateCondition(state_key="barrier_triggered", expected_value=True).evaluate_condition(_ctx(state=st)).is_true
    assert StateCondition(state_key="regime", expected_value="STRESSED").evaluate_condition(_ctx(state=st)).is_true
    assert StateCondition(state_key="regime", expected_value="STRESSED").evaluate_condition(_ctx()).is_unknown

    st_thr = StateThresholdCondition(
        state_key="inventory_level",
        operator=ComparisonOperator.LE,
        threshold=Decimal("300"),
    )
    assert st_thr.evaluate_condition(_ctx(state=st)).is_true
    assert st_thr.evaluate_condition(_ctx()).is_unknown


# ---------------------------------------------------------------------------
# 4. IfElsePayoff: Missing Observation != False, Short-Circuit, and Nesting
# ---------------------------------------------------------------------------
def test_if_else_unknown_propagation_short_circuit_and_nesting() -> None:
    cond = ThresholdRuleCondition(
        threshold=ThresholdCondition(
            observable_key="WTI",
            level=Decimal("80"),
            direction=ThresholdDirection.ABOVE,
            boundary=BoundaryTreatment.INCLUSIVE,
        )
    )
    # True branch depends on BONUS_OBS, False branch depends on PENALTY_OBS
    true_branch = FloatingPayoff(payoff_id="t_br", currency="USD", reference_price_key="BONUS_OBS", quantity=Decimal("10"))
    false_branch = FloatingPayoff(payoff_id="f_br", currency="USD", reference_price_key="PENALTY_OBS", quantity=Decimal("10"))

    if_else = IfElsePayoff(
        payoff_id="if_else_test",
        condition=cond,
        currency="USD",
        if_true_payoff=true_branch,
        if_false_payoff=false_branch,
    )

    # CRITICAL Section 30.1: missing WTI -> UNKNOWN -> UNRESOLVED (never falls into false_branch!)
    res_missing = if_else.evaluate(_ctx({"PENALTY_OBS": Decimal("5")}))
    assert res_missing.status is EvaluationStatus.UNRESOLVED
    assert res_missing.value is None
    assert "WTI" in res_missing.unresolved_requirements
    assert "truth_value=unknown" in res_missing.diagnostics

    # Short-circuit: WTI=85 (TRUE) succeeds even though PENALTY_OBS is missing!
    res_true = if_else.evaluate(_ctx({"WTI": Decimal("85"), "BONUS_OBS": Decimal("12")}))
    assert res_true.status is EvaluationStatus.COMPLETE
    assert res_true.value == Decimal("120")

    # Short-circuit: WTI=75 (FALSE) succeeds even though BONUS_OBS is missing!
    res_false = if_else.evaluate(_ctx({"WTI": Decimal("75"), "PENALTY_OBS": Decimal("4")}))
    assert res_false.status is EvaluationStatus.COMPLETE
    assert res_false.value == Decimal("40")

    # Nested IfElsePayoff
    inner = IfElsePayoff(
        payoff_id="inner",
        condition=EventCondition(event_key="DISRUPTION"),
        currency="USD",
        if_true_amount=Decimal("999"),
        if_false_amount=Decimal("100"),
    )
    outer = ConditionalPayoff(
        payoff_id="outer",
        condition=ComparisonCondition(operator=ComparisonOperator.GE, left_key="WTI", right_value=Decimal("80")),
        currency="USD",
        if_true_payoff=inner,
        if_false_amount=Decimal("0"),
    )
    assert outer.evaluate(_ctx({"WTI": Decimal("90"), "DISRUPTION": True})).value == Decimal("999")
    assert outer.evaluate(_ctx({"WTI": Decimal("90")})).status is EvaluationStatus.UNRESOLVED
    # When outer is FALSE, inner's missing DISRUPTION is short-circuited away!
    assert outer.evaluate(_ctx({"WTI": Decimal("70")})).value == Decimal("0")


# ---------------------------------------------------------------------------
# 5. PiecewisePayoff (Section 30.1): Boundaries, Overlap Rejection, Outside Policy
# ---------------------------------------------------------------------------
def test_piecewise_section_30_1_boundaries_overlap_and_outside_policies() -> None:
    """f(x) = a(x) for x < L; b(x) for L <= x < U; c(x) for x >= U."""
    L, U = Decimal("60"), Decimal("90")
    pw = PiecewisePayoff(
        payoff_id="tiered_crude",
        observable_key="X",
        currency="USD",
        regions=(
            PiecewiseRegion(
                region_id="low",
                interval=PiecewiseInterval(upper_bound=L, include_upper=False),
                fixed_amount=Decimal("100"),
            ),
            PiecewiseRegion(
                region_id="mid",
                interval=PiecewiseInterval(lower_bound=L, upper_bound=U, include_lower=True, include_upper=False),
                payoff=FloatingPayoff(payoff_id="mid_lin", currency="USD", reference_price_key="X", quantity=Decimal("2")),
            ),
            PiecewiseRegion(
                region_id="high",
                interval=PiecewiseInterval(lower_bound=U, include_lower=True),
                fixed_amount=Decimal("500"),
            ),
        ),
    )

    # Exact boundary inclusivity
    assert pw.evaluate(_ctx({"X": Decimal("59.99")})).value == Decimal("100")
    assert pw.evaluate(_ctx({"X": Decimal("60")})).value == Decimal("120")  # L -> mid (2 * 60)
    assert pw.evaluate(_ctx({"X": Decimal("89.99")})).value == Decimal("179.98")
    assert pw.evaluate(_ctx({"X": Decimal("90")})).value == Decimal("500")  # U -> high

    # Missing X -> UNRESOLVED (never falls back)
    res_u = pw.evaluate(_ctx({}))
    assert res_u.status is EvaluationStatus.UNRESOLVED
    assert res_u.unresolved_requirements == ("X",)

    # Full real-line coverage -> zero gaps
    assert detect_piecewise_coverage_gaps(tuple(r.interval for r in pw.regions)) == ()
    assert validate_conditional_payoff(pw, require_full_piecewise_coverage=True).is_valid

    # Ambiguous overlapping intervals (both include L=60) MUST be rejected!
    with pytest.raises(ValueError, match="Ambiguous overlapping piecewise regions"):
        PiecewisePayoff(
            payoff_id="bad_overlap",
            observable_key="X",
            currency="USD",
            regions=(
                PiecewiseRegion(
                    region_id="r1",
                    interval=PiecewiseInterval(upper_bound=L, include_upper=True),
                    fixed_amount=Decimal("1"),
                ),
                PiecewiseRegion(
                    region_id="r2",
                    interval=PiecewiseInterval(lower_bound=L, include_lower=True),
                    fixed_amount=Decimal("2"),
                ),
            ),
        )

    # Outside-region policies with partial coverage [60, 90)
    only_mid = (
        PiecewiseRegion(
            region_id="mid_only",
            interval=PiecewiseInterval(lower_bound=L, upper_bound=U, include_lower=True, include_upper=False),
            fixed_amount=Decimal("42"),
        ),
    )
    pw_err = PiecewisePayoff(payoff_id="pw_err", observable_key="X", currency="USD", regions=only_mid, outside_policy=OutsideRegionPolicy.ERROR)
    with pytest.raises(ValueError, match="outside all covered regions"):
        pw_err.evaluate(_ctx({"X": Decimal("90")}))

    pw_zero = PiecewisePayoff(payoff_id="pw_zero", observable_key="X", currency="USD", regions=only_mid, outside_policy=OutsideRegionPolicy.ZERO)
    assert pw_zero.evaluate(_ctx({"X": Decimal("90")})).value == Decimal("0")

    pw_def = PiecewisePayoff(
        payoff_id="pw_def",
        observable_key="X",
        currency="USD",
        regions=only_mid,
        outside_policy=OutsideRegionPolicy.DEFAULT_PAYOFF,
        default_amount=Decimal("7"),
    )
    assert pw_def.evaluate(_ctx({"X": Decimal("95")})).value == Decimal("7")
    # Even with DEFAULT_PAYOFF, missing X is STILL UNRESOLVED!
    assert pw_def.evaluate(_ctx({})).status is EvaluationStatus.UNRESOLVED

    pw_unres = PiecewisePayoff(payoff_id="pw_unres", observable_key="X", currency="USD", regions=only_mid, outside_policy=OutsideRegionPolicy.UNRESOLVED)
    assert pw_unres.evaluate(_ctx({"X": Decimal("95")})).status is EvaluationStatus.UNRESOLVED

    # Point gap detection: [60, 90) and (90, +inf) misses {90}
    gaps = detect_piecewise_coverage_gaps(
        (
            PiecewiseInterval(upper_bound=Decimal("60"), include_upper=False),
            PiecewiseInterval(lower_bound=Decimal("60"), upper_bound=Decimal("90"), include_lower=True, include_upper=False),
            PiecewiseInterval(lower_bound=Decimal("90"), include_lower=False),
        )
    )
    assert gaps == ("{90}",)
    # Full-coverage validation flags error when outside_policy=ERROR
    rep_gap = validate_conditional_payoff(pw_err, require_full_piecewise_coverage=True)
    assert not rep_gap.is_valid


def test_conditional_piecewise_disjoint_and_unknown_guard() -> None:
    cpw = ConditionalPiecewisePayoff(
        payoff_id="cpw",
        currency="USD",
        branches=(
            ConditionalPiecewiseBranch(
                branch_id="b1",
                condition=ComparisonCondition(operator=ComparisonOperator.GT, left_key="S", right_value=Decimal("50")),
                fixed_amount=Decimal("10"),
            ),
            ConditionalPiecewiseBranch(
                branch_id="b2",
                condition=ComparisonCondition(operator=ComparisonOperator.GT, left_key="S", right_value=Decimal("40")),
                fixed_amount=Decimal("20"),
            ),
        ),
        require_disjoint=True,
    )
    # S=60 triggers both b1 and b2 -> ambiguous overlap rejected
    with pytest.raises(ValueError, match="Ambiguous overlapping conditions"):
        cpw.evaluate(_ctx({"S": Decimal("60")}))
    # S=45 triggers only b2 -> clean 20
    assert cpw.evaluate(_ctx({"S": Decimal("45")})).value == Decimal("20")
    # Missing S -> UNRESOLVED
    assert cpw.evaluate(_ctx({})).status is EvaluationStatus.UNRESOLVED


# ---------------------------------------------------------------------------
# 6. Conditional Quantity, Conditional Currency, Conditional Settlement
# ---------------------------------------------------------------------------
def test_conditional_quantity_currency_and_settlement() -> None:
    # ConditionalQuantityPayoff: doubling accumulator quantity when S < K
    cq = ConditionalQuantityPayoff(
        payoff_id="cond_qty",
        condition=ComparisonCondition(operator=ComparisonOperator.LT, left_key="S", right_value=Decimal("70")),
        quantity_unit="bbl",
        if_true_quantity=Decimal("200"),
        if_false_quantity=Decimal("100"),
        currency="USD",
        unit_price_key="S",
    )
    assert cq.evaluate(_ctx({})).status is EvaluationStatus.UNRESOLVED
    r_double = cq.evaluate(_ctx({"S": Decimal("65")}))
    assert r_double.value == Decimal("13000") and r_double.quantity == Decimal("200")
    r_base = cq.evaluate(_ctx({"S": Decimal("80")}))
    assert r_base.value == Decimal("8000") and r_base.quantity == Decimal("100")

    # Pure quantity mode (no price) -> PayoffOutcomeType.QUANTITY
    cq_pure = ConditionalQuantityPayoff(
        payoff_id="cond_qty_pure",
        condition=EventCondition(event_key="CURTAILED"),
        quantity_unit="MWh",
        if_true_quantity=Decimal("0"),
        if_false_quantity=Decimal("500"),
    )
    r_curt = cq_pure.evaluate(_ctx({"CURTAILED": False}))
    assert r_curt.outcome_type is PayoffOutcomeType.QUANTITY and r_curt.value == Decimal("500")

    # ConditionalCurrencyPayoff: USD normally, EUR via EURUSD_FX if FX_TRIGGER occurs
    cc = ConditionalCurrencyPayoff(
        payoff_id="cond_ccy",
        condition=EventCondition(event_key="PAY_EUR"),
        base_currency="USD",
        if_true_currency="EUR",
        if_false_currency="USD",
        base_payoff=FixedPayoff(payoff_id="base_amt", currency="USD", amount=Decimal("1000")),
        if_true_fx_key="USDEUR",
    )
    assert cc.evaluate(_ctx({})).status is EvaluationStatus.UNRESOLVED
    # Short-circuit: PAY_EUR=False succeeds even without USDEUR!
    r_usd = cc.evaluate(_ctx({"PAY_EUR": False}))
    assert r_usd.status is EvaluationStatus.COMPLETE and r_usd.currency == "USD" and r_usd.value == Decimal("1000")
    # PAY_EUR=True converts using USDEUR=0.92
    r_eur = cc.evaluate(_ctx({"PAY_EUR": True, "USDEUR": Decimal("0.92")}))
    assert r_eur.status is EvaluationStatus.COMPLETE and r_eur.currency == "EUR" and r_eur.value == Decimal("920.00")

    # ConditionalSettlementPayoff: physical delivery normally, cash settlement upon market disruption
    cs = ConditionalSettlementPayoff(
        payoff_id="cond_settle",
        condition=EventCondition(event_key="DELIVERY_DISRUPTION"),
        currency="USD",
        if_true_settlement=SettlementBranchSpec(
            branch_id="cash_fallback",
            settlement_outcome=ConditionalSettlementOutcome.CASH,
            payoff=FloatingPayoff(payoff_id="cash_val", currency="USD", reference_price_key="SETTLE_PX", quantity=Decimal("100")),
            settlement_reference="ISDA_DISRUPTION_CASH",
        ),
        if_false_settlement=SettlementBranchSpec(
            branch_id="physical_delivery",
            settlement_outcome=ConditionalSettlementOutcome.PHYSICAL_DELIVERY,
            quantity=Decimal("100"),
            quantity_unit="MT",
            settlement_reference="ROTTERDAM_FOB",
        ),
    )
    assert cs.evaluate(_ctx({})).status is EvaluationStatus.UNRESOLVED
    # Normal: physical delivery (short-circuits SETTLE_PX!)
    r_phys = cs.evaluate(_ctx({"DELIVERY_DISRUPTION": False}))
    assert r_phys.status is EvaluationStatus.COMPLETE
    assert r_phys.outcome_type is PayoffOutcomeType.QUANTITY
    assert r_phys.quantity == Decimal("100") and r_phys.unit == "MT"
    # Disruption: cash settlement
    r_cash = cs.evaluate(_ctx({"DELIVERY_DISRUPTION": True, "SETTLE_PX": Decimal("750")}))
    assert r_cash.status is EvaluationStatus.COMPLETE
    assert r_cash.outcome_type is PayoffOutcomeType.CASH
    assert r_cash.value == Decimal("75000") and r_cash.currency == "USD"
