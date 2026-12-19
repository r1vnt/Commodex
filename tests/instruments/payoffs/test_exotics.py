"""Unit tests for Section 16 — Additional Exotic Payoff Families."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.payoffs.chooser import (
    ChooserBranch,
    ChooserPayoff,
    ChooserSelection,
    build_simple_chooser,
    validate_chooser_payoff,
)
from commodex.instruments.payoffs.cliquet import (
    CliquetPayoff,
    CliquetPeriodSpec,
    CliquetReturnDefinition,
    evaluate_cliquet_series,
    validate_cliquet_payoff,
)
from commodex.instruments.payoffs.compound import (
    CallOnCallPayoff,
    CallOnPutPayoff,
    CompoundSettlementMode,
    PutOnCallPayoff,
    PutOnPutPayoff,
    validate_compound_payoff,
)
from commodex.instruments.payoffs.conditional import (
    ConditionalPayoff,
    EventCondition,
    ExpressionCondition,
    LogicalCondition,
    LogicalOperator,
    MultiStageConditionalPayoff,
    StageRule,
    ThresholdRuleCondition,
    validate_conditional_payoff,
)
from commodex.instruments.payoffs.context import ExerciseDecision, create_realised_context
from commodex.instruments.payoffs.digital.threshold import ThresholdCondition, ThresholdDirection
from commodex.instruments.payoffs.enums import (
    BoundaryTreatment,
    EvaluationStatus,
    ExerciseTreatment,
    PayoffOutcomeType,
    PayoffRight,
)
from commodex.instruments.payoffs.expressions.arithmetic import Add, Multiply, Subtract
from commodex.instruments.payoffs.expressions.comparisons import GreaterThan
from commodex.instruments.payoffs.expressions.constants import Constant
from commodex.instruments.payoffs.expressions.state import StateVariable
from commodex.instruments.payoffs.expressions.variables import ObservableValue
from commodex.instruments.payoffs.forward_start import (
    DeferredStrikeOptionPayoff,
    ForwardStartOptionPayoff,
    PercentageStrikeOptionPayoff,
    evaluate_percentage_strike_option,
    validate_forward_start_payoff,
)
from commodex.instruments.payoffs.path_dependent import (
    AccumulatedQuantityPayoff,
    EventPathPayoff,
    EventPathRule,
    PathStatisticKind,
    PathStatisticPayoff,
    validate_path_dependent_payoff,
)
from commodex.instruments.payoffs.range import (
    ContinuousOccupationEvidence,
    CorridorPayoff,
    RangeAccrualPayoff,
    RangeMonitoringMode,
    RangeOccupationPayoff,
    RangeWindowSpec,
    validate_range_payoff,
)
from commodex.instruments.payoffs.spread.base import SpreadPayoffMode
from commodex.instruments.payoffs.state_dependent import (
    ContractualStatePayoff,
    InventoryDependentPayoff,
    InventoryTierRule,
    PriorExerciseDependentPayoff,
    validate_state_dependent_payoff,
)
from commodex.instruments.payoffs.types import PayoffState
from commodex.instruments.payoffs.vanilla.call import CallPayoff
from commodex.instruments.payoffs.vanilla.put import PutPayoff

UTC = timezone.utc


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.forward_start",
        "commodex.instruments.payoffs.forward_start.base",
        "commodex.instruments.payoffs.forward_start.deferred_strike",
        "commodex.instruments.payoffs.forward_start.percentage_strike",
        "commodex.instruments.payoffs.forward_start.validation",
        "commodex.instruments.payoffs.compound",
        "commodex.instruments.payoffs.compound.base",
        "commodex.instruments.payoffs.compound.options",
        "commodex.instruments.payoffs.compound.validation",
        "commodex.instruments.payoffs.chooser",
        "commodex.instruments.payoffs.chooser.base",
        "commodex.instruments.payoffs.chooser.chooser",
        "commodex.instruments.payoffs.chooser.validation",
        "commodex.instruments.payoffs.cliquet",
        "commodex.instruments.payoffs.cliquet.base",
        "commodex.instruments.payoffs.cliquet.cliquet",
        "commodex.instruments.payoffs.cliquet.validation",
        "commodex.instruments.payoffs.range",
        "commodex.instruments.payoffs.range.base",
        "commodex.instruments.payoffs.range.accrual",
        "commodex.instruments.payoffs.range.corridor",
        "commodex.instruments.payoffs.range.validation",
        "commodex.instruments.payoffs.conditional",
        "commodex.instruments.payoffs.conditional.base",
        "commodex.instruments.payoffs.conditional.conditions",
        "commodex.instruments.payoffs.conditional.multi_stage",
        "commodex.instruments.payoffs.conditional.validation",
        "commodex.instruments.payoffs.path_dependent",
        "commodex.instruments.payoffs.path_dependent.base",
        "commodex.instruments.payoffs.path_dependent.statistics",
        "commodex.instruments.payoffs.path_dependent.event_path",
        "commodex.instruments.payoffs.path_dependent.validation",
        "commodex.instruments.payoffs.state_dependent",
        "commodex.instruments.payoffs.state_dependent.base",
        "commodex.instruments.payoffs.state_dependent.inventory",
        "commodex.instruments.payoffs.state_dependent.exercise_state",
        "commodex.instruments.payoffs.state_dependent.contractual_state",
        "commodex.instruments.payoffs.state_dependent.validation",
    ],
)
def test_all_section16_exotic_modules_importable(module_name: str) -> None:
    assert importlib.import_module(module_name) is not None


# ---------------------------------------------------------------------------
# 16.1 Forward-start options
# ---------------------------------------------------------------------------


def test_forward_start_deferred_and_percentage_strike() -> None:
    # K = 1.05 * S_{T_0}; S_{T_0} = 80 => K = 84; S_T = 92 => Q * (92 - 84) = 8000
    fs = PercentageStrikeOptionPayoff(
        payoff_id="fs.wti.call",
        currency="USD",
        strike_fixing_key="WTI_T0",
        settlement_price_key="WTI_T",
        strike_multiplier=Decimal("1.05"),
        quantity=Decimal("1000"),
    )
    assert validate_forward_start_payoff(fs, raise_on_error=True).is_valid
    deps = fs.get_dependencies()
    assert any(d.dependency_kind == "strike_determination_observable" and d.target_reference == "WTI_T0" for d in deps)

    # Partial after T0 fixes while T still pending
    res_part = fs.evaluate({"WTI_T0": Decimal("80")})
    assert res_part.status is EvaluationStatus.PARTIAL
    assert res_part.value is None
    assert "determined_strike=84" in res_part.diagnostics
    assert res_part.unresolved_requirements == ("WTI_T",)

    # Complete after T settles
    res_full = fs.evaluate({"WTI_T0": Decimal("80"), "WTI_T": Decimal("92")})
    assert res_full.status is EvaluationStatus.COMPLETE
    assert res_full.value == Decimal("8000.00")
    assert evaluate_percentage_strike_option(Decimal("80"), Decimal("92"), alpha=Decimal("1.05"), quantity=Decimal("1000")) == Decimal("8000.00")

    # Deferred affine strike with cap: K = min(90, 1.0 * 95 + 2) = 90
    ds = DeferredStrikeOptionPayoff(
        payoff_id="fs.affine.put",
        currency="USD",
        right=PayoffRight.PUT,
        strike_fixing_key="S0",
        settlement_price_key="ST",
        strike_spread=Decimal("2"),
        strike_cap=Decimal("90"),
        quantity=Decimal("100"),
    )
    assert ds.evaluate({"S0": Decimal("95"), "ST": Decimal("85")}).value == Decimal("500")


# ---------------------------------------------------------------------------
# 16.2 Compound options
# ---------------------------------------------------------------------------


def test_compound_options_instrument_transfer_and_external_cash_valuation() -> None:
    # Instrument-settled Call-on-Call produces typed transfer instruction, NEVER collapses to cash
    coc = CallOnCallPayoff(
        payoff_id="cmp.coc",
        currency="USD",
        underlying_option_reference="OPT.WTI.DEC27.C80",
        compound_strike=Decimal("4.50"),
        quantity=Decimal("1000"),
    )
    assert validate_compound_payoff(coc, raise_on_error=True).is_valid
    dec = ExerciseDecision(
        decision_id="DEC-CMP-1",
        exercised=True,
        decision_time=datetime(2026, 6, 1, 15, 0, tzinfo=UTC),
        is_confirmed_realised=True,
    )
    res_instr = coc.evaluate({"exercise_decision": dec})
    assert res_instr.status is EvaluationStatus.COMPLETE
    assert res_instr.outcome_type is PayoffOutcomeType.COMPOSITE
    assert res_instr.value is None  # Must NOT collapse to cash
    assert res_instr.component_results[0].outcome_type is PayoffOutcomeType.POSITION_CREATION
    assert res_instr.component_results[1].value == Decimal("-4500.00")  # Pays strike to buy option

    instr = coc.evaluate_instrument_instruction({"exercise_decision": dec})
    assert instr is not None
    assert instr.exercised is True
    assert instr.instruction_action == "CREATE_OR_BUY_OPTION"
    assert instr.underlying_option_reference == "OPT.WTI.DEC27.C80"

    # Cash-settled compound option MUST require external underlying_value_key (never self-prices)
    with pytest.raises(ValueError, match="external underlying_value_key"):
        PutOnCallPayoff(
            payoff_id="cmp.bad.cash",
            currency="USD",
            underlying_option_reference="OPT.1",
            compound_strike=Decimal("5"),
            settlement_mode=CompoundSettlementMode.CASH_SETTLED,
        )

    pop_cash = PutOnPutPayoff(
        payoff_id="cmp.pop.cash",
        currency="USD",
        underlying_option_reference="OPT.GAS.P3",
        compound_strike=Decimal("6.00"),
        settlement_mode=CompoundSettlementMode.CASH_SETTLED,
        exercise_treatment=ExerciseTreatment.AUTOMATIC,
        underlying_value_key="EXT_VAL_OPT_GAS_P3",
        quantity=Decimal("500"),
    )
    # Missing external valuation -> UNRESOLVED
    assert pop_cash.evaluate({}).status is EvaluationStatus.UNRESOLVED
    # External valuation = 4.20 => Put-on-Put pays 500 * max(6.00 - 4.20, 0) = 900
    assert pop_cash.evaluate({"EXT_VAL_OPT_GAS_P3": Decimal("4.20")}).value == Decimal("900.00")
    assert CallOnPutPayoff(
        payoff_id="cmp.cop",
        currency="USD",
        underlying_option_reference="OPT.2",
        compound_strike=Decimal("3"),
    ).compound_kind.inner_right is PayoffRight.PUT


# ---------------------------------------------------------------------------
# Chooser payoffs
# ---------------------------------------------------------------------------


def test_chooser_explicit_selection_and_no_implicit_optimal_modelling() -> None:
    call = CallPayoff(
        payoff_id="ch.call",
        currency="USD",
        reference_price_key="WTI",
        strike_price=Decimal("80"),
        quantity=Decimal("100"),
    )
    put = PutPayoff(
        payoff_id="ch.put",
        currency="USD",
        reference_price_key="WTI",
        strike_price=Decimal("80"),
        quantity=Decimal("100"),
    )
    chooser = build_simple_chooser(payoff_id="ch.wti", currency="USD", call_payoff=call, put_payoff=put)
    assert validate_chooser_payoff(chooser, raise_on_error=True).is_valid

    # Unmade choice -> UNRESOLVED (never guesses optimal branch!)
    res_pending = chooser.evaluate({"WTI": Decimal("90")})
    assert res_pending.status is EvaluationStatus.UNRESOLVED
    assert res_pending.unresolved_requirements == ("chooser_selection",)

    # Explicit confirmed selection of "put" when WTI=72 => 100*(80-72) = 800
    sel = ChooserSelection(
        decision_id="CH-1",
        selected_choice_id="put",
        selection_time=datetime(2026, 5, 1, 12, 0, tzinfo=UTC),
        is_confirmed_realised=True,
    )
    res_put = chooser.evaluate({"WTI": Decimal("72"), "chooser_selection": sel})
    assert res_put.status is EvaluationStatus.COMPLETE
    assert res_put.value == Decimal("800")

    # Terminal best-of opt-in evaluates both branches when explicitly enabled
    term_ch = build_simple_chooser(
        payoff_id="ch.term",
        currency="USD",
        call_payoff=call,
        put_payoff=put,
        allow_terminal_best_of_selection=True,
    )
    assert term_ch.evaluate({"WTI": Decimal("92")}).value == Decimal("1200")


# ---------------------------------------------------------------------------
# 16.3 Cliquet payoffs
# ---------------------------------------------------------------------------


def test_cliquet_percentage_and_non_positive_commodity_price_returns() -> None:
    clq = CliquetPayoff(
        payoff_id="clq.oil",
        currency="USD",
        periods=(
            CliquetPeriodSpec(period_id="P1", start_price_key="S0", end_price_key="S1"),
            CliquetPeriodSpec(period_id="P2", start_price_key="S1", end_price_key="S2"),
            CliquetPeriodSpec(period_id="P3", start_price_key="S2", end_price_key="S3"),
        ),
        default_local_floor=Decimal("-0.05"),
        default_local_cap=Decimal("0.08"),
        global_floor=Decimal("0"),
        global_cap=Decimal("0.12"),
        notional=Decimal("100000"),
    )
    assert validate_cliquet_payoff(clq, raise_on_error=True).is_valid

    # S0=100 -> S1=115 (+15% -> capped +8%), S1=115 -> S2=92 (-20% -> floored -5%), S2=92 -> S3=101.2 (+10% -> capped +8%)
    # Sum = 0.08 - 0.05 + 0.08 = 0.11 (inside [0, 0.12]) => 100,000 * 0.11 = 11,000
    res = clq.evaluate({"S0": Decimal("100"), "S1": Decimal("115"), "S2": Decimal("92"), "S3": Decimal("101.2")})
    assert res.status is EvaluationStatus.COMPLETE
    assert res.value == Decimal("11000.00")
    assert (
        evaluate_cliquet_series(
            [Decimal("100"), Decimal("115"), Decimal("92"), Decimal("101.2")],
            notional=Decimal("100000"),
            local_floor=Decimal("-0.05"),
            local_cap=Decimal("0.08"),
            global_floor=Decimal("0"),
            global_cap=Decimal("0.12"),
        )
        == Decimal("11000.00")
    )

    # Partial evaluation when S3 not yet observed
    res_part = clq.evaluate({"S0": Decimal("100"), "S1": Decimal("115"), "S2": Decimal("92")})
    assert res_part.status is EvaluationStatus.PARTIAL
    assert res_part.value is None

    # Non-positive price rejected by SIMPLE_PERCENTAGE
    with pytest.raises(ValueError, match="start_price > 0"):
        clq.evaluate({"S0": Decimal("-10"), "S1": Decimal("5"), "S2": Decimal("10"), "S3": Decimal("12")})

    # Alternative return definition (NORMALISED_DIFFERENCE) safely handles negative power prices!
    clq_pwr = CliquetPayoff(
        payoff_id="clq.power.neg",
        currency="EUR",
        return_definition=CliquetReturnDefinition.NORMALISED_DIFFERENCE,
        reference_denominator=Decimal("50"),
        periods=(CliquetPeriodSpec(period_id="H1", start_price_key="P0", end_price_key="P1"),),
        default_local_floor=Decimal("-0.50"),
        default_local_cap=Decimal("0.50"),
        notional=Decimal("1000"),
    )
    # (-10 -> +15) / 50 = +0.50 => 1000 * 0.50 = 500
    assert clq_pwr.evaluate({"P0": Decimal("-10"), "P1": Decimal("15")}).value == Decimal("500.0")


# ---------------------------------------------------------------------------
# 16.4 Range accrual, continuous occupation, and corridor
# ---------------------------------------------------------------------------


def test_range_accrual_corridor_and_continuous_occupation_guard() -> None:
    ra = RangeAccrualPayoff(
        payoff_id="rng.gas",
        currency="EUR",
        windows=(
            RangeWindowSpec(window_id="D1", observable_key="GAS_D1", lower_bound=Decimal("30"), upper_bound=Decimal("40"), accrual_rate=Decimal("100")),
            RangeWindowSpec(window_id="D2", observable_key="GAS_D2", lower_bound=Decimal("32"), upper_bound=Decimal("42"), accrual_rate=None, accrual_rate_key="RATE_D2"),
            RangeWindowSpec(window_id="D3", observable_key="GAS_D3", lower_bound=Decimal("30"), upper_bound=Decimal("40"), accrual_rate=Decimal("100"), upper_boundary=BoundaryTreatment.STRICT),
        ),
    )
    assert validate_range_payoff(ra, raise_on_error=True).is_valid
    # D1=35 (in -> 100), D2=41 (in -> 150), D3=40 (strict upper -> out -> 0) => 250
    res = ra.evaluate({"GAS_D1": Decimal("35"), "GAS_D2": Decimal("41"), "RATE_D2": Decimal("150"), "GAS_D3": Decimal("40")})
    assert res.status is EvaluationStatus.COMPLETE
    assert res.value == Decimal("250")

    # Corridor with cap = 200 clips 250 -> 200
    corr = CorridorPayoff(
        payoff_id="rng.corr",
        currency="EUR",
        windows=ra.windows,
        corridor_floor=Decimal("50"),
        corridor_cap=Decimal("200"),
    )
    assert corr.evaluate({"GAS_D1": Decimal("35"), "GAS_D2": Decimal("41"), "RATE_D2": Decimal("150"), "GAS_D3": Decimal("40")}).value == Decimal("200")

    # Continuous occupation: sparse discrete observations alone MUST NOT establish continuous occupation!
    occ = RangeOccupationPayoff(
        payoff_id="rng.occ",
        currency="EUR",
        windows=(
            RangeWindowSpec(
                window_id="M1",
                observable_key="PWR_M1",
                lower_bound=Decimal("40"),
                upper_bound=Decimal("80"),
                accrual_rate=Decimal("1000"),
                occupation_evidence_key="OCC_M1",
            ),
        ),
    )
    res_sparse = occ.evaluate({"PWR_M1": Decimal("60")})
    assert res_sparse.status is EvaluationStatus.UNRESOLVED
    assert "continuous_occupation_unestablished_from_sparse_observations" in res_sparse.diagnostics

    # Incomplete coverage evidence -> still NOT COMPLETE
    inc_ev = ContinuousOccupationEvidence(
        window_id="M1", occupied_duration=Decimal("300"), total_duration=Decimal("720"), is_complete_coverage=False
    )
    assert occ.evaluate({"OCC_M1": inc_ev}).status is EvaluationStatus.UNRESOLVED

    # Complete continuous occupation evidence (540 / 720 = 0.75) => 750
    full_ev = ContinuousOccupationEvidence(
        window_id="M1", occupied_duration=Decimal("540"), total_duration=Decimal("720"), is_complete_coverage=True
    )
    assert occ.evaluate({"OCC_M1": full_ev}).value == Decimal("750.00")


# ---------------------------------------------------------------------------
# Conditional & Multi-stage payoffs
# ---------------------------------------------------------------------------


def test_conditional_threshold_event_expression_logical_and_multi_stage() -> None:
    t_cond = ThresholdRuleCondition(
        threshold=ThresholdCondition(observable_key="OIL", level=Decimal("80"), direction=ThresholdDirection.ABOVE)
    )
    e_cond = EventCondition(event_key="SHIPMENT_CONFIRMED", expected_occurred=True)
    expr_cond = ExpressionCondition(
        condition_id="spread_gt_5",
        expression=GreaterThan(
            Subtract(ObservableValue("BRENT"), ObservableValue("WTI")),
            Constant(Decimal("5")),
        ),
    )
    comb = LogicalCondition(operator=LogicalOperator.AND, operands=(t_cond, e_cond, expr_cond))

    cp = ConditionalPayoff(
        payoff_id="cond.bonus",
        currency="USD",
        condition=comb,
        if_true_amount=Decimal("2500"),
        if_false_amount=Decimal("0"),
    )
    assert validate_conditional_payoff(cp, raise_on_error=True).is_valid
    # Missing event -> UNCONFIRMED -> UNRESOLVED (never coerced to False!)
    assert cp.evaluate({"OIL": Decimal("85"), "BRENT": Decimal("90"), "WTI": Decimal("82")}).status is EvaluationStatus.UNRESOLVED
    # Short-circuit False when OIL=70 even if event missing
    assert cp.evaluate({"OIL": Decimal("70"), "BRENT": Decimal("90"), "WTI": Decimal("82")}).value == Decimal("0")
    # All true -> 2500
    assert cp.evaluate({"OIL": Decimal("85"), "SHIPMENT_CONFIRMED": True, "BRENT": Decimal("90"), "WTI": Decimal("82")}).value == Decimal("2500")

    # Multi-stage autocallable structure
    ms = MultiStageConditionalPayoff(
        payoff_id="cond.autocall",
        currency="USD",
        stages=(
            StageRule(
                stage_id="S1",
                condition=ThresholdRuleCondition(
                    threshold=ThresholdCondition(observable_key="P1", level=Decimal("100"), direction=ThresholdDirection.ABOVE, boundary=BoundaryTreatment.INCLUSIVE)
                ),
                fixed_amount=Decimal("1050"),
                stop_if_triggered=True,
            ),
            StageRule(
                stage_id="S2",
                condition=ThresholdRuleCondition(
                    threshold=ThresholdCondition(observable_key="P2", level=Decimal("95"), direction=ThresholdDirection.ABOVE, boundary=BoundaryTreatment.INCLUSIVE)
                ),
                fixed_amount=Decimal("1100"),
                stop_if_triggered=True,
            ),
        ),
        terminal_fallback_amount=Decimal("900"),
    )
    # Stage 1 triggers -> stops immediately without needing P2!
    assert ms.evaluate({"P1": Decimal("102")}).value == Decimal("1050")
    # Stage 1 fails, Stage 2 pending -> PARTIAL
    assert ms.evaluate({"P1": Decimal("95")}).status is EvaluationStatus.PARTIAL
    # Stage 1 & 2 both fail -> terminal fallback 900
    assert ms.evaluate({"P1": Decimal("95"), "P2": Decimal("90")}).value == Decimal("900")


# ---------------------------------------------------------------------------
# Path-dependent & State-dependent payoffs
# ---------------------------------------------------------------------------


def test_path_dependent_statistics_accumulated_quantity_and_event_path() -> None:
    # Rolling 2-period max average over [10, 20, 30, 10] => windows [15, 25, 20] => 25; strike=20 => 5*100 = 500
    ps = PathStatisticPayoff(
        payoff_id="pd.rollmax",
        currency="USD",
        path_key="PRICES",
        statistic=PathStatisticKind.ROLLING_MAX,
        window_size=2,
        expected_length=4,
        strike=Decimal("20"),
        quantity=Decimal("100"),
    )
    assert validate_path_dependent_payoff(ps, raise_on_error=True).is_valid
    assert ps.evaluate({"PRICES": [Decimal("10"), Decimal("20")]}).status is EvaluationStatus.PARTIAL
    assert ps.evaluate({"PRICES": [Decimal("10"), Decimal("20"), Decimal("30"), Decimal("10")]}).value == Decimal("500")

    # Max drawdown over [100, 120, 90, 110] => 120 - 90 = 30
    dd = PathStatisticPayoff(
        payoff_id="pd.dd",
        currency="USD",
        path_key="PRICES",
        statistic=PathStatisticKind.MAX_DRAWDOWN,
        mode=SpreadPayoffMode.LINEAR,
    )
    assert dd.evaluate({"PRICES": [Decimal("100"), Decimal("120"), Decimal("90"), Decimal("110")]}).value == Decimal("30")

    # Accumulated quantity bonus above 1000 MWh at 2 EUR/MWh, capped at 500 EUR
    aq = AccumulatedQuantityPayoff(
        payoff_id="pd.accqty",
        currency="EUR",
        quantity_path_key="GEN_PATH",
        quantity_unit="MWh",
        rate_per_unit=Decimal("2"),
        strike_quantity=Decimal("1000"),
        payout_cap=Decimal("500"),
    )
    # Sum = 1350 => excess 350 * 2 = 700 -> capped at 500
    assert aq.evaluate({"GEN_PATH": [Decimal("450"), Decimal("500"), Decimal("400")]}).value == Decimal("500")

    # Event path with cap=2 short-circuits even when E3 is still pending
    ep = EventPathPayoff(
        payoff_id="pd.events",
        currency="USD",
        event_keys=("E1", "E2", "E3"),
        rule=EventPathRule.COUNT_OCCURRENCES,
        payout_per_event=Decimal("250"),
        max_payable_events=2,
    )
    assert ep.evaluate({"E1": True, "E2": True}).value == Decimal("500")
    assert ep.evaluate({"E1": True, "E2": False}).status is EvaluationStatus.PARTIAL


def test_state_dependent_inventory_prior_exercise_and_contractual_state_expression() -> None:
    now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    state = PayoffState(
        state_id="ST-001",
        as_of=now,
        step_index=2,
        inventory_level=Decimal("6000"),
        cumulative_quantity=Decimal("1500"),
        exercise_count=1,
        values={"carry_factor": Decimal("1.25")},
    )

    # Inventory tier storage charge
    inv_p = InventoryDependentPayoff(
        payoff_id="sd.storage",
        currency="EUR",
        inventory_unit="MWh",
        tiers=(
            InventoryTierRule(tier_id="low", min_inventory=Decimal("0"), max_inventory=Decimal("5000"), unit_rate=Decimal("0.10")),
            InventoryTierRule(tier_id="high", min_inventory=Decimal("5000.01"), max_inventory=Decimal("10000"), unit_rate=Decimal("0.15"), fixed_amount=Decimal("200")),
        ),
    )
    assert validate_state_dependent_payoff(inv_p, raise_on_error=True).is_valid
    assert inv_p.evaluate({}).status is EvaluationStatus.UNRESOLVED
    # 6000 MWh in high tier => 200 + 6000*0.15 = 1100
    assert inv_p.evaluate({"contractual_state": state}).value == Decimal("1100.00")

    # Prior exercise dependent with step-down factors (1.0, 0.5, 0.25) and max_exercises=2
    inner = CallPayoff(payoff_id="sd.inner", currency="USD", reference_price_key="WTI", strike_price=Decimal("80"), quantity=Decimal("100"))
    ex_p = PriorExerciseDependentPayoff(
        payoff_id="sd.ex",
        currency="USD",
        inner_payoff=inner,
        max_exercises=2,
        step_down_factors=(Decimal("1.0"), Decimal("0.5")),
    )
    # exercise_count=1 => factor 0.5 * (100 * (90 - 80)) = 500
    assert ex_p.evaluate({"WTI": Decimal("90"), "contractual_state": state}).value == Decimal("500.0")
    # exercise_count=2 => capacity exhausted -> 0
    exhausted = PayoffState(state_id="ST-002", as_of=now, exercise_count=2)
    assert ex_p.evaluate({"WTI": Decimal("90"), "contractual_state": exhausted}).value == Decimal("0")

    # Declarative contractual state expression: (WTI * state.carry_factor) + state.step_index
    cs_p = ContractualStatePayoff(
        payoff_id="sd.expr",
        currency="USD",
        expression=Add(
            Multiply(ObservableValue("WTI"), StateVariable("carry_factor")),
            StateVariable("step_index"),
        ),
        required_state_keys=("carry_factor",),
    )
    # 80 * 1.25 + 2 = 102
    assert cs_p.evaluate({"WTI": Decimal("80"), "contractual_state": state}).value == Decimal("102.00")
    # Also works cleanly with a real PayoffContext
    ctx = create_realised_context(effective_at=now, knowledge_time=now, contractual_state=state)
    assert inv_p.evaluate(ctx).value == Decimal("1100.00")
