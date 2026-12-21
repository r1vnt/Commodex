"""Comprehensive unit tests for Section 10 — Digital, Binary, Touch & Parametric Payoffs."""

from __future__ import annotations

import importlib
from decimal import Decimal

import pytest

from commodex.instruments.payoffs.digital import (
    AssetDeliveryMode,
    AssetOrNothingPayoff,
    BinaryCallPayoff,
    BinaryPutPayoff,
    CashOrNothingPayoff,
    CompositeThresholdCondition,
    ConditionalAmountPayoff,
    DigitalPayoutSpec,
    DigitalSettlementTiming,
    DoubleNoTouchPayoff,
    DoubleTouchMode,
    DoubleTouchPayoff,
    EntitlementAssetOutcome,
    LogicalCombinator,
    MonitoringStyle,
    MultiAssetDigitalPayoff,
    NoTouchPayoff,
    OneTouchPayoff,
    PhysicalAssetOutcome,
    QuantityOrNothingPayoff,
    RangeDigitalPayoff,
    ThresholdCondition,
    ThresholdDirection,
    TriggerStatus,
    evaluate_cash_or_nothing,
    validate_digital_payoff,
)
from commodex.instruments.payoffs.enums import (
    BoundaryTreatment,
    EvaluationStatus,
    PayoffOutcomeType,
)

ALL_15_SUBMODULES = (
    "base",
    "cash_or_nothing",
    "asset_or_nothing",
    "quantity_or_nothing",
    "binary_call",
    "binary_put",
    "range_digital",
    "one_touch",
    "no_touch",
    "double_touch",
    "double_no_touch",
    "multi_asset",
    "conditional_amount",
    "threshold",
    "validation",
)


def test_all_16_digital_modules_importable() -> None:
    root = importlib.import_module("commodex.instruments.payoffs.digital")
    assert root is not None
    for name in ALL_15_SUBMODULES:
        mod = importlib.import_module(f"commodex.instruments.payoffs.digital.{name}")
        assert mod is not None


# ---------------------------------------------------------------------------
# 10.1 Cash-or-nothing, Binary Call/Put, Boundary Equality & Settlement Timing
# ---------------------------------------------------------------------------


def test_cash_or_nothing_binary_call_put_boundary_and_unconfirmed_trigger() -> None:
    # Exact boundary equality: S_T == K == 80
    strict_res = evaluate_cash_or_nothing(
        settlement_price=Decimal("80"),
        strike_price=Decimal("80"),
        payout_amount=Decimal("50000"),
        currency="USD",
        boundary=BoundaryTreatment.STRICT,
    )
    assert strict_res.status is EvaluationStatus.COMPLETE and strict_res.value == Decimal("0")

    incl_res = evaluate_cash_or_nothing(
        settlement_price=Decimal("80"),
        strike_price=Decimal("80"),
        payout_amount=Decimal("50000"),
        currency="USD",
        boundary=BoundaryTreatment.INCLUSIVE,
    )
    assert incl_res.status is EvaluationStatus.COMPLETE and incl_res.value == Decimal("50000")

    # BinaryCall with variable payout & missing trigger -> UNRESOLVED (never automatically false!)
    bcall = BinaryCallPayoff(
        payoff_id="bcall-var",
        reference_price_key="brent",
        strike_price=Decimal("80"),
        payout_reference="bonus_usd",
        currency="USD",
        boundary=BoundaryTreatment.STRICT,
    )
    unres = bcall.evaluate({})
    assert unres.status is EvaluationStatus.UNRESOLVED
    assert unres.value is None
    assert "brent" in unres.unresolved_requirements
    assert bcall.evaluate({"brent": Decimal("85"), "bonus_usd": Decimal("25000")}).value == Decimal("25000")

    # BinaryPut with CONTINGENT settlement timing
    bput = BinaryPutPayoff(
        payoff_id="bput-cont",
        reference_price_key="ng",
        strike_price=Decimal("3.00"),
        payout_amount=Decimal("10000"),
        currency="USD",
        settlement_timing=DigitalSettlementTiming.CONTINGENT,
        contingent_confirmation_key="disruption_confirmed",
    )
    assert bput.evaluate({"ng": Decimal("2.50")}).status is EvaluationStatus.UNRESOLVED
    assert bput.evaluate({"ng": Decimal("2.50"), "disruption_confirmed": False}).value == Decimal("0")
    assert bput.evaluate({"ng": Decimal("2.50"), "disruption_confirmed": True}).value == Decimal("10000")


# ---------------------------------------------------------------------------
# 10.2 Asset-or-Nothing (Cash vs Physical vs Entitlement) & Quantity-or-Nothing
# ---------------------------------------------------------------------------


def test_asset_or_nothing_and_quantity_or_nothing_delivery_modes() -> None:
    cond = ThresholdCondition(observable_key="S", level=Decimal("80"), direction=ThresholdDirection.ABOVE)

    # Cash-equivalent: Q * S_T * 1_{S_T > K} = 1000 * 92 = 92,000 USD
    aon_cash = AssetOrNothingPayoff(
        payoff_id="aon-cash",
        currency="USD",
        condition=cond,
        quantity=Decimal("1000"),
        delivery_mode=AssetDeliveryMode.CASH_EQUIVALENT,
    )
    assert aon_cash.evaluate({"S": Decimal("92")}).value == Decimal("92000")
    assert aon_cash.evaluate({"S": Decimal("75")}).value == Decimal("0")

    # Physical delivery: value=None, outcome_type=QUANTITY, typed PhysicalAssetOutcome!
    aon_phys = AssetOrNothingPayoff(
        payoff_id="aon-phys",
        currency="USD",
        condition=cond,
        quantity=Decimal("1000"),
        quantity_unit="bbl",
        delivery_mode=AssetDeliveryMode.PHYSICAL_DELIVERY,
        asset_reference="WTI_CUSHING",
    )
    phys_res = aon_phys.evaluate({"S": Decimal("92")})
    assert phys_res.outcome_type is PayoffOutcomeType.QUANTITY
    assert phys_res.value is None
    assert phys_res.quantity == Decimal("1000")
    phys_out = aon_phys.evaluate_delivery_outcome({"S": Decimal("92")})
    assert isinstance(phys_out, PhysicalAssetOutcome) and phys_out.triggered and phys_out.quantity == Decimal("1000")

    # Entitlement delivery (e.g. EUAs / renewable certificates)
    aon_ent = AssetOrNothingPayoff(
        payoff_id="aon-eua",
        currency="EUR",
        condition=cond,
        quantity=Decimal("500"),
        quantity_unit="EUA",
        delivery_mode=AssetDeliveryMode.ENTITLEMENT_DELIVERY,
        asset_reference="EU_ETS_ALLOWANCE",
    )
    ent_res = aon_ent.evaluate({"S": Decimal("92")})
    assert ent_res.outcome_type is PayoffOutcomeType.ENTITLEMENT
    assert ent_res.value is None
    assert ent_res.quantity == Decimal("500")
    assert isinstance(aon_ent.evaluate_delivery_outcome({"S": Decimal("92")}), EntitlementAssetOutcome)

    # Quantity-or-nothing
    qon = QuantityOrNothingPayoff(
        payoff_id="qon-gas",
        currency="EUR",
        condition=cond,
        commodity_reference="TTF_GAS",
        quantity_reference="bonus_mwh",
        quantity_unit="MWh",
    )
    assert qon.evaluate({}).status is EvaluationStatus.UNRESOLVED
    q_res = qon.evaluate({"S": Decimal("92"), "bonus_mwh": Decimal("250")})
    assert q_res.outcome_type is PayoffOutcomeType.QUANTITY and q_res.value is None and q_res.quantity == Decimal("250")


# ---------------------------------------------------------------------------
# 10.3 Range Digital & 10.4 Touch / No-Touch / Double-Touch / Double-No-Touch
# ---------------------------------------------------------------------------


def test_range_digital_and_touch_no_touch_double_barriers() -> None:
    # Range digital: [70, 90] inclusive on lower, strict on upper
    rng = RangeDigitalPayoff(
        payoff_id="rng-1",
        reference_price_key="S",
        lower_bound=Decimal("70"),
        upper_bound=Decimal("90"),
        lower_boundary=BoundaryTreatment.INCLUSIVE,
        upper_boundary=BoundaryTreatment.STRICT,
        payout_amount=Decimal("10000"),
        currency="USD",
    )
    assert rng.evaluate({"S": Decimal("70")}).value == Decimal("10000")
    assert rng.evaluate({"S": Decimal("90")}).value == Decimal("0")
    assert rng.evaluate({"S": Decimal("80")}).value == Decimal("10000")

    # One-Touch: open window without hit -> UNRESOLVED; hit even while open -> COMPLETE (pays immediately!)
    ot = OneTouchPayoff(
        payoff_id="ot-1",
        path_key="prices",
        barrier_level=Decimal("100"),
        direction=ThresholdDirection.ABOVE,
        monitoring=MonitoringStyle.DISCRETE,
        payout=DigitalPayoutSpec(amount=Decimal("20000")),
        currency="USD",
    )
    assert ot.evaluate({"prices": [Decimal("85"), Decimal("92")], "monitoring_complete": False}).status is EvaluationStatus.UNRESOLVED
    assert ot.evaluate({"prices": [Decimal("85"), Decimal("101")], "monitoring_complete": False}).value == Decimal("20000")
    assert ot.evaluate({"prices": [Decimal("85"), Decimal("92")], "monitoring_complete": True}).value == Decimal("0")

    # No-Touch: hit while open -> immediate knock-out (0)! No hit while open -> UNRESOLVED! No hit complete -> pays!
    nt = NoTouchPayoff(
        payoff_id="nt-1",
        path_key="prices",
        barrier_level=Decimal("100"),
        breach_direction=ThresholdDirection.ABOVE,
        monitoring=MonitoringStyle.CONTINUOUS,
        payout=DigitalPayoutSpec(amount=Decimal("15000")),
        currency="USD",
    )
    assert nt.evaluate({"prices": [Decimal("85"), Decimal("102")], "monitoring_complete": False}).value == Decimal("0")
    assert nt.evaluate({"prices": [Decimal("85"), Decimal("95")], "monitoring_complete": False}).status is EvaluationStatus.UNRESOLVED
    assert nt.evaluate({"prices": [Decimal("85"), Decimal("95")], "monitoring_complete": True}).value == Decimal("15000")

    # Double-Touch (BOTH mode)
    dt_both = DoubleTouchPayoff(
        payoff_id="dt-both",
        path_key="prices",
        lower_barrier=Decimal("70"),
        upper_barrier=Decimal("100"),
        touch_mode=DoubleTouchMode.BOTH,
        payout=DigitalPayoutSpec(amount=Decimal("30000")),
        currency="USD",
    )
    assert dt_both.evaluate({"prices": [Decimal("68"), Decimal("95")], "monitoring_complete": True}).value == Decimal("0")
    assert dt_both.evaluate({"prices": [Decimal("68"), Decimal("101")], "monitoring_complete": False}).value == Decimal("30000")

    # Double-No-Touch
    dnt = DoubleNoTouchPayoff(
        payoff_id="dnt-1",
        path_key="prices",
        lower_barrier=Decimal("70"),
        upper_barrier=Decimal("100"),
        payout=DigitalPayoutSpec(amount=Decimal("12000")),
        currency="EUR",
    )
    assert dnt.evaluate({"prices": [Decimal("80"), Decimal("88")], "monitoring_complete": True}).value == Decimal("12000")
    assert dnt.evaluate({"prices": [Decimal("80"), Decimal("69")], "monitoring_complete": False}).value == Decimal("0")
    assert dnt.evaluate({"prices": [Decimal("80"), Decimal("88")], "monitoring_complete": False}).status is EvaluationStatus.UNRESOLVED


# ---------------------------------------------------------------------------
# 10.4 Multi-Asset Kleene 3-Valued Logic, Parametric Protection & Validation
# ---------------------------------------------------------------------------


def test_multi_asset_kleene_logic_conditional_amount_and_validation() -> None:
    # Weather + Power parametric dual-trigger: wind_speed < 4 m/s AND power_price > 120 EUR/MWh
    dual = MultiAssetDigitalPayoff(
        payoff_id="wind-price-parametric",
        currency="EUR",
        trigger=CompositeThresholdCondition(
            combinator=LogicalCombinator.AND,
            conditions=(
                ThresholdCondition(observable_key="wind_ms", level=Decimal("4"), direction=ThresholdDirection.BELOW),
                ThresholdCondition(observable_key="power_eur", level=Decimal("120"), direction=ThresholdDirection.ABOVE),
            ),
        ),
        payout=DigitalPayoutSpec(amount=Decimal("100000")),
    )
    # True AND missing -> UNRESOLVED (never false!)
    assert dual.evaluate({"wind_ms": Decimal("3")}).status is EvaluationStatus.UNRESOLVED
    # False AND missing -> short-circuits cleanly to NOT_TRIGGERED (0)
    assert dual.evaluate({"wind_ms": Decimal("8")}).value == Decimal("0")
    # Both triggered -> 100,000 EUR
    assert dual.evaluate({"wind_ms": Decimal("2.5"), "power_eur": Decimal("150")}).value == Decimal("100000")

    # Parametric ConditionalAmountPayoff (drought rainfall protection: triggers when rain < 50mm, pays 5000 * (50 - rain) capped at 150000)
    drought = ConditionalAmountPayoff(
        payoff_id="drought-protection",
        currency="USD",
        trigger=ThresholdCondition(observable_key="rainfall_mm", level=Decimal("50"), direction=ThresholdDirection.BELOW),
        base_amount=Decimal("10000"),
        variable_metric_key="rainfall_mm",
        variable_baseline=Decimal("50"),
        variable_rate=Decimal("-5000"),  # negative rate -> increases payout as rainfall drops below 50mm
        min_payout=Decimal("0"),
        max_payout=Decimal("150000"),
    )
    # rainfall = 30mm -> 10000 + (-5000)*(30 - 50) = 110,000 USD
    assert drought.evaluate({"rainfall_mm": Decimal("30")}).value == Decimal("110000")
    # rainfall = 10mm -> 10000 + 200000 = 210000 -> capped at 150,000 USD
    assert drought.evaluate({"rainfall_mm": Decimal("10")}).value == Decimal("150000")
    # rainfall = 60mm -> not triggered -> 0
    assert drought.evaluate({"rainfall_mm": Decimal("60")}).value == Decimal("0")

    # Validation check
    assert validate_digital_payoff(dual, raise_on_error=True).is_valid
    assert validate_digital_payoff(drought, raise_on_error=True).is_valid
