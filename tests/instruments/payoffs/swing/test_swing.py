"""Unit tests for Section 20 — State-Aware Commodity Swing Payoffs (payoffs/swing/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.payoffs.conditional import EventCondition
from commodex.instruments.payoffs.enums import EvaluationStatus
from commodex.instruments.payoffs.quantity.deficiency import (
    DeficiencyPaymentBasis,
    DeficiencyPaymentSpec,
)
from commodex.instruments.payoffs.swing import (
    AsymmetricSwingPayoff,
    DailySwingConstraint,
    DailySwingPayoff,
    DownwardSwingPayoff,
    GlobalSwingConstraint,
    MultipleExerciseSwingPayoff,
    PeriodicSwingPayoff,
    SwingCarryForwardRule,
    SwingDeficiencyRule,
    SwingExecutionState,
    SwingMakeUpRule,
    SwingPenaltyRule,
    SwingPeriodSpec,
    SymmetricSwingPayoff,
    UpwardSwingPayoff,
    validate_swing_payoff,
)

UTC = timezone.utc


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.swing",
        "commodex.instruments.payoffs.swing.base",
        "commodex.instruments.payoffs.swing.daily",
        "commodex.instruments.payoffs.swing.periodic",
        "commodex.instruments.payoffs.swing.upward",
        "commodex.instruments.payoffs.swing.downward",
        "commodex.instruments.payoffs.swing.symmetric",
        "commodex.instruments.payoffs.swing.asymmetric",
        "commodex.instruments.payoffs.swing.multiple_exercise",
        "commodex.instruments.payoffs.swing.exercise_quantity",
        "commodex.instruments.payoffs.swing.cumulative_quantity",
        "commodex.instruments.payoffs.swing.daily_constraints",
        "commodex.instruments.payoffs.swing.global_constraints",
        "commodex.instruments.payoffs.swing.make_up",
        "commodex.instruments.payoffs.swing.carry_forward",
        "commodex.instruments.payoffs.swing.deficiency",
        "commodex.instruments.payoffs.swing.penalties",
        "commodex.instruments.payoffs.swing.execution_state",
        "commodex.instruments.payoffs.swing.decision_evaluation",
        "commodex.instruments.payoffs.swing.validation",
    ],
)
def test_all_20_swing_modules_importable(module_name: str) -> None:
    assert importlib.import_module(module_name) is not None


def test_daily_swing_schedule_evaluation_feasibility_ramp_and_dynamic_state() -> None:
    periods = (
        SwingPeriodSpec(period_id="D1", price_key="S1"),
        SwingPeriodSpec(period_id="D2", price_key="S2"),
        SwingPeriodSpec(period_id="D3", price_key="S3"),
    )
    swing = DailySwingPayoff(
        payoff_id="sw.gas.daily",
        currency="EUR",
        quantity_unit="MWh",
        periods=periods,
        daily_constraint=DailySwingConstraint(
            min_quantity=Decimal("10"),
            max_quantity=Decimal("30"),
            max_ramp_up=Decimal("15"),
            max_ramp_down=Decimal("15"),
        ),
        global_constraint=GlobalSwingConstraint(
            min_cumulative=Decimal("45"),
            max_cumulative=Decimal("70"),
        ),
        default_strike=Decimal("30"),
    )
    assert validate_swing_payoff(swing, raise_on_error=True).is_valid

    # Missing schedule -> UNRESOLVED (never solves max E[Pi]!)
    res_missing = swing.evaluate({"S1": Decimal("35"), "S2": Decimal("40"), "S3": Decimal("25")})
    assert res_missing.status is EvaluationStatus.UNRESOLVED

    # Partial schedule (only D1 supplied) -> PARTIAL preserving cumulative quantity
    res_part = swing.evaluate(
        {"S1": Decimal("35"), "S2": Decimal("40"), "S3": Decimal("25"), "swing_schedule": {"D1": Decimal("20")}}
    )
    assert res_part.status is EvaluationStatus.PARTIAL
    assert res_part.quantity == Decimal("20")

    # Dynamic feasible range on D2 after exercising 20 on D1 (cumulative=20, last=20):
    # Future D3 has min=10, max=30 => to hit Q_min=45, D2 >= 45 - 20 - 30 = 0 (daily min 10);
    # to stay <= Q_max=70, D2 <= 70 - 20 - 10 = 40 (daily max 30); ramp +/-15 => [10, 30]
    st_after_d1 = SwingExecutionState(cumulative_quantity=Decimal("20"), last_quantity=Decimal("20"), step_index=1)
    rng_d2 = swing.feasible_range_for_period(st_after_d1, 1)
    assert rng_d2.feasible_min == Decimal("10") and rng_d2.feasible_max == Decimal("30")
    # Now suppose D2 exercises 30 => cumulative=50, last=30. On D3 (last period):
    # Q_max=70 => D3 <= 70 - 50 = 20; ramp_down=15 => D3 >= 30 - 15 = 15 => dynamic feasible range tightened to [15, 20]!
    st_after_d2 = st_after_d1.advance(quantity=Decimal("30"))
    rng_d3 = swing.feasible_range_for_period(st_after_d2, 2)
    assert rng_d3.feasible_min == Decimal("15") and rng_d3.feasible_max == Decimal("20")
    # Round-trip PayoffState <-> SwingExecutionState
    rt = SwingExecutionState.from_payoff_state(st_after_d2.to_payoff_state())
    assert rt.cumulative_quantity == Decimal("50") and rt.last_quantity == Decimal("30")

    # Valid full schedule: D1=20 (S=35 -> +100), D2=30 (S=40 -> +300), D3=15 (S=25 -> -75) => total = 325, Q=65 in [45, 70]
    res_ok = swing.evaluate(
        {
            "S1": Decimal("35"),
            "S2": Decimal("40"),
            "S3": Decimal("25"),
            "swing_schedule": [Decimal("20"), Decimal("30"), Decimal("15")],
        }
    )
    assert res_ok.status is EvaluationStatus.COMPLETE
    assert res_ok.value == Decimal("325")
    assert res_ok.quantity == Decimal("65")

    # Ramp breach: D1=10 -> D2=30 (jump +20 > max_ramp_up 15) => INVALID
    res_ramp = swing.evaluate(
        {
            "S1": Decimal("35"),
            "S2": Decimal("40"),
            "S3": Decimal("25"),
            "swing_schedule": [Decimal("10"), Decimal("30"), Decimal("20")],
        }
    )
    assert res_ramp.status is EvaluationStatus.INVALID
    assert any("RAMP_UP_EXCEEDED" in d for d in res_ramp.diagnostics)

    # Global max breach: 25 + 25 + 25 = 75 > 70 => INVALID
    res_gmax = swing.evaluate(
        {
            "S1": Decimal("35"),
            "S2": Decimal("40"),
            "S3": Decimal("35"),
            "swing_schedule": [Decimal("25"), Decimal("25"), Decimal("25")],
        }
    )
    assert res_gmax.status is EvaluationStatus.INVALID
    assert any("GLOBAL_MAX_EXCEEDED" in d for d in res_gmax.diagnostics)


def test_swing_variants_periodic_upward_downward_symmetric_asymmetric_and_multiple_exercise() -> None:
    # Periodic multi-settlement-period swing (Jan + Feb groups)
    per = PeriodicSwingPayoff(
        payoff_id="sw.periodic",
        currency="EUR",
        quantity_unit="MWh",
        periods=(
            SwingPeriodSpec(period_id="J1", price_key="S1", settlement_group="2026-01"),
            SwingPeriodSpec(period_id="J2", price_key="S2", settlement_group="2026-01"),
            SwingPeriodSpec(period_id="F1", price_key="S3", settlement_group="2026-02"),
        ),
        daily_constraint=DailySwingConstraint(min_quantity=Decimal("0"), max_quantity=Decimal("100")),
        global_constraint=GlobalSwingConstraint(min_cumulative=Decimal("50"), max_cumulative=Decimal("250")),
        default_strike=Decimal("40"),
    )
    grps = per.evaluate_by_settlement_group(
        {"S1": Decimal("50"), "S2": Decimal("45"), "S3": Decimal("60"), "swing_schedule": [Decimal("50"), Decimal("40"), Decimal("60")]}
    )
    assert grps is not None and len(grps) == 2
    assert grps[0].settlement_group == "2026-01" and grps[0].net_payoff == Decimal("700")  # 50*10 + 40*5
    assert grps[1].settlement_group == "2026-02" and grps[1].net_payoff == Decimal("1200")  # 60*20

    # Upward swing: baseline 100, flex up to 150
    up = UpwardSwingPayoff(
        payoff_id="sw.up",
        currency="USD",
        quantity_unit="MMBtu",
        periods=(SwingPeriodSpec(period_id="P1", price_key="S1"),),
        daily_constraint=DailySwingConstraint(min_quantity=Decimal("100"), max_quantity=Decimal("150"), baseline_quantity=Decimal("100")),
        default_strike=Decimal("4"),
        baseline_reference=True,
    )
    # Swing up +40 above baseline @ S=6, K=4 => 40 * (6 - 4) = 80
    assert up.evaluate({"S1": Decimal("6"), "swing_schedule": [Decimal("140")]}).value == Decimal("80")

    # Downward swing (turn-down): baseline 100, min 60, K=4, S=2.5 => turn down 30 => 30 * (4 - 2.5) = 45
    dn = DownwardSwingPayoff(
        payoff_id="sw.down",
        currency="USD",
        quantity_unit="MMBtu",
        periods=(SwingPeriodSpec(period_id="P1", price_key="S1"),),
        daily_constraint=DailySwingConstraint(min_quantity=Decimal("60"), max_quantity=Decimal("100"), baseline_quantity=Decimal("100")),
        default_strike=Decimal("4"),
    )
    assert dn.evaluate({"S1": Decimal("2.5"), "swing_schedule": [Decimal("70")]}).value == Decimal("45.0")

    # Symmetric +/- 20% and Asymmetric (-10%, +30%)
    sym = SymmetricSwingPayoff.from_tolerance(
        payoff_id="sw.sym",
        currency="EUR",
        quantity_unit="MWh",
        baseline_quantity=Decimal("100"),
        tolerance=Decimal("0.20"),
        periods=(SwingPeriodSpec(period_id="P1", price_key="S1"),),
        default_strike=Decimal("50"),
    )
    assert sym.daily_constraint.min_quantity == Decimal("80.00") and sym.daily_constraint.max_quantity == Decimal("120.00")

    asym = AsymmetricSwingPayoff.from_tolerances(
        payoff_id="sw.asym",
        currency="EUR",
        quantity_unit="MWh",
        baseline_quantity=Decimal("100"),
        downward_tolerance=Decimal("0.10"),
        upward_tolerance=Decimal("0.30"),
        periods=(SwingPeriodSpec(period_id="P1", price_key="S1"),),
        default_strike=Decimal("50"),
    )
    assert asym.daily_constraint.min_quantity == Decimal("90.00") and asym.daily_constraint.max_quantity == Decimal("130.00")

    # Multiple-exercise swing with max_exercises=2 across 3 periods
    me = MultipleExerciseSwingPayoff(
        payoff_id="sw.multi",
        currency="USD",
        quantity_unit="bbl",
        periods=(
            SwingPeriodSpec(period_id="M1", price_key="S1"),
            SwingPeriodSpec(period_id="M2", price_key="S2"),
            SwingPeriodSpec(period_id="M3", price_key="S3"),
        ),
        daily_constraint=DailySwingConstraint(min_quantity=Decimal("0"), max_quantity=Decimal("100")),
        global_constraint=GlobalSwingConstraint(max_exercises=2),
        default_strike=Decimal("70"),
    )
    # 2 exercises (M1, M3) -> COMPLETE
    assert me.evaluate({"S1": Decimal("80"), "S2": Decimal("75"), "S3": Decimal("90"), "swing_schedule": [Decimal("100"), Decimal("0"), Decimal("100")]}).value == Decimal("3000")
    # 3 exercises -> MAX_EXERCISES_EXCEEDED -> INVALID
    res_3ex = me.evaluate({"S1": Decimal("80"), "S2": Decimal("75"), "S3": Decimal("90"), "swing_schedule": [Decimal("50"), Decimal("50"), Decimal("50")]})
    assert res_3ex.status is EvaluationStatus.INVALID
    assert any("MAX_EXERCISES_EXCEEDED" in d for d in res_3ex.diagnostics)


def test_make_up_carry_forward_deficiency_conditional_penalties_and_validation() -> None:
    # Deficiency with separate DeficiencyPaymentSpec + carry-forward offset + conditional over-take penalty
    sw = DailySwingPayoff(
        payoff_id="sw.flex",
        currency="EUR",
        quantity_unit="MWh",
        periods=(
            SwingPeriodSpec(period_id="D1", price_key="S1"),
            SwingPeriodSpec(period_id="D2", price_key="S2"),
        ),
        daily_constraint=DailySwingConstraint(min_quantity=Decimal("0"), max_quantity=Decimal("100")),
        global_constraint=GlobalSwingConstraint(
            min_cumulative=Decimal("150"),
            max_cumulative=Decimal("180"),
            allow_deficiency_with_penalty=True,
            allow_excess_with_penalty=True,
        ),
        default_strike=Decimal("40"),
        carry_forward_rule=SwingCarryForwardRule(enabled=True),
        make_up_rule=SwingMakeUpRule(enabled=True, make_up_price_differential=Decimal("5")),
        deficiency_rule=SwingDeficiencyRule(
            payment_spec=DeficiencyPaymentSpec(
                basis=DeficiencyPaymentBasis.FIXED_RATE,
                currency="EUR",
                fixed_rate=Decimal("10"),
            ),
            grants_make_up_right=True,
        ),
        penalty_rule=SwingPenaltyRule(
            over_take_rate=Decimal("25"),
            condition=EventCondition(event_key="SYSTEM_STRESS", expected_occurred=True),
        ),
    )

    # Case 1: Under-take with carry-forward credit: lifted 60 + 50 = 110 (< 150, raw def 40); prior CF=15 => net def 25
    # Gross payoff: 60*(45-40) + 50*(42-40) = 300 + 100 = 400; deficiency payment = 25*10 = 250 => net = 150; make-up granted = 25
    st_cf = SwingExecutionState(carry_forward_balance=Decimal("15"))
    se_def = sw.evaluate_schedule(
        {"S1": Decimal("45"), "S2": Decimal("42"), "swing_schedule": [Decimal("60"), Decimal("50")], "swing_state": st_cf}
    )
    assert se_def.is_complete and se_def.is_feasible
    assert se_def.net_payoff == Decimal("150")
    assert se_def.final_state.make_up_balance == Decimal("25")
    assert se_def.final_state.carry_forward_balance == Decimal("0")

    # Case 2: Lift 90 + 80 = 170 (> min 150 by 20) with prior make-up balance 25 -> uses 20 make-up @ (40 - 5) = +700 credit!
    st_mu = SwingExecutionState(make_up_balance=Decimal("25"))
    se_mu = sw.evaluate_schedule(
        {"S1": Decimal("45"), "S2": Decimal("45"), "swing_schedule": [Decimal("90"), Decimal("80")], "swing_state": st_mu}
    )
    # Gross: 170*5 = 850 + make-up credit 20*35 = 700 => 1550; remaining make-up = 5
    assert se_mu.net_payoff == Decimal("1550")
    assert se_mu.final_state.make_up_balance == Decimal("5")

    # Case 3: Over-take 100 + 90 = 190 (10 over max 180) with conditional penalty gated on SYSTEM_STRESS
    # Missing SYSTEM_STRESS -> PARTIAL (3-valued!)
    assert sw.evaluate({"S1": Decimal("50"), "S2": Decimal("50"), "swing_schedule": [Decimal("100"), Decimal("90")]}).status is EvaluationStatus.PARTIAL
    # SYSTEM_STRESS=False -> no penalty => 190*10 = 1900
    assert sw.evaluate({"S1": Decimal("50"), "S2": Decimal("50"), "swing_schedule": [Decimal("100"), Decimal("90")], "SYSTEM_STRESS": False}).value == Decimal("1900")
    # SYSTEM_STRESS=True -> penalty 10*25 = 250 => 1900 - 250 = 1650
    assert sw.evaluate({"S1": Decimal("50"), "S2": Decimal("50"), "swing_schedule": [Decimal("100"), Decimal("90")], "SYSTEM_STRESS": True}).value == Decimal("1650")

    # Validation catches unattainable global minimum (2 * 50 = 100 < 150)
    bad = DailySwingPayoff(
        payoff_id="sw.impossible",
        currency="EUR",
        quantity_unit="MWh",
        periods=(SwingPeriodSpec(period_id="D1", price_key="S1"), SwingPeriodSpec(period_id="D2", price_key="S2")),
        daily_constraint=DailySwingConstraint(min_quantity=Decimal("0"), max_quantity=Decimal("50")),
        global_constraint=GlobalSwingConstraint(min_cumulative=Decimal("150")),
        default_strike=Decimal("40"),
    )
    rep = validate_swing_payoff(bad)
    assert not rep.is_valid
    assert any(i.code == "UNATTAINABLE_GLOBAL_MIN" for i in rep.issues)
