"""Unit tests for Section 27 — Insurance and Parametric Payoffs (payoffs/insurance/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.weather import (
    TemperatureMethodology,
    TemperatureUnit,
    create_mean_temperature,
    create_rainfall_observation,
)
from commodex.instruments.payoffs.context import PayoffContext
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus
from commodex.instruments.payoffs.insurance import (
    AggregateLimitPayoff,
    CoverageLayerSpec,
    CropRevenueProtectionPayoff,
    CropYieldProtectionPayoff,
    DeductibleKind,
    DeductiblePayoff,
    DeductibleSpec,
    ExternalClaimEligibility,
    IndemnityPayoff,
    InsuranceProductionShortfallPayoff,
    InterruptionPayoff,
    LayeredCoveragePayoff,
    ParametricPayoutMode,
    ParametricPayoff,
    ParametricStepTier,
    ParametricTriggerDirection,
    PayoutLimitPayoff,
    PayoutLimitSpec,
    RainfallProtectionPayoff,
    TemperatureProtectionPayoff,
    validate_insurance_payoff,
)
from commodex.instruments.payoffs.weather import TemperatureIndexKind

UTC = timezone.utc


def _ctx(values: dict[str, object]) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=datetime(2026, 12, 1, 12, 0, tzinfo=UTC),
        knowledge_time=datetime(2026, 12, 1, 12, 0, tzinfo=UTC),
        hypothetical_observations=values,
    )


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.insurance",
        "commodex.instruments.payoffs.insurance.base",
        "commodex.instruments.payoffs.insurance.parametric",
        "commodex.instruments.payoffs.insurance.indemnity",
        "commodex.instruments.payoffs.insurance.crop_yield",
        "commodex.instruments.payoffs.insurance.crop_revenue",
        "commodex.instruments.payoffs.insurance.production_shortfall",
        "commodex.instruments.payoffs.insurance.rainfall_protection",
        "commodex.instruments.payoffs.insurance.temperature_protection",
        "commodex.instruments.payoffs.insurance.interruption",
        "commodex.instruments.payoffs.insurance.deductible",
        "commodex.instruments.payoffs.insurance.payout_limit",
        "commodex.instruments.payoffs.insurance.aggregate_limit",
        "commodex.instruments.payoffs.insurance.layered",
        "commodex.instruments.payoffs.insurance.validation",
    ],
)
def test_all_15_insurance_modules_importable(module_name: str) -> None:
    assert importlib.import_module(module_name) is not None


def test_indemnity_deductibles_limits_layers_aggregate_limit_and_external_eligibility() -> None:
    # Indemnity: Pi = min(L_max, max(L - D, 0)) with external claim eligibility guard
    ind = IndemnityPayoff(
        payoff_id="ins.ind.cargo",
        currency="USD",
        recognised_loss_key="LOSS",
        deductible=DeductibleSpec(kind=DeductibleKind.STRAIGHT, amount=Decimal("100000")),
        payout_limit=Decimal("500000"),
        claim_eligibility_key="ELIG",
    )
    assert ind.evaluate(_ctx({"LOSS": Decimal("400000"), "ELIG": ExternalClaimEligibility.PENDING})).status is EvaluationStatus.UNRESOLVED
    assert ind.evaluate(_ctx({"LOSS": Decimal("400000"), "ELIG": ExternalClaimEligibility.INELIGIBLE})).value == Decimal("0")
    assert ind.evaluate(_ctx({"LOSS": Decimal("400000"), "ELIG": ExternalClaimEligibility.ELIGIBLE})).value == Decimal("300000")
    assert ind.evaluate(_ctx({"LOSS": Decimal("900000"), "ELIG": ExternalClaimEligibility.ELIGIBLE})).value == Decimal("500000")
    assert validate_insurance_payoff(ind).is_valid

    # Franchise deductible (if L > D, full L paid; if L <= D, 0 paid) + PayoutLimitPayoff wrapper
    ded_fran = DeductiblePayoff(
        payoff_id="ins.ded.fran",
        currency="USD",
        loss_key="LOSS",
        deductible=DeductibleSpec(kind=DeductibleKind.FRANCHISE, amount=Decimal("50000")),
    )
    assert ded_fran.evaluate(_ctx({"LOSS": Decimal("50000")})).value == Decimal("0")
    assert ded_fran.evaluate(_ctx({"LOSS": Decimal("80000")})).value == Decimal("80000")

    capped = PayoutLimitPayoff(
        payoff_id="ins.cap",
        currency="USD",
        underlying_payoff=ded_fran,
        limit_spec=PayoutLimitSpec(per_occurrence_limit=Decimal("100000"), sublimit=Decimal("60000")),
    )
    assert capped.evaluate(_ctx({"LOSS": Decimal("80000")})).value == Decimal("60000")

    # Multi-period AggregateLimitPayoff with shared aggregate deductible (100k) and aggregate limit (400k)
    # Period losses: P1=150k (100k erodes agg ded -> 50k paid), P2=250k (250k paid), P3=200k (capped by remaining 100k limit)
    # Total paid = 50k + 250k + 100k = 400k
    agg = AggregateLimitPayoff(
        payoff_id="ins.agg.annual",
        currency="USD",
        aggregate_limit=Decimal("400000"),
        aggregate_deductible=Decimal("100000"),
        period_payoffs=(
            IndemnityPayoff(payoff_id="ins.p1", currency="USD", recognised_loss_key="L1"),
            IndemnityPayoff(payoff_id="ins.p2", currency="USD", recognised_loss_key="L2"),
            IndemnityPayoff(payoff_id="ins.p3", currency="USD", recognised_loss_key="L3"),
        ),
    )
    r_agg = agg.evaluate(_ctx({"L1": Decimal("150000"), "L2": Decimal("250000"), "L3": Decimal("200000")}))
    assert r_agg.value == Decimal("400000")
    assert "remaining_aggregate_limit=0" in r_agg.diagnostics

    # Layered coverage tower:
    # Primary: 1M xs 250k (100% share)
    # Excess:  2M xs 1.25M (50% participation share)
    # Loss = 2,250,000 => Primary = 1,000,000; Excess = 0.50 * min(2M, 2.25M - 1.25M) = 500,000 => Total = 1,500,000
    tower = LayeredCoveragePayoff(
        payoff_id="ins.tower",
        currency="USD",
        loss_key="LOSS",
        layers=(
            CoverageLayerSpec(layer_id="primary", attachment_point=Decimal("250000"), layer_limit=Decimal("1000000")),
            CoverageLayerSpec(
                layer_id="excess",
                attachment_point=Decimal("1250000"),
                layer_limit=Decimal("2000000"),
                participation_share=Decimal("0.50"),
            ),
        ),
    )
    t_res = tower.evaluate(_ctx({"LOSS": Decimal("2250000")}))
    assert t_res.value == Decimal("1500000.00")
    assert len(t_res.component_results) == 2


def test_parametric_binary_graduated_stepped_and_multi_period() -> None:
    # Binary parametric: Pi = C * 1_{X >= 50}
    par_bin = ParametricPayoff(
        payoff_id="ins.par.bin",
        currency="USD",
        index_key="WIND_GUST",
        payout_mode=ParametricPayoutMode.BINARY,
        trigger_direction=ParametricTriggerDirection.AT_OR_ABOVE,
        trigger_level=Decimal("50"),
        payout_amount=Decimal("500000"),
    )
    assert par_bin.evaluate(_ctx({"WIND_GUST": Decimal("50")})).value == Decimal("500000")
    assert par_bin.evaluate(_ctx({"WIND_GUST": Decimal("49.9")})).value == Decimal("0")

    # Graduated linear downward ramp: trigger 100, exhaustion 60, max payout 200,000
    # X = 80 => (100 - 80) / (100 - 60) = 0.50 => 100,000 USD
    par_grad = ParametricPayoff(
        payoff_id="ins.par.grad",
        currency="USD",
        index_key="RIVER_FLOW",
        payout_mode=ParametricPayoutMode.GRADUATED_LINEAR,
        trigger_direction=ParametricTriggerDirection.BELOW,
        trigger_level=Decimal("100"),
        exhaustion_level=Decimal("60"),
        payout_amount=Decimal("200000"),
    )
    assert par_grad.evaluate(_ctx({"RIVER_FLOW": Decimal("80")})).value == Decimal("100000")
    assert par_grad.evaluate(_ctx({"RIVER_FLOW": Decimal("40")})).value == Decimal("200000")

    # Stepped tiers across 2 periods with aggregate limit 350,000
    par_step = ParametricPayoff(
        payoff_id="ins.par.step",
        currency="USD",
        period_index_keys=("X1", "X2"),
        payout_mode=ParametricPayoutMode.STEPPED_TIERS,
        trigger_direction=ParametricTriggerDirection.AT_OR_ABOVE,
        step_tiers=(
            ParametricStepTier(threshold=Decimal("10"), payout_amount=Decimal("100000")),
            ParametricStepTier(threshold=Decimal("20"), payout_amount=Decimal("250000")),
        ),
        aggregate_limit=Decimal("350000"),
    )
    # X1=22 -> 250k; X2=25 -> 250k => sum 500k capped at 350k aggregate limit
    assert par_step.evaluate(_ctx({"X1": Decimal("22"), "X2": Decimal("25")})).value == Decimal("350000")


def test_crop_yield_crop_revenue_production_shortfall_weather_and_interruption() -> None:
    # Crop yield: 1000 acres, expected 200 bu/acre, 75% coverage => guarantee 150 bu/acre; actual 120 bu/acre
    # Shortfall = 30 bu/acre * 1000 acres * 5 USD/bu = 150,000 USD
    cy = CropYieldProtectionPayoff(
        payoff_id="ins.crop.yield",
        currency="USD",
        actual_yield_key="Y_ACT",
        expected_yield=Decimal("200"),
        coverage_level=Decimal("0.75"),
        insured_area=Decimal("1000"),
        insured_price_per_unit=Decimal("5"),
    )
    assert cy.evaluate(_ctx({"Y_ACT": Decimal("120")})).value == Decimal("150000.00")

    # Crop revenue with Harvest Price Option (RP) vs Harvest Price Exclusion (RP-HPE):
    # Area=100, expected=200, coverage=0.80, projected=5.00, harvest=6.00, actual_yield=140
    # Actual rev = 100 * 140 * 6 = 84,000
    # RP (with HPO): P_guar = max(5, 6) = 6 => R_guar = 100*0.8*200*6 = 96,000 => payout = 12,000
    # RP-HPE:        P_guar = 5           => R_guar = 100*0.8*200*5 = 80,000 => payout = 0
    rp = CropRevenueProtectionPayoff(
        payoff_id="ins.crop.rp",
        currency="USD",
        actual_yield_key="Y_ACT",
        harvest_price_key="P_HARV",
        expected_yield=Decimal("200"),
        projected_price=Decimal("5"),
        coverage_level=Decimal("0.80"),
        insured_area=Decimal("100"),
        include_harvest_price_option=True,
    )
    rp_hpe = CropRevenueProtectionPayoff(
        payoff_id="ins.crop.rphpe",
        currency="USD",
        actual_yield_key="Y_ACT",
        harvest_price_key="P_HARV",
        expected_yield=Decimal("200"),
        projected_price=Decimal("5"),
        coverage_level=Decimal("0.80"),
        insured_area=Decimal("100"),
        include_harvest_price_option=False,
    )
    assert rp.evaluate(_ctx({"Y_ACT": Decimal("140"), "P_HARV": Decimal("6")})).value == Decimal("12000.00")
    assert rp_hpe.evaluate(_ctx({"Y_ACT": Decimal("140"), "P_HARV": Decimal("6")})).value == Decimal("0")

    # Production shortfall protection: expected 10,000 MWh * 90% = 9,000 MWh; actual 7,500 MWh => 1,500 * 60 = 90,000 - 10,000 ded = 80,000
    ps = InsuranceProductionShortfallPayoff(
        payoff_id="ins.prod",
        currency="EUR",
        actual_production_key="GEN",
        expected_production=Decimal("10000"),
        coverage_level=Decimal("0.90"),
        insured_unit_value=Decimal("60"),
        deductible=DeductibleSpec(kind=DeductibleKind.STRAIGHT, amount=Decimal("10000")),
    )
    assert ps.evaluate(_ctx({"GEN": Decimal("7500")})).value == Decimal("80000.00")

    # Parametric rainfall protection (drought deficit): 15+15=30 mm; trigger 50 mm, exhaustion 10 mm, max 100k => 50% = 50,000
    r1 = create_rainfall_observation("R1", station_reference="AG1", value=Decimal("15"), unit="mm", observation_date=date(2026, 6, 1))
    r2 = create_rainfall_observation("R2", station_reference="AG1", value=Decimal("15"), unit="mm", observation_date=date(2026, 6, 2))
    rain_prot = RainfallProtectionPayoff(
        payoff_id="ins.rain",
        currency="USD",
        observations_key="RAIN",
        payout_amount=Decimal("100000"),
        trigger_level=Decimal("50"),
        exhaustion_level=Decimal("10"),
        payout_mode=ParametricPayoutMode.GRADUATED_LINEAR,
        trigger_direction=ParametricTriggerDirection.BELOW,
    )
    assert rain_prot.evaluate(_ctx({"RAIN": (r1, r2)})).value == Decimal("50000")

    # Parametric temperature protection (heatwave CDD base 25C): temps 30C (5) + 35C (10) = 15 CDD
    # Trigger 10, exhaustion 20, max payout 80,000 => 50% = 40,000
    t1 = create_mean_temperature("T1", station_reference="TX1", value=Decimal("30"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 7, 1))
    t2 = create_mean_temperature("T2", station_reference="TX1", value=Decimal("35"), unit=TemperatureUnit.CELSIUS, observation_date=date(2026, 7, 2))
    temp_prot = TemperatureProtectionPayoff(
        payoff_id="ins.temp.heat",
        currency="USD",
        observations_key="TEMPS",
        index_kind=TemperatureIndexKind.CDD,
        temperature_unit=TemperatureUnit.CELSIUS,
        base_temperature=Decimal("25"),
        methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
        payout_amount=Decimal("80000"),
        trigger_level=Decimal("10"),
        exhaustion_level=Decimal("20"),
    )
    assert temp_prot.evaluate(_ctx({"TEMPS": (t1, t2)})).value == Decimal("40000")

    # Operational interruption: 10-day refinery outage, 3-day waiting period => 7 covered days * 50,000/day * (1 - 20% residual) = 280,000
    bi = InterruptionPayoff(
        payoff_id="ins.bi.refinery",
        currency="USD",
        outage_duration_key="OUTAGE_DAYS",
        indemnity_rate_per_period=Decimal("50000"),
        waiting_period=Decimal("3"),
        residual_output_fraction=Decimal("0.20"),
    )
    assert bi.evaluate(_ctx({"OUTAGE_DAYS": Decimal("10")})).value == Decimal("280000.00")
    assert validate_insurance_payoff(bi).is_valid
