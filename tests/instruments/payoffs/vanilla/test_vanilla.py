"""Comprehensive unit tests for Section 8 — Vanilla Commodity Option Payoffs."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.payoffs.base import NonLinearPayoff
from commodex.instruments.payoffs.context import (
    ExerciseDecision,
    create_realised_context,
)
from commodex.instruments.payoffs.enums import (
    EvaluationStatus,
    ExerciseTreatment,
    PayoffOutcomeType,
    PayoffRight,
)
from commodex.instruments.payoffs.vanilla import (
    CallPayoff,
    CappedCallPayoff,
    CappedPutPayoff,
    CashExerciseOutcome,
    FlooredVanillaPayoff,
    FuturesExerciseOutcome,
    LeveragedVanillaPayoff,
    MultiExercisePayoff,
    MultiExerciseSlot,
    NoExerciseOutcome,
    OptionPositionSide,
    PartialExercisePayoff,
    PhysicalExerciseOutcome,
    PutPayoff,
    SpreadCallPayoff,
    SpreadPutPayoff,
    SwapExerciseOutcome,
    VanillaSettlementMethod,
    call_intrinsic,
    compute_intrinsic_value,
    evaluate_call_payoff,
    evaluate_put_payoff,
    put_intrinsic,
    spread_call_intrinsic,
    spread_put_intrinsic,
    validate_vanilla_payoff,
)

ALL_13_SUBMODULES = (
    "base",
    "call",
    "put",
    "intrinsic",
    "spread_call",
    "spread_put",
    "capped_call",
    "capped_put",
    "floored",
    "leveraged",
    "partial_exercise",
    "multi_exercise",
    "validation",
)


def test_all_14_vanilla_modules_importable() -> None:
    root = importlib.import_module("commodex.instruments.payoffs.vanilla")
    assert root is not None
    for name in ALL_13_SUBMODULES:
        mod = importlib.import_module(f"commodex.instruments.payoffs.vanilla.{name}")
        assert mod is not None


# ---------------------------------------------------------------------------
# 8.1 Call & Put + Negative Prices & Negative Strikes
# ---------------------------------------------------------------------------


def test_section_8_1_worked_example_and_negative_prices_and_strikes() -> None:
    # Exact Section 8.1 worked example: K=75, S=90, Q=1000 bbl -> Call = 15000 USD, Put = 0
    call_res = evaluate_call_payoff(
        settlement_price=Decimal("90"),
        strike_price=Decimal("75"),
        quantity=Decimal("1000"),
        currency="USD",
    )
    assert call_res.status is EvaluationStatus.COMPLETE
    assert call_res.value == Decimal("15000")
    assert "payoff_per_unit=15" in call_res.diagnostics
    assert "gross_payoff=15000" in call_res.diagnostics

    put_res = evaluate_put_payoff(
        settlement_price=Decimal("90"),
        strike_price=Decimal("75"),
        quantity=Decimal("1000"),
        currency="USD",
    )
    assert put_res.status is EvaluationStatus.COMPLETE
    assert put_res.value == Decimal("0")

    # Negative settlement price & negative strike supported deliberately
    neg_put = evaluate_put_payoff(
        settlement_price=Decimal("-37.63"),
        strike_price=Decimal("-10.00"),
        quantity=Decimal("1000"),
        currency="USD",
    )
    assert neg_put.value == Decimal("27630.00")

    neg_call = evaluate_call_payoff(
        settlement_price=Decimal("-5.00"),
        strike_price=Decimal("-10.00"),
        quantity=Decimal("100"),
        currency="USD",
    )
    assert neg_call.value == Decimal("500.00")


# ---------------------------------------------------------------------------
# 8.3 Intrinsic value vs contractual payoff (American / Explicit Exercise)
# ---------------------------------------------------------------------------


def test_intrinsic_value_versus_contractual_payoff_requires_exercise_decision() -> None:
    now = datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)
    american_call = CallPayoff(
        payoff_id="wti-am-call",
        reference_price_key="wti",
        strike_price=Decimal("75"),
        quantity=Decimal("1000"),
        currency="USD",
        exercise_treatment=ExerciseTreatment.EXPLICIT,
    )
    assert isinstance(american_call, NonLinearPayoff)

    # Pure intrinsic value is $15,000 even before exercise
    ctx_no_ex = create_realised_context(
        effective_at=now,
        knowledge_time=now,
        realised_observations={"wti": Decimal("90")},
    )
    intr = compute_intrinsic_value(american_call, ctx_no_ex)
    assert intr is not None
    assert intr.per_unit == Decimal("15")
    assert intr.total == Decimal("15000")
    assert intr.is_in_the_money is True

    # Contractual payoff WITHOUT exercise decision MUST be UNRESOLVED (never auto-exercised!)
    res_no_ex = american_call.evaluate(ctx_no_ex)
    assert res_no_ex.status is EvaluationStatus.UNRESOLVED
    assert res_no_ex.value is None
    assert "exercise_decision" in res_no_ex.unresolved_requirements

    # Explicit decision NOT to exercise -> $0 even though $15,000 ITM!
    ctx_decline = create_realised_context(
        effective_at=now,
        knowledge_time=now,
        realised_observations={"wti": Decimal("90")},
        exercise_decisions=(
            ExerciseDecision(
                decision_id="dec-decline",
                exercised=False,
                decision_time=now,
                is_confirmed_realised=True,
            ),
        ),
    )
    out_decline = american_call.evaluate_outcome(ctx_decline)
    assert isinstance(out_decline, NoExerciseOutcome)
    assert out_decline.exercised is False
    assert out_decline.intrinsic_per_unit == Decimal("15")
    assert american_call.evaluate(ctx_decline).value == Decimal("0")

    # Explicit confirmed exercise -> $15,000 CashExerciseOutcome
    ctx_ex = create_realised_context(
        effective_at=now,
        knowledge_time=now,
        realised_observations={"wti": Decimal("90")},
        exercise_decisions=(
            ExerciseDecision(
                decision_id="dec-ex",
                exercised=True,
                decision_time=now,
                is_confirmed_realised=True,
            ),
        ),
    )
    out_ex = american_call.evaluate_outcome(ctx_ex)
    assert isinstance(out_ex, CashExerciseOutcome)
    assert out_ex.total_payoff == Decimal("15000")
    assert american_call.evaluate(ctx_ex).value == Decimal("15000")

    # Automatic option with explicit contrary "do not exercise" notice -> $0!
    auto_call = CallPayoff(
        payoff_id="wti-auto-call",
        reference_price_key="wti",
        strike_price=Decimal("75"),
        quantity=Decimal("1000"),
        currency="USD",
        exercise_treatment=ExerciseTreatment.AUTOMATIC,
    )
    assert auto_call.evaluate(ctx_decline).value == Decimal("0")

    # Intrinsic module helpers
    assert call_intrinsic(settlement_price=90, strike_price=75, quantity=1000, currency="USD").total == Decimal("15000")
    assert put_intrinsic(settlement_price=60, strike_price=75, quantity=1000, currency="USD").total == Decimal("15000")
    assert spread_call_intrinsic(price_1=90, price_2=80, strike_price=5, quantity=100, currency="USD").total == Decimal("500")
    assert spread_put_intrinsic(price_1=82, price_2=80, strike_price=5, quantity=100, currency="USD").total == Decimal("300")


# ---------------------------------------------------------------------------
# 8.2 Typed contractual outcomes: Physical, Futures, and Swap exercise
# ---------------------------------------------------------------------------


def test_typed_physical_futures_and_swap_exercise_outcomes_do_not_pay_cash() -> None:
    now = datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc)
    ex_dec = ExerciseDecision(decision_id="ex-1", exercised=True, decision_time=now, is_confirmed_realised=True)
    ctx = create_realised_context(
        effective_at=now,
        knowledge_time=now,
        realised_observations={"S": Decimal("90")},
        exercise_decisions=(ex_dec,),
    )

    # Physical Call -> BUY 1000 bbl @ $75 (PayoffResult.value is None, outcome_type=QUANTITY!)
    phys_call = CallPayoff(
        payoff_id="phys-call",
        reference_price_key="S",
        strike_price=Decimal("75"),
        quantity=Decimal("1000"),
        quantity_unit="bbl",
        currency="USD",
        settlement_method=VanillaSettlementMethod.PHYSICAL,
        underlying_instrument_ref="CRUDE_BRENT_CARGO",
        exercise_treatment=ExerciseTreatment.EXPLICIT,
    )
    phys_outcome = phys_call.evaluate_outcome(ctx)
    assert isinstance(phys_outcome, PhysicalExerciseOutcome)
    assert phys_outcome.action == "BUY"
    assert phys_outcome.quantity == Decimal("1000")
    assert phys_outcome.strike_price == Decimal("75")
    phys_res = phys_call.evaluate(ctx)
    assert phys_res.outcome_type is PayoffOutcomeType.QUANTITY
    assert phys_res.value is None
    assert phys_res.quantity == Decimal("1000")

    # Futures Put (holder) -> SHORT futures position (5 contracts * 1000 bbl)
    fut_put = PutPayoff(
        payoff_id="fut-put",
        reference_price_key="S",
        strike_price=Decimal("100"),
        quantity=Decimal("5"),
        contract_multiplier=Decimal("1000"),
        currency="USD",
        settlement_method=VanillaSettlementMethod.FUTURES,
        underlying_instrument_ref="CL_2027Z",
        exercise_treatment=ExerciseTreatment.EXPLICIT,
    )
    fut_outcome = fut_put.evaluate_outcome(ctx)
    assert isinstance(fut_outcome, FuturesExerciseOutcome)
    assert fut_outcome.position_direction == "SHORT"
    assert fut_outcome.contract_count == Decimal("5")
    assert fut_outcome.total_quantity == Decimal("5000")
    assert fut_outcome.entry_strike_price == Decimal("100")
    fut_res = fut_put.evaluate(ctx)
    assert fut_res.outcome_type is PayoffOutcomeType.POSITION_CREATION
    assert fut_res.value is None

    # Swaption Call (payer swaption) -> PAY fixed @ 75, RECEIVE floating
    swap_call = CallPayoff(
        payoff_id="swaption-call",
        reference_price_key="S",
        strike_price=Decimal("75"),
        quantity=Decimal("10000"),
        currency="EUR",
        settlement_method=VanillaSettlementMethod.SWAP,
        underlying_instrument_ref="TTF_CAL27_SWAP",
        exercise_treatment=ExerciseTreatment.EXPLICIT,
    )
    swap_outcome = swap_call.evaluate_outcome(ctx)
    assert isinstance(swap_outcome, SwapExerciseOutcome)
    assert swap_outcome.fixed_leg_direction == "PAY"
    assert swap_outcome.floating_leg_direction == "RECEIVE"
    assert swap_outcome.fixed_strike_price == Decimal("75")
    assert swap_call.evaluate(ctx).value is None


# ---------------------------------------------------------------------------
# 8.2 Spread, Capped, Floored, Leveraged, Partial & Multi-Exercise + Validation
# ---------------------------------------------------------------------------


def test_spread_capped_floored_and_leveraged_vanilla_variants() -> None:
    # Spread Call & Put (including negative spread strike)
    sc = SpreadCallPayoff(
        payoff_id="crack-call",
        primary_price_key="gasoline",
        secondary_price_key="crude",
        strike_price=Decimal("-2.00"),
        quantity=Decimal("1000"),
        currency="USD",
    )
    # Spread = 79 - 80 = -1.00; max(-1 - (-2), 0) = 1.00 * 1000 = 1000
    assert sc.evaluate({"gasoline": Decimal("79"), "crude": Decimal("80")}).value == Decimal("1000.00")

    sp = SpreadPutPayoff(
        payoff_id="cal-put",
        primary_price_key="m1",
        secondary_price_key="m2",
        strike_price=Decimal("2.00"),
        quantity=Decimal("500"),
        currency="USD",
    )
    # Spread = 75 - 78 = -3; max(2 - (-3), 0) = 5 * 500 = 2500
    assert sp.evaluate({"m1": Decimal("75"), "m2": Decimal("78")}).value == Decimal("2500.00")

    # Capped Call & Capped Put
    cc = CappedCallPayoff(
        payoff_id="cap-call",
        reference_price_key="S",
        strike_price=Decimal("80"),
        cap_price=Decimal("95"),
        quantity=Decimal("100"),
        currency="USD",
    )
    assert cc.evaluate({"S": Decimal("110")}).value == Decimal("1500")  # capped at 15 * 100

    cp = CappedPutPayoff(
        payoff_id="cap-put",
        reference_price_key="S",
        strike_price=Decimal("80"),
        floor_price=Decimal("65"),
        quantity=Decimal("100"),
        currency="USD",
    )
    assert cp.evaluate({"S": Decimal("50")}).value == Decimal("1500")  # capped at 15 * 100

    # Floored Vanilla Payoff
    fl = FlooredVanillaPayoff(
        payoff_id="floored-call",
        right=PayoffRight.CALL,
        reference_price_key="S",
        strike_price=Decimal("80"),
        quantity=Decimal("100"),
        min_payoff_per_unit=Decimal("2"),
        floor_applies_without_exercise=True,
        currency="USD",
    )
    assert fl.evaluate({"S": Decimal("70")}).value == Decimal("200")
    assert fl.evaluate({"S": Decimal("90")}).value == Decimal("1000")

    # Leveraged Vanilla Payoff (2.5x call, capped at 20/unit, writer side = negative)
    lev = LeveragedVanillaPayoff(
        payoff_id="lev-call",
        right=PayoffRight.CALL,
        reference_price_key="S",
        strike_price=Decimal("80"),
        quantity=Decimal("100"),
        leverage=Decimal("2.5"),
        max_payoff_per_unit=Decimal("20"),
        position_side=OptionPositionSide.WRITER,
        currency="USD",
    )
    # 2.5 * (85 - 80) = 12.5 -> writer pays -1250
    assert lev.evaluate({"S": Decimal("85")}).value == Decimal("-1250.0")
    # 2.5 * (95 - 80) = 37.5 -> capped at 20 -> writer pays -2000
    assert lev.evaluate({"S": Decimal("95")}).value == Decimal("-2000")


def test_partial_exercise_multi_exercise_and_validation() -> None:
    now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)

    # Partial exercise: 1000 bbl total, min 200, step 100
    partial_opt = PartialExercisePayoff(
        payoff_id="partial-call",
        right=PayoffRight.CALL,
        reference_price_key="S",
        strike_price=Decimal("75"),
        total_quantity=Decimal("1000"),
        min_exercise_quantity=Decimal("200"),
        quantity_step=Decimal("100"),
        currency="USD",
    )
    ctx1 = create_realised_context(
        effective_at=now,
        knowledge_time=now,
        realised_observations={"S": Decimal("85")},
        exercise_decisions=(
            ExerciseDecision(
                decision_id="p1",
                exercised=True,
                decision_time=now,
                exercise_quantity=Decimal("400"),
                is_confirmed_realised=True,
            ),
        ),
    )
    r1 = partial_opt.evaluate(ctx1)
    assert r1.value == Decimal("4000")
    assert r1.resulting_state is not None
    assert r1.resulting_state.cumulative_quantity == Decimal("400")
    assert r1.resulting_state.values["remaining_quantity"] == Decimal("600")

    # Step 2 using carried PayoffState: exercise another 300 bbl
    ctx2 = create_realised_context(
        effective_at=now,
        knowledge_time=now,
        realised_observations={"S": Decimal("90")},
        contractual_state=r1.resulting_state,
        exercise_decisions=(
            ExerciseDecision(
                decision_id="p2",
                exercised=True,
                decision_time=now,
                exercise_quantity=Decimal("300"),
                is_confirmed_realised=True,
            ),
        ),
    )
    r2 = partial_opt.evaluate(ctx2)
    assert r2.value == Decimal("4500")
    assert r2.resulting_state is not None
    assert r2.resulting_state.cumulative_quantity == Decimal("700")
    assert r2.resulting_state.values["remaining_quantity"] == Decimal("300")

    # Invalid step (250 not multiple of 100) raises ValueError
    ctx_bad_step = create_realised_context(
        effective_at=now,
        knowledge_time=now,
        realised_observations={"S": Decimal("90")},
        exercise_decisions=(
            ExerciseDecision(
                decision_id="p-bad",
                exercised=True,
                decision_time=now,
                exercise_quantity=Decimal("250"),
                is_confirmed_realised=True,
            ),
        ),
    )
    with pytest.raises(ValueError):
        partial_opt.evaluate(ctx_bad_step)

    # Multi-exercise: 3 slots, max 2 exercises, max total qty 800
    multi = MultiExercisePayoff(
        payoff_id="multi-swing-call",
        right=PayoffRight.CALL,
        strike_price=Decimal("50"),
        default_exercise_quantity=Decimal("500"),
        max_exercises=2,
        max_total_quantity=Decimal("800"),
        currency="EUR",
        slots=(
            MultiExerciseSlot(slot_id="d1", price_reference="p1"),
            MultiExerciseSlot(slot_id="d2", price_reference="p2"),
            MultiExerciseSlot(slot_id="d3", price_reference="p3"),
        ),
    )
    ctx_multi = create_realised_context(
        effective_at=now,
        knowledge_time=now,
        realised_observations={"p1": Decimal("60"), "p2": Decimal("55"), "p3": Decimal("70")},
        exercise_decisions=(
            ExerciseDecision(decision_id="d1", exercised=True, decision_time=now, exercise_quantity=Decimal("500"), is_confirmed_realised=True),
            ExerciseDecision(decision_id="d2", exercised=False, decision_time=now, is_confirmed_realised=True),
            ExerciseDecision(decision_id="d3", exercised=True, decision_time=now, exercise_quantity=Decimal("300"), is_confirmed_realised=True),
        ),
    )
    rm = multi.evaluate(ctx_multi)
    assert rm.status is EvaluationStatus.COMPLETE
    # d1: (60-50)*500 = 5000, d2: 0, d3: (70-50)*300 = 6000 -> total 11000 EUR
    assert rm.value == Decimal("11000")
    assert [c.value for c in rm.component_results] == [Decimal("5000"), Decimal("0"), Decimal("6000")]
    assert rm.resulting_state is not None
    assert rm.resulting_state.exercise_count == 2
    assert rm.resulting_state.cumulative_quantity == Decimal("800")

    # Validation check
    assert validate_vanilla_payoff(multi, raise_on_error=True).is_valid
    bad_multi = MultiExercisePayoff(
        payoff_id="too-many-ex",
        right=PayoffRight.CALL,
        strike_price=Decimal("50"),
        default_exercise_quantity=Decimal("100"),
        max_exercises=5,
        max_total_quantity=Decimal("500"),
        currency="EUR",
        slots=(MultiExerciseSlot(slot_id="d1", price_reference="p1"),),
    )
    rep = validate_vanilla_payoff(bad_multi)
    assert not rep.is_valid
    assert rep.issues[0].code == "MAX_EXERCISES_EXCEEDS_SLOTS"
