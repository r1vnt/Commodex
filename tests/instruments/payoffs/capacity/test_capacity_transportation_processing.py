"""Synthetic capacity payoff tests."""
from __future__ import annotations
import importlib
from datetime import datetime, timezone
from decimal import Decimal
import pytest
from commodex.instruments.payoffs.capacity import (
    AvailabilityPaymentPayoff,
    CapacityOptionPayoff,
    CapacityPerformancePenaltyPayoff,
    CapacityRateSpec,
    CapacityRateTimeBasis,
    CapacityReleasePayoff,
    CapacityShortfallPayoff,
    DeratedCapacityPayoff,
    FirmCapacityPayoff,
    InterruptibleCapacityPayoff,
    ReliabilityOptionPayoff,
    ReservationFeePayoff,
    UnusedCapacityPayoff,
    UtilisationFeePayoff,
    compute_reservation_fee,
    validate_capacity_payoff,
)
from commodex.instruments.payoffs.conditional import EventCondition
from commodex.instruments.payoffs.context import ExerciseDecision, PayoffContext
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus


UTC = timezone.utc


def _ctx(values: dict[str, object], *, decisions: tuple[ExerciseDecision, ...] = ()) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
        knowledge_time=datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
        hypothetical_observations=values,
        exercise_decisions=decisions,
    )


@pytest.mark.parametrize(
    "module_name",
    [
        # 22.1 Capacity (15)
        "commodex.instruments.payoffs.capacity",
        "commodex.instruments.payoffs.capacity.base",
        "commodex.instruments.payoffs.capacity.reservation_fee",
        "commodex.instruments.payoffs.capacity.availability_payment",
        "commodex.instruments.payoffs.capacity.utilisation_fee",
        "commodex.instruments.payoffs.capacity.capacity_option",
        "commodex.instruments.payoffs.capacity.interruptible",
        "commodex.instruments.payoffs.capacity.firm",
        "commodex.instruments.payoffs.capacity.unused_capacity",
        "commodex.instruments.payoffs.capacity.capacity_release",
        "commodex.instruments.payoffs.capacity.derating",
        "commodex.instruments.payoffs.capacity.shortfall",
        "commodex.instruments.payoffs.capacity.performance_penalty",
        "commodex.instruments.payoffs.capacity.reliability_option",
        "commodex.instruments.payoffs.capacity.validation",
        # 22.2 Transportation (14)
        "commodex.instruments.payoffs.transportation",
        "commodex.instruments.payoffs.transportation.base",
        "commodex.instruments.payoffs.transportation.fixed_tariff",
        "commodex.instruments.payoffs.transportation.variable_tariff",
        "commodex.instruments.payoffs.transportation.throughput",
        "commodex.instruments.payoffs.transportation.ship_or_pay",
        "commodex.instruments.payoffs.transportation.entry_exit",
        "commodex.instruments.payoffs.transportation.transmission",
        "commodex.instruments.payoffs.transportation.congestion",
        "commodex.instruments.payoffs.transportation.financial_transmission_right",
        "commodex.instruments.payoffs.transportation.transmission_option",
        "commodex.instruments.payoffs.transportation.loss_adjustment",
        "commodex.instruments.payoffs.transportation.fuel_charge",
        "commodex.instruments.payoffs.transportation.validation",
        # 22.3 Processing (17)
        "commodex.instruments.payoffs.processing",
        "commodex.instruments.payoffs.processing.base",
        "commodex.instruments.payoffs.processing.conversion",
        "commodex.instruments.payoffs.processing.input_cost",
        "commodex.instruments.payoffs.processing.output_revenue",
        "commodex.instruments.payoffs.processing.processing_margin",
        "commodex.instruments.payoffs.processing.tolling_fee",
        "commodex.instruments.payoffs.processing.refining_margin",
        "commodex.instruments.payoffs.processing.smelting_margin",
        "commodex.instruments.payoffs.processing.crush_margin",
        "commodex.instruments.payoffs.processing.generation_margin",
        "commodex.instruments.payoffs.processing.heat_rate",
        "commodex.instruments.payoffs.processing.yield_adjustment",
        "commodex.instruments.payoffs.processing.coproduct",
        "commodex.instruments.payoffs.processing.byproduct",
        "commodex.instruments.payoffs.processing.emissions_adjustment",
        "commodex.instruments.payoffs.processing.validation",
    ],
)
def test_all_46_section_22_modules_importable(module_name: str) -> None:
    assert importlib.import_module(module_name) is not None


def test_capacity_reservation_fee_and_time_basis_enforcement() -> None:
    monthly_rate = CapacityRateSpec(
        rate=Decimal("4500"),
        capacity_unit="MW",
        time_basis=CapacityRateTimeBasis.PER_MONTH,
        currency="EUR",
    )
    assert monthly_rate.rate_unit_label == "EUR/MW/per_month"

    # C = 50 MW * 4500 EUR/MW/month * 3 months = 675,000 EUR
    p = ReservationFeePayoff(
        payoff_id="cap.res.monthly",
        currency="EUR",
        capacity_unit="MW",
        reserved_capacity=Decimal("50"),
        rate_spec=monthly_rate,
        billing_periods=Decimal("3"),
        billing_time_basis=CapacityRateTimeBasis.PER_MONTH,
    )
    res = p.evaluate(_ctx({}))
    assert res.status is EvaluationStatus.COMPLETE
    assert res.value == Decimal("675000")
    assert validate_capacity_payoff(p).is_valid

    # Reject EUR/MWh (PER_ENERGY_UNIT) on reservation fee
    energy_rate = CapacityRateSpec(
        rate=Decimal("12"),
        capacity_unit="MWh",
        time_basis=CapacityRateTimeBasis.PER_ENERGY_UNIT,
        currency="EUR",
    )
    with pytest.raises(ValueError, match="PER_ENERGY_UNIT"):
        ReservationFeePayoff(
            payoff_id="cap.res.bad_energy",
            currency="EUR",
            capacity_unit="MWh",
            reserved_capacity=Decimal("50"),
            rate_spec=energy_rate,
        )

    # Reject mismatched billing_time_basis (EUR/MW/month billed per hour)
    with pytest.raises(ValueError, match="billing_time_basis"):
        ReservationFeePayoff(
            payoff_id="cap.res.bad_basis",
            currency="EUR",
            capacity_unit="MW",
            reserved_capacity=Decimal("50"),
            rate_spec=monthly_rate,
            billing_time_basis=CapacityRateTimeBasis.PER_HOUR,
        )
    with pytest.raises(ValueError, match="Incompatible capacity rate time basis"):
        compute_reservation_fee(
            Decimal("50"),
            monthly_rate,
            billing_periods=Decimal("720"),
            billing_time_basis=CapacityRateTimeBasis.PER_HOUR,
        )


def test_capacity_availability_utilisation_and_option() -> None:
    rate = CapacityRateSpec(
        rate=Decimal("2000"),
        capacity_unit="MW",
        time_basis=CapacityRateTimeBasis.PER_MONTH,
        currency="EUR",
    )
    avail = AvailabilityPaymentPayoff(
        payoff_id="cap.avail",
        currency="EUR",
        capacity_unit="MW",
        reserved_capacity=Decimal("100"),
        rate_spec=rate,
        availability_key="AVAIL",
        target_availability=Decimal("0.90"),
        zero_payment_below=Decimal("0.50"),
    )
    # 0.90 / 0.90 => full 200,000 EUR
    assert avail.evaluate(_ctx({"AVAIL": Decimal("0.95")})).value == Decimal("200000")
    # 0.72 / 0.90 = 0.80 => 160,000 EUR
    assert avail.evaluate(_ctx({"AVAIL": Decimal("0.72")})).value == Decimal("160000")
    # Below cliff 0.50 => 0 EUR
    assert avail.evaluate(_ctx({"AVAIL": Decimal("0.40")})).value == Decimal("0")

    # Utilisation fee strictly requires PER_ENERGY_UNIT
    util_rate = CapacityRateSpec(
        rate=Decimal("3.50"),
        capacity_unit="MWh",
        time_basis=CapacityRateTimeBasis.PER_ENERGY_UNIT,
        currency="EUR",
    )
    util = UtilisationFeePayoff(
        payoff_id="cap.util",
        currency="EUR",
        capacity_unit="MWh",
        utilised_quantity_key="Q_MWH",
        utilisation_rate_spec=util_rate,
    )
    assert util.evaluate(_ctx({"Q_MWH": Decimal("1000")})).value == Decimal("3500.00")
    with pytest.raises(ValueError, match="PER_ENERGY_UNIT"):
        UtilisationFeePayoff(
            payoff_id="cap.util.bad",
            currency="EUR",
            capacity_unit="MW",
            utilised_quantity_key="Q_MWH",
            utilisation_rate_spec=rate,
        )

    # Capacity option requires explicit exercise decision
    opt = CapacityOptionPayoff(
        payoff_id="cap.opt",
        currency="EUR",
        capacity_unit="MW",
        max_option_capacity=Decimal("80"),
        strike_rate_spec=rate,
        option_premium=Decimal("5000"),
    )
    assert opt.evaluate(_ctx({})).status is EvaluationStatus.UNRESOLVED
    dec = ExerciseDecision(
        decision_id="EX1",
        exercised=True,
        decision_time=datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
        exercise_quantity=Decimal("50"),
    )
    opt_res = opt.evaluate(_ctx({}, decisions=(dec,)))
    assert opt_res.status is EvaluationStatus.COMPLETE
    # 50 * 2000 + 5000 = 105,000 EUR
    assert opt_res.value == Decimal("105000")
    assert opt_res.quantity == Decimal("50")


def test_capacity_interruptible_firm_unused_release_derating_shortfall_penalty_and_reliability_option() -> None:
    rate = CapacityRateSpec(
        rate=Decimal("1000"),
        capacity_unit="MW",
        time_basis=CapacityRateTimeBasis.PER_MONTH,
        currency="EUR",
    )

    # Interruptible: 100 MW * 1000 * (1 - 0.20) - 3 * 5000 = 80,000 - 15,000 = 65,000
    intr = InterruptibleCapacityPayoff(
        payoff_id="cap.intr",
        currency="EUR",
        capacity_unit="MW",
        reserved_capacity=Decimal("100"),
        rate_spec=rate,
        interruptible_discount=Decimal("0.20"),
        interrupted_periods_key="N_INT",
        rebate_per_interrupted_period=Decimal("5000"),
    )
    assert intr.evaluate(_ctx({"N_INT": Decimal("3")})).value == Decimal("65000.00")

    # Firm: 100 MW * 1000 - 10 MW * 2500 = 75,000
    firm = FirmCapacityPayoff(
        payoff_id="cap.firm",
        currency="EUR",
        capacity_unit="MW",
        reserved_capacity=Decimal("100"),
        rate_spec=rate,
        curtailed_capacity_key="Q_CURT",
        curtailment_compensation_rate=Decimal("2500"),
    )
    assert firm.evaluate(_ctx({"Q_CURT": Decimal("10")})).value == Decimal("75000")

    # Unused capacity: max(100 - 65, 0) * 50 = 1750
    unused = UnusedCapacityPayoff(
        payoff_id="cap.unused",
        currency="EUR",
        capacity_unit="MW",
        reserved_capacity=Decimal("100"),
        utilised_capacity_key="Q_USE",
        rate_per_unused_unit=Decimal("50"),
    )
    r_un = unused.evaluate(_ctx({"Q_USE": Decimal("65")}))
    assert r_un.quantity == Decimal("35")
    assert r_un.value == Decimal("1750")

    # Secondary capacity release: 40 MW * 1000 * 0.75 share = 30,000
    rel = CapacityReleasePayoff(
        payoff_id="cap.rel",
        currency="EUR",
        capacity_unit="MW",
        released_capacity_key="Q_REL",
        release_rate_spec=rate,
        holder_revenue_share=Decimal("0.75"),
    )
    assert rel.evaluate(_ctx({"Q_REL": Decimal("40")})).value == Decimal("30000.00")

    # Derated capacity (ELCC 0.35 on 200 MW solar = 70 MW * 1000 = 70,000)
    der = DeratedCapacityPayoff(
        payoff_id="cap.derated",
        currency="EUR",
        capacity_unit="MW",
        reserved_capacity=Decimal("200"),
        rate_spec=rate,
        derating_factor=Decimal("0.35"),
    )
    r_der = der.evaluate(_ctx({}))
    assert r_der.quantity == Decimal("70.00")
    assert r_der.value == Decimal("70000.00")

    # Shortfall penalty: max(100 - 80, 0) * 600 = 12,000 capped at 10,000 => -10,000
    sf = CapacityShortfallPayoff(
        payoff_id="cap.shortfall",
        currency="EUR",
        capacity_unit="MW",
        obligated_capacity=Decimal("100"),
        available_capacity_key="Q_AVAIL",
        shortfall_penalty_rate=Decimal("600"),
        penalty_cap=Decimal("10000"),
    )
    assert sf.evaluate(_ctx({"Q_AVAIL": Decimal("80")})).value == Decimal("-10000")

    # Pay-for-performance gated on stress event
    perf = CapacityPerformancePenaltyPayoff(
        payoff_id="cap.perf",
        currency="EUR",
        capacity_unit="MW",
        expected_capacity=Decimal("100"),
        delivered_capacity_key="Q_DEL",
        penalty_rate=Decimal("500"),
        bonus_rate=Decimal("200"),
        stress_condition=EventCondition(event_key="STRESS_EVT"),
    )
    assert perf.evaluate(_ctx({"STRESS_EVT": False, "Q_DEL": Decimal("50")})).value == Decimal("0")
    assert perf.evaluate(_ctx({"STRESS_EVT": True, "Q_DEL": Decimal("115")})).value == Decimal("3000")
    assert perf.evaluate(_ctx({"STRESS_EVT": True, "Q_DEL": Decimal("90")})).value == Decimal("-5000")

    # Reliability option: premium = 50 MW * 4000 EUR/MW/month * 1 = 200,000 EUR
    # Scarcity event: 4 hours at spot 800 EUR/MWh vs strike 300 EUR/MWh => 50 * 4 * 500 = 100,000 EUR
    # Net = 200,000 - 100,000 = 100,000 EUR; with stop-loss 60,000 => 140,000 EUR
    ro_rate = CapacityRateSpec(
        rate=Decimal("4000"),
        capacity_unit="MW",
        time_basis=CapacityRateTimeBasis.PER_MONTH,
        currency="EUR",
    )
    ro = ReliabilityOptionPayoff(
        payoff_id="cap.ro",
        currency="EUR",
        capacity_unit="MW",
        reserved_capacity=Decimal("50"),
        capacity_rate_spec=ro_rate,
        spot_price_key="SPOT",
        scarcity_strike=Decimal("300"),
        scarcity_hours=Decimal("4"),
    )
    assert ro.evaluate(_ctx({"SPOT": Decimal("800")})).value == Decimal("100000")
    assert ro.evaluate(_ctx({"SPOT": Decimal("250")})).value == Decimal("200000")

    ro_capped = ReliabilityOptionPayoff(
        payoff_id="cap.ro.cap",
        currency="EUR",
        capacity_unit="MW",
        reserved_capacity=Decimal("50"),
        capacity_rate_spec=ro_rate,
        spot_price_key="SPOT",
        scarcity_strike=Decimal("300"),
        scarcity_hours=Decimal("4"),
        stop_loss_cap=Decimal("60000"),
    )
    assert ro_capped.evaluate(_ctx({"SPOT": Decimal("800")})).value == Decimal("140000")
    assert validate_capacity_payoff(ro_capped).is_valid
