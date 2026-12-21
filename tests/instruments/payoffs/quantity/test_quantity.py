"""Unit tests for Section 19 — Quantity Payoffs and Optionality (payoffs/quantity/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.payoffs.conditional import ThresholdRuleCondition
from commodex.instruments.payoffs.context import ExerciseDecision
from commodex.instruments.payoffs.digital.threshold import ThresholdCondition, ThresholdDirection
from commodex.instruments.payoffs.enums import BoundaryTreatment, EvaluationStatus, PayoffOutcomeType
from commodex.instruments.payoffs.expressions.arithmetic import Multiply
from commodex.instruments.payoffs.expressions.constants import Constant
from commodex.instruments.payoffs.expressions.variables import ObservableValue
from commodex.instruments.payoffs.quantity import (
    ConditionalQuantityPayoff,
    CumulativeQuantityPayoff,
    DeficiencyPaymentBasis,
    DeficiencyPaymentSpec,
    DeficiencyQuantityPayoff,
    ExcessQuantityPayoff,
    FixedQuantityPayoff,
    MaximumQuantityPayoff,
    MeteredQuantityPayoff,
    MinimumQuantityPayoff,
    NominatedQuantityPayoff,
    ProductionLinkedQuantityPayoff,
    ProfileBlockSpec,
    ProfiledQuantityPayoff,
    QuantityOptionPayoff,
    QuantityTierBand,
    RateBasedQuantityPayoff,
    TierAllocationMode,
    TieredQuantityPayoff,
    ToleranceQuantityPayoff,
    ToleranceStatus,
    VariableQuantityPayoff,
    compute_deficiency_quantity,
    compute_excess_quantity,
    compute_rate_quantity,
    compute_tolerance_band,
    evaluate_quantity_tolerance,
    validate_quantity_payoff,
)
from commodex.instruments.payoffs.types import PayoffState

UTC = timezone.utc


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.quantity",
        "commodex.instruments.payoffs.quantity.base",
        "commodex.instruments.payoffs.quantity.fixed",
        "commodex.instruments.payoffs.quantity.rate_based",
        "commodex.instruments.payoffs.quantity.profiled",
        "commodex.instruments.payoffs.quantity.variable",
        "commodex.instruments.payoffs.quantity.nominated",
        "commodex.instruments.payoffs.quantity.metered",
        "commodex.instruments.payoffs.quantity.production_linked",
        "commodex.instruments.payoffs.quantity.minimum",
        "commodex.instruments.payoffs.quantity.maximum",
        "commodex.instruments.payoffs.quantity.tolerance",
        "commodex.instruments.payoffs.quantity.tiered",
        "commodex.instruments.payoffs.quantity.cumulative",
        "commodex.instruments.payoffs.quantity.deficiency",
        "commodex.instruments.payoffs.quantity.excess",
        "commodex.instruments.payoffs.quantity.quantity_option",
        "commodex.instruments.payoffs.quantity.conditional_quantity",
        "commodex.instruments.payoffs.quantity.validation",
    ],
)
def test_all_19_quantity_modules_importable(module_name: str) -> None:
    assert importlib.import_module(module_name) is not None


def test_fixed_rate_profiled_variable_nominated_metered_and_production_quantities() -> None:
    # Fixed quantity: 5 lots * 1000 bbl = 5000 bbl (pure QUANTITY outcome, value=None)
    fq = FixedQuantityPayoff(payoff_id="q.fixed", fixed_quantity=Decimal("1000"), contract_multiplier=Decimal("5"), quantity_unit="bbl")
    res_f = fq.evaluate({})
    assert res_f.status is EvaluationStatus.COMPLETE
    assert res_f.outcome_type is PayoffOutcomeType.QUANTITY
    assert res_f.value is None and res_f.quantity == Decimal("5000") and res_f.unit == "bbl"

    # Rate-based: 10 MW * 24 hours = 240 MWh using Core Units dimensional algebra
    rq = RateBasedQuantityPayoff(
        payoff_id="q.power", quantity_unit="MWh", rate_unit="MW", duration_unit="hour", delivery_rate=Decimal("10"), duration=Decimal("24")
    )
    assert rq.evaluate({}).quantity == Decimal("240")
    assert compute_rate_quantity(Decimal("10"), "MW", Decimal("24"), "hour", "MWh") == Decimal("240")

    # Profiled shaped power: peak 12h @ 20 MW (240 MWh) + off-peak 12h @ 10 MW (120 MWh) = 360 MWh
    pq = ProfiledQuantityPayoff(
        payoff_id="q.profile",
        quantity_unit="MWh",
        blocks=(
            ProfileBlockSpec(block_id="peak", rate=Decimal("20"), rate_unit="MW", duration=Decimal("12"), duration_unit="hour"),
            ProfileBlockSpec(block_id="offpeak", rate_key="OFFPEAK_MW", rate_unit="MW", duration=Decimal("12"), duration_unit="hour"),
        ),
    )
    assert pq.evaluate({}).status is EvaluationStatus.PARTIAL
    res_p = pq.evaluate({"OFFPEAK_MW": Decimal("10")})
    assert res_p.quantity == Decimal("360") and len(res_p.component_results) == 2

    # Variable expression-driven quantity with clamp
    vq = VariableQuantityPayoff(
        payoff_id="q.var",
        quantity_unit="MMBtu",
        quantity_expression=Multiply(ObservableValue("HEAT_FACTOR"), Constant(Decimal("100"))),
        min_quantity=Decimal("500"),
        max_quantity=Decimal("1500"),
    )
    assert vq.evaluate({"HEAT_FACTOR": Decimal("20")}).quantity == Decimal("1500")  # Clamped from 2000

    # Nominated quantity requiring confirmation
    nq = NominatedQuantityPayoff(
        payoff_id="q.nom",
        quantity_unit="MWh",
        nominated_quantity_key="NOM",
        confirmed_quantity_key="CONF",
        require_confirmation=True,
        min_nomination=Decimal("100"),
        max_nomination=Decimal("500"),
    )
    assert nq.evaluate({"NOM": Decimal("300")}).status is EvaluationStatus.PARTIAL
    assert nq.evaluate({"NOM": Decimal("300"), "CONF": Decimal("280")}).quantity == Decimal("280")
    with pytest.raises(ValueError, match="exceeds max_nomination"):
        nq.evaluate({"NOM": Decimal("600"), "CONF": Decimal("600")})

    # Metered path with 2% line loss (factor 0.98)
    mq = MeteredQuantityPayoff(
        payoff_id="q.meter", quantity_unit="MWh", metered_path_key="GEN_INTERVALS", expected_intervals=3, adjustment_factor=Decimal("0.98")
    )
    assert mq.evaluate({"GEN_INTERVALS": [Decimal("100"), Decimal("200")]}).status is EvaluationStatus.PARTIAL
    assert mq.evaluate({"GEN_INTERVALS": [Decimal("100"), Decimal("200"), Decimal("200")]}).quantity == Decimal("490.00")

    # Production-linked pay-as-produced PPA with deemed curtailment: 60% of (800 + 200) = 600 MWh
    plq = ProductionLinkedQuantityPayoff(
        payoff_id="q.ppa",
        quantity_unit="MWh",
        production_key="WIND_GEN",
        curtailment_key="CURTAILED",
        include_curtailment_as_deemed=True,
        offtake_share=Decimal("0.60"),
    )
    assert plq.evaluate({"WIND_GEN": Decimal("800"), "CURTAILED": Decimal("200")}).quantity == Decimal("600.00")


def test_min_max_tolerance_tiered_and_cumulative_quantities() -> None:
    obs = VariableQuantityPayoff(payoff_id="q.obs", quantity_unit="bbl", quantity_key="DELIVERED")

    # Minimum floor & Maximum cap
    assert MinimumQuantityPayoff(payoff_id="q.min", quantity_unit="bbl", inner_quantity=obs, minimum_quantity=Decimal("1000")).evaluate({"DELIVERED": Decimal("800")}).quantity == Decimal("1000")
    assert MaximumQuantityPayoff(payoff_id="q.max", quantity_unit="bbl", inner_quantity=obs, maximum_quantity=Decimal("1200")).evaluate({"DELIVERED": Decimal("1500")}).quantity == Decimal("1200")

    # Symmetric tolerance tau = 10% around Q0 = 10,000 => [9,000, 11,000]
    band = compute_tolerance_band(Decimal("10000"), Decimal("0.10"), unit="bbl")
    assert band.min_quantity == Decimal("9000.00")
    assert band.max_quantity == Decimal("11000.00")
    chk_low = evaluate_quantity_tolerance(Decimal("8500"), band)
    assert chk_low.status is ToleranceStatus.BELOW_MINIMUM and chk_low.deficiency_quantity == Decimal("500.00")
    chk_hi = evaluate_quantity_tolerance(Decimal("11300"), band)
    assert chk_hi.status is ToleranceStatus.ABOVE_MAXIMUM and chk_hi.excess_quantity == Decimal("300.00")

    tol_p = ToleranceQuantityPayoff(
        payoff_id="q.tol", quantity_unit="bbl", inner_quantity=obs, base_quantity=Decimal("10000"), tolerance=Decimal("0.10")
    )
    assert tol_p.evaluate({"DELIVERED": Decimal("11300")}).quantity == Decimal("11000.00")  # Capped at max tolerance

    # Tiered quantity (marginal progressive): 0..1000 @ 50, 1000..2000 @ 45, >2000 @ 40; Q=2500 => 50k + 45k + 20k = 115,000
    tiered = TieredQuantityPayoff(
        payoff_id="q.tiered",
        quantity_unit="MWh",
        currency="EUR",
        inner_quantity=VariableQuantityPayoff(payoff_id="q.t_in", quantity_unit="MWh", quantity_key="VOL"),
        tiers=(
            QuantityTierBand(tier_id="T1", lower_bound=Decimal("0"), upper_bound=Decimal("1000"), unit_rate=Decimal("50")),
            QuantityTierBand(tier_id="T2", lower_bound=Decimal("1000"), upper_bound=Decimal("2000"), unit_rate=Decimal("45")),
            QuantityTierBand(tier_id="T3", lower_bound=Decimal("2000"), upper_bound=None, unit_rate=Decimal("40")),
        ),
        allocation_mode=TierAllocationMode.MARGINAL,
    )
    assert validate_quantity_payoff(tiered, raise_on_error=True).is_valid
    tout = tiered.evaluate_tiers({"VOL": Decimal("2500")})
    assert tout is not None and tout.total_amount == Decimal("115000")

    # Cumulative quantity combining prior PayoffState (7,000) + current period (2,500) = 9,500 vs annual min 10,000 / max 12,000
    now = datetime(2026, 9, 1, 12, 0, tzinfo=UTC)
    st = PayoffState(state_id="ST-CUM", as_of=now, cumulative_quantity=Decimal("7000"))
    cum = CumulativeQuantityPayoff(
        payoff_id="q.cum",
        quantity_unit="MWh",
        period_quantity=VariableQuantityPayoff(payoff_id="q.p", quantity_unit="MWh", quantity_key="VOL"),
        min_cumulative=Decimal("10000"),
        max_cumulative=Decimal("12000"),
    )
    cst = cum.evaluate_cumulative_status({"VOL": Decimal("2500"), "contractual_state": st})
    assert cst is not None
    assert cst.new_cumulative == Decimal("9500")
    assert cst.remaining_to_minimum == Decimal("500")
    assert cst.remaining_headroom_to_maximum == Decimal("2500")
    assert cst.exceeds_maximum is False


def test_deficiency_excess_quantity_option_and_conditional_quantity() -> None:
    elig = VariableQuantityPayoff(payoff_id="q.elig", quantity_unit="MMBtu", quantity_key="TAKEN")

    # Pure deficiency quantity: max(8500 - 7000, 0) = 1500 MMBtu
    assert compute_deficiency_quantity(Decimal("7000"), Decimal("8500")) == Decimal("1500")
    def_pure = DeficiencyQuantityPayoff(payoff_id="q.def.pure", quantity_unit="MMBtu", eligible_quantity=elig, minimum_quantity=Decimal("8500"))
    res_dp = def_pure.evaluate({"TAKEN": Decimal("7000")})
    assert res_dp.outcome_type is PayoffOutcomeType.QUANTITY and res_dp.quantity == Decimal("1500") and res_dp.value is None

    # Deficiency with separately configured payment methodology (90% of contract price $10 => 1500 * 9 = 13,500 USD)
    def_pay = DeficiencyQuantityPayoff(
        payoff_id="q.def.pay",
        quantity_unit="MMBtu",
        eligible_quantity=elig,
        minimum_quantity=Decimal("8500"),
        payment_spec=DeficiencyPaymentSpec(
            basis=DeficiencyPaymentBasis.CONTRACT_PRICE_FRACTION,
            currency="USD",
            contract_price=Decimal("10"),
            price_fraction=Decimal("0.90"),
        ),
    )
    dout = def_pay.evaluate_deficiency({"TAKEN": Decimal("7000")})
    assert dout is not None and dout.deficiency_quantity == Decimal("1500") and dout.payment_amount == Decimal("13500.00")

    # Excess quantity: max(11200 - 10000, 0) = 1200 MMBtu
    assert compute_excess_quantity(Decimal("11200"), Decimal("10000")) == Decimal("1200")
    exc = ExcessQuantityPayoff(payoff_id="q.exc", quantity_unit="MMBtu", delivered_quantity=elig, maximum_quantity=Decimal("10000"))
    assert exc.evaluate({"TAKEN": Decimal("11200")}).quantity == Decimal("1200")

    # Quantity option (swing +/- 20% around 1000 => [800, 1200]): requires explicit election!
    qopt = QuantityOptionPayoff(
        payoff_id="q.swing", quantity_unit="MWh", base_quantity=Decimal("1000"), symmetric_tolerance=Decimal("0.20")
    )
    assert qopt.evaluate({}).status is EvaluationStatus.UNRESOLVED
    dec = ExerciseDecision(
        decision_id="SWING-1",
        exercised=True,
        decision_time=datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        exercise_quantity=Decimal("1150"),
        is_confirmed_realised=True,
    )
    assert qopt.evaluate({"exercise_decision": dec}).quantity == Decimal("1150")
    with pytest.raises(ValueError, match="outside contractual option bounds"):
        qopt.evaluate({"elected_quantity": Decimal("1300")})

    # Conditional quantity (accumulator double-up: 2000 bbl if WTI <= 75, else 1000 bbl)
    acc = ConditionalQuantityPayoff(
        payoff_id="q.accum",
        quantity_unit="bbl",
        condition=ThresholdRuleCondition(
            threshold=ThresholdCondition(
                observable_key="WTI", level=Decimal("75"), direction=ThresholdDirection.BELOW, boundary=BoundaryTreatment.INCLUSIVE
            )
        ),
        if_true_quantity=Decimal("2000"),
        if_false_quantity=Decimal("1000"),
    )
    assert acc.evaluate({}).status is EvaluationStatus.UNRESOLVED
    assert acc.evaluate({"WTI": Decimal("72")}).quantity == Decimal("2000")
    assert acc.evaluate({"WTI": Decimal("82")}).quantity == Decimal("1000")
