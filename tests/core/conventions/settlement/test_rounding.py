from decimal import Decimal

import pytest

from commodex.core.conventions import RoundingMode, settlement
from commodex.core.conventions.settlement import (
    AveragingRoundingOrder,
    RoundingSchedule,
    RoundingStage,
    StageRoundingRule,
    round_and_average,
    round_decimal,
    round_monetary,
    round_to_tick,
    rounding,
)


@pytest.mark.parametrize("name", rounding.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(rounding, name)


def test_all_nine_rounding_stages_exist():
    expected = (
        "MARKET_QUOTATION",
        "INDIVIDUAL_FIXING",
        "AVERAGE_SETTLEMENT_PRICE",
        "PHYSICAL_QUANTITY",
        "QUALITY_MEASUREMENT",
        "DIFFERENTIAL",
        "FX_RATE",
        "CASH_OBLIGATION",
        "FINAL_INVOICE",
    )
    assert tuple(s.name for s in RoundingStage) == expected


@pytest.mark.parametrize(
    ("mode", "pos_expected", "neg_expected"),
    [
        (RoundingMode.HALF_UP, Decimal("0.75"), Decimal("-0.75")),
        (RoundingMode.HALF_EVEN, Decimal("0.50"), Decimal("-0.50")),
        (RoundingMode.FLOOR, Decimal("0.50"), Decimal("-0.75")),
        (RoundingMode.CEILING, Decimal("0.75"), Decimal("-0.50")),
        (RoundingMode.TOWARDS_ZERO, Decimal("0.50"), Decimal("-0.50")),
    ],
)
def test_exact_tick_size_rounding_all_modes(mode, pos_expected, neg_expected):
    # Exact midpoint between 0.50 and 0.75 with tick_size = 0.25 (e.g. quarter-cent grain tick)
    assert round_to_tick(Decimal("0.625"), Decimal("0.25"), mode=mode) == pos_expected
    assert round_to_tick(Decimal("-0.625"), Decimal("0.25"), mode=mode) == neg_expected


def test_rounding_before_vs_after_averaging_produces_different_results():
    # Classic rounding-order divergence:
    # Three observations: 10.004, 10.004, 10.004
    # Exact mean = 10.004 -> rounds to 10.00 at 2dp
    # Now consider 10.004, 10.004, 10.007:
    #   - AVERAGE_THEN_ROUND: mean = 10.005 -> HALF_UP to 2dp = 10.01
    #   - ROUND_OBSERVATIONS_THEN_AVERAGE (2dp each): [10.00, 10.00, 10.01] -> mean = 10.003333...
    #   - ROUND_BOTH (2dp each, then 2dp avg): 10.00
    obs = [Decimal("10.004"), Decimal("10.004"), Decimal("10.007")]
    schedule = RoundingSchedule(
        rules=(
            StageRoundingRule(RoundingStage.INDIVIDUAL_FIXING, RoundingMode.HALF_UP, decimal_places=2),
            StageRoundingRule(RoundingStage.AVERAGE_SETTLEMENT_PRICE, RoundingMode.HALF_UP, decimal_places=2),
        )
    )

    avg_then_round = round_and_average(obs, schedule=schedule, order=AveragingRoundingOrder.AVERAGE_THEN_ROUND)
    round_both = round_and_average(obs, schedule=schedule, order=AveragingRoundingOrder.ROUND_BOTH)
    round_obs_only = round_and_average(
        obs, schedule=schedule, order=AveragingRoundingOrder.ROUND_OBSERVATIONS_THEN_AVERAGE
    )

    assert avg_then_round.value == Decimal("10.01")
    assert round_both.value == Decimal("10.00")
    assert round_both.observations_used == (Decimal("10.00"), Decimal("10.00"), Decimal("10.01"))
    assert avg_then_round.value != round_both.value
    assert round_obs_only.value == Decimal("30.01") / Decimal("3")


def test_configurable_pipeline_order_of_operations_and_monetary_precision():
    # Order matters when chaining coarser vs finer stages
    schedule = RoundingSchedule(
        rules=(
            StageRoundingRule(RoundingStage.MARKET_QUOTATION, RoundingMode.HALF_UP, increment=Decimal("0.05")),
            StageRoundingRule(RoundingStage.CASH_OBLIGATION, RoundingMode.HALF_UP, decimal_places=2),
            StageRoundingRule(RoundingStage.FINAL_INVOICE, RoundingMode.HALF_UP, decimal_places=0),
        )
    )
    # Default order: 12.474 -> tick 0.05 => 12.45 -> 2dp => 12.45 -> 0dp => 12
    p1 = schedule.apply_pipeline(Decimal("12.474"))
    assert p1.output_value == Decimal("12")
    assert len(p1.steps) == 3

    # Reverse order (0dp first then 2dp): 12.474 -> 12 -> 12.00 -> 12.00
    # Better divergence: 12.48 -> tick 0.05 => 12.50 -> 0dp => 13 vs 0dp first => 12
    p_tick_then_inv = schedule.apply_pipeline(
        Decimal("12.48"),
        stages=(RoundingStage.MARKET_QUOTATION, RoundingStage.FINAL_INVOICE),
    )
    p_inv_then_tick = schedule.apply_pipeline(
        Decimal("12.48"),
        stages=(RoundingStage.FINAL_INVOICE, RoundingStage.MARKET_QUOTATION),
    )
    assert p_tick_then_inv.output_value == Decimal("13")
    assert p_inv_then_tick.output_value == Decimal("12.00")

    # Unconfigured stage passes through unchanged
    passthrough = schedule.round_stage(RoundingStage.FX_RATE, Decimal("1.123456"))
    assert passthrough.applied is False
    assert passthrough.output_value == Decimal("1.123456")
    assert passthrough.residual == Decimal(0)

    # Monetary helper for JPY (0 minor units) and USD (2 minor units)
    assert round_monetary(Decimal("1250.5"), minor_units=0, mode=RoundingMode.HALF_UP) == Decimal("1251")
    assert round_monetary(Decimal("10.005"), minor_units=2, mode=RoundingMode.HALF_EVEN) == Decimal("10.00")


def test_rejects_binary_floats_and_invalid_rules():
    with pytest.raises(TypeError, match="binary float"):
        round_decimal(10.05, decimal_places=2)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="binary float"):
        round_to_tick(Decimal("10.05"), 0.05)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="exactly one"):
        StageRoundingRule(RoundingStage.CASH_OBLIGATION, decimal_places=2, increment=Decimal("0.01"))
    with pytest.raises(ValueError, match="Duplicate"):
        RoundingSchedule(
            rules=(
                StageRoundingRule(RoundingStage.FX_RATE, decimal_places=4),
                StageRoundingRule(RoundingStage.FX_RATE, decimal_places=6),
            )
        )
