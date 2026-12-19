"""Unit tests for Section 22 — Capacity, Transportation, and Processing Payoffs."""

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
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus, PayoffOutcomeType
from commodex.instruments.payoffs.processing import (
    ByproductSpec,
    CoproductSpec,
    CrushMarginPayoff,
    EmissionsAdjustmentSpec,
    GenerationMarginPayoff,
    HeatRateSpec,
    ProcessCategory,
    ProcessInputCostPayoff,
    ProcessingMarginPayoff,
    ProcessOutputRevenuePayoff,
    ProcessStreamSpec,
    RefiningMarginPayoff,
    SmeltingMarginPayoff,
    TollingFeePayoff,
    YieldAdjustmentSpec,
    compute_conversion_flows,
    validate_processing_payoff,
)
from commodex.instruments.payoffs.transportation import (
    CongestionRentPayoff,
    EntryExitTariffPayoff,
    FinancialTransmissionRightPayoff,
    FixedTariffPayoff,
    FTRIntervalSpec,
    FTRStyle,
    ShipOrPayPayoff,
    ThroughputTransportPayoff,
    TransmissionOptionPayoff,
    TransmissionPayoff,
    TransportFuelChargePayoff,
    TransportLossAdjustmentPayoff,
    TransportMode,
    VariableTariffPayoff,
    validate_transportation_payoff,
)

UTC = timezone.utc


def _ctx(values: dict[str, object], *, decisions: tuple[ExerciseDecision, ...] = ()) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
        knowledge_time=datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
        hypothetical_observations=values,
        exercise_decisions=decisions,
    )


# ---------------------------------------------------------------------------
# Parametrized importability of all 46 Section 22 modules
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 22.1 Capacity Payoffs
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 22.2 Transportation Payoffs
# ---------------------------------------------------------------------------


def test_transportation_tariffs_ship_or_pay_entry_exit_and_transmission() -> None:
    tariff = CapacityRateSpec(
        rate=Decimal("15"),
        capacity_unit="MW",
        time_basis=CapacityRateTimeBasis.PER_DAY,
        currency="USD",
    )
    fixed = FixedTariffPayoff(
        payoff_id="tr.fixed",
        currency="USD",
        quantity_unit="MW",
        tariff_spec=tariff,
        booked_capacity=Decimal("200"),
        billing_periods=Decimal("30"),
    )
    assert fixed.evaluate(_ctx({})).value == Decimal("90000")

    var = VariableTariffPayoff(
        payoff_id="tr.var",
        currency="USD",
        quantity_unit="MMBtu",
        shipped_quantity_key="Q_SHIP",
        variable_rate=Decimal("0.25"),
    )
    assert var.evaluate(_ctx({"Q_SHIP": Decimal("10000")})).value == Decimal("2500.00")

    tp = ThroughputTransportPayoff(
        payoff_id="tr.throughput",
        currency="USD",
        quantity_unit="bbl",
        throughput_quantity_key="Q_BBL",
        fixed_charge=Decimal("5000"),
        variable_rate=Decimal("1.50"),
    )
    assert tp.evaluate(_ctx({"Q_BBL": Decimal("2000")})).value == Decimal("8000.00")

    # Ship-or-pay: min 10,000, shipped 7,000 => 7,000*2 + 3,000*1.5 = 14,000 + 4,500 = 18,500
    sop = ShipOrPayPayoff(
        payoff_id="tr.sop",
        currency="USD",
        quantity_unit="bbl",
        shipped_quantity_key="Q_SHIP",
        minimum_committed_quantity=Decimal("10000"),
        tariff_rate=Decimal("2"),
        deficiency_rate=Decimal("1.5"),
    )
    assert sop.evaluate(_ctx({"Q_SHIP": Decimal("7000")})).value == Decimal("18500.0")

    # Entry-exit gas TSO tariff
    ee = EntryExitTariffPayoff(
        payoff_id="tr.entry_exit",
        currency="EUR",
        quantity_unit="MWh",
        entry_quantity_key="Q_IN",
        exit_quantity_key="Q_OUT",
        entry_tariff_rate=Decimal("0.40"),
        exit_tariff_rate=Decimal("0.60"),
        entry_fixed_charge=Decimal("1000"),
        exit_fixed_charge=Decimal("500"),
        hub_fee=Decimal("250"),
    )
    # 1000 + 5000*0.4 + 500 + 4800*0.6 + 250 = 1000 + 2000 + 500 + 2880 + 250 = 6630
    assert ee.evaluate(_ctx({"Q_IN": Decimal("5000"), "Q_OUT": Decimal("4800")})).value == Decimal("6630.00")

    # Physical point-to-point transmission with availability curtailment
    tx = TransmissionPayoff(
        payoff_id="tr.tx",
        currency="EUR",
        quantity_unit="MWh",
        scheduled_flow_key="FLOW",
        tariff_rate=Decimal("4"),
        availability_key="TX_AVAIL",
    )
    tx_res = tx.evaluate(_ctx({"FLOW": Decimal("1000"), "TX_AVAIL": Decimal("0.85")}))
    assert tx_res.quantity == Decimal("850.00")
    assert tx_res.value == Decimal("3400.00")


def test_transportation_congestion_ftr_obligation_option_proration_losses_and_fuel() -> None:
    # Congestion rent (can be negative on reverse flow)
    cong = CongestionRentPayoff(
        payoff_id="tr.cong",
        currency="USD",
        quantity_unit="MWh",
        source_price_key="P_SRC",
        sink_price_key="P_SNK",
        quantity=Decimal("50"),
    )
    assert cong.evaluate(_ctx({"P_SRC": Decimal("40"), "P_SNK": Decimal("55")})).value == Decimal("750")
    assert cong.evaluate(_ctx({"P_SRC": Decimal("60"), "P_SNK": Decimal("50")})).value == Decimal("-500")

    # Obligation-style FTR: C_t = Q_t * (P_sink - P_source) -> counter-flow creates negative liability
    ftr_obl = FinancialTransmissionRightPayoff(
        payoff_id="tr.ftr.obl",
        currency="USD",
        quantity_unit="MWh",
        ftr_style=FTRStyle.OBLIGATION,
        intervals=(
            FTRIntervalSpec(interval_id="H1", source_price_key="S1", sink_price_key="K1", quantity=Decimal("100")),
            FTRIntervalSpec(interval_id="H2", source_price_key="S2", sink_price_key="K2", quantity=Decimal("100")),
        ),
        revenue_adequacy_factor=Decimal("0.90"),
    )
    # H1: 100*(70 - 50) = +2000; H2: 100*(45 - 50) = -500 => raw = +1500; prorated 0.90 => 1350
    res_obl = ftr_obl.evaluate(
        _ctx({"S1": Decimal("50"), "K1": Decimal("70"), "S2": Decimal("50"), "K2": Decimal("45")})
    )
    assert res_obl.status is EvaluationStatus.COMPLETE
    assert res_obl.value == Decimal("1350.00")
    assert len(res_obl.component_results) == 2

    # Net negative obligation FTR is NOT reduced by revenue-adequacy proration
    res_neg = ftr_obl.evaluate(
        _ctx({"S1": Decimal("60"), "K1": Decimal("50"), "S2": Decimal("60"), "K2": Decimal("55")})
    )
    assert res_neg.value == Decimal("-1500")

    # Option-style FTR: C_t = Q_t * max(P_sink - P_source, 0)
    ftr_opt = FinancialTransmissionRightPayoff(
        payoff_id="tr.ftr.opt",
        currency="USD",
        quantity_unit="MWh",
        ftr_style=FTRStyle.OPTION,
        intervals=(
            FTRIntervalSpec(interval_id="H1", source_price_key="S1", sink_price_key="K1", quantity=Decimal("100")),
            FTRIntervalSpec(interval_id="H2", source_price_key="S2", sink_price_key="K2", quantity=Decimal("100")),
        ),
    )
    # H1: +2000, H2: max(-500, 0) = 0 => +2000
    assert (
        ftr_opt.evaluate(
            _ctx({"S1": Decimal("50"), "K1": Decimal("70"), "S2": Decimal("50"), "K2": Decimal("45")})
        ).value
        == Decimal("2000")
    )

    # Transmission option deducting variable tariff: 100 * max(70 - 50 - 3, 0) = 1700
    tx_opt = TransmissionOptionPayoff(
        payoff_id="tr.tx_opt",
        currency="USD",
        quantity_unit="MWh",
        source_price_key="P_SRC",
        sink_price_key="P_SNK",
        quantity=Decimal("100"),
        variable_tariff=Decimal("3"),
    )
    assert tx_opt.evaluate(_ctx({"P_SRC": Decimal("50"), "P_SNK": Decimal("70")})).value == Decimal("1700")
    assert tx_opt.evaluate(_ctx({"P_SRC": Decimal("50"), "P_SNK": Decimal("52")})).value == Decimal("0")

    # Transport loss adjustment: physical quantity-only vs monetised composite
    loss_phys = TransportLossAdjustmentPayoff(
        payoff_id="tr.loss.phys",
        currency="EUR",
        quantity_unit="MWh",
        injected_quantity_key="Q_INJ",
        loss_fraction=Decimal("0.02"),
    )
    r_lp = loss_phys.evaluate(_ctx({"Q_INJ": Decimal("1000")}))
    assert r_lp.outcome_type is PayoffOutcomeType.QUANTITY
    assert r_lp.quantity == Decimal("980.00")

    loss_cash = TransportLossAdjustmentPayoff(
        payoff_id="tr.loss.cash",
        currency="EUR",
        quantity_unit="MWh",
        injected_quantity_key="Q_INJ",
        loss_fraction=Decimal("0.02"),
        reference_price_key="P_REF",
    )
    r_lc = loss_cash.evaluate(_ctx({"Q_INJ": Decimal("1000"), "P_REF": Decimal("80")}))
    assert r_lc.outcome_type is PayoffOutcomeType.COMPOSITE
    assert r_lc.quantity == Decimal("980.00")
    assert r_lc.value == Decimal("-1600.00")

    # Pipeline compressor fuel charge: in-kind volume vs cash-billed
    fuel_ik = TransportFuelChargePayoff(
        payoff_id="tr.fuel.ik",
        currency="USD",
        quantity_unit="MMBtu",
        shipped_quantity_key="Q_GAS",
        fuel_retainage_rate=Decimal("0.015"),
    )
    r_fik = fuel_ik.evaluate(_ctx({"Q_GAS": Decimal("10000")}))
    assert r_fik.outcome_type is PayoffOutcomeType.QUANTITY
    assert r_fik.quantity == Decimal("150.000")

    fuel_cash = TransportFuelChargePayoff(
        payoff_id="tr.fuel.cash",
        currency="USD",
        quantity_unit="MMBtu",
        shipped_quantity_key="Q_GAS",
        fuel_retainage_rate=Decimal("0.015"),
        fuel_price_key="P_GAS",
    )
    assert fuel_cash.evaluate(_ctx({"Q_GAS": Decimal("10000"), "P_GAS": Decimal("4")})).value == Decimal("600.000")
    assert validate_transportation_payoff(ftr_obl).is_valid
    assert ftr_obl.transport_mode is TransportMode.TRANSMISSION


# ---------------------------------------------------------------------------
# 22.3 Processing Payoffs — All 7 Industrial Process Categories
# ---------------------------------------------------------------------------


def test_processing_refinery_power_generation_and_gas_processing() -> None:
    # 1. REFINERY: 3 bbl crude -> 2 bbl gasoline + 1 bbl diesel (+ LPG coproduct + sulphur byproduct)
    ref = RefiningMarginPayoff(
        payoff_id="proc.refinery",
        currency="USD",
        run_unit="bbl",
        run_quantity=Decimal("100"),  # 100 3-2-1 batches (300 bbl crude)
        input_streams=(
            ProcessStreamSpec(
                stream_id="crude",
                commodity_reference="WTI",
                ratio_per_run_unit=Decimal("3"),
                unit="bbl",
                price_key="P_CRUDE",
            ),
        ),
        output_streams=(
            ProcessStreamSpec(
                stream_id="gasoline",
                commodity_reference="RBOB",
                ratio_per_run_unit=Decimal("2"),
                unit="bbl",
                price_key="P_GAS",
            ),
            ProcessStreamSpec(
                stream_id="diesel",
                commodity_reference="ULSD",
                ratio_per_run_unit=Decimal("1"),
                unit="bbl",
                price_key="P_DSL",
            ),
        ),
        coproducts=(
            CoproductSpec(
                stream=ProcessStreamSpec(
                    stream_id="lpg",
                    commodity_reference="PROPANE",
                    ratio_per_run_unit=Decimal("0.1"),
                    unit="bbl",
                    fixed_price=Decimal("40"),
                ),
                revenue_share=Decimal("1"),
            ),
        ),
        variable_operating_cost_per_unit=Decimal("2"),
    )
    # Per batch: outputs = 2*95 + 1*100 = 290; coprod = 0.1*40 = 4; input = 3*80 = 240; var_opex = 2 => +52/batch * 100 = 5200
    ref_ctx = _ctx({"P_CRUDE": Decimal("80"), "P_GAS": Decimal("95"), "P_DSL": Decimal("100")})
    bd, miss = ref.evaluate_breakdown(ref_ctx)
    assert miss == () and bd is not None
    assert bd.output_revenue == Decimal("29000")
    assert bd.coproduct_revenue == Decimal("400.0")
    assert bd.input_cost == Decimal("24000")
    assert bd.net_margin == Decimal("5200.0")
    assert ref.evaluate(ref_ctx).value == Decimal("5200.0")
    assert validate_processing_payoff(ref).is_valid

    # 2. POWER GENERATION via HeatRateSpec(thermal_efficiency=0.50 -> HR=2.0) + EmissionsAdjustmentSpec
    gen = GenerationMarginPayoff.from_heat_rate(
        payoff_id="proc.power.ccgt",
        currency="EUR",
        power_price_key="P_PWR",
        fuel_price_key="P_GAS",
        fuel_commodity="TTF",
        heat_rate_spec=HeatRateSpec(thermal_efficiency=Decimal("0.50"), fuel_unit="MWh", power_unit="MWh"),
        emissions_spec=EmissionsAdjustmentSpec(
            emissions_factor=Decimal("0.40"),
            carbon_price_key="P_EUA",
            free_allocation_fraction=Decimal("0.25"),
        ),
        run_quantity=Decimal("100"),
        variable_operating_cost_per_unit=Decimal("3"),
    )
    # Per MWh: power 110 - 2.0*35 (70) - 0.40*(1-0.25)*80 (24) - 3 = 13 EUR/MWh * 100 = 1300 EUR
    gen_res = gen.evaluate(_ctx({"P_PWR": Decimal("110"), "P_GAS": Decimal("35"), "P_EUA": Decimal("80")}))
    assert gen_res.status is EvaluationStatus.COMPLETE
    assert gen_res.value == Decimal("1300.0000")

    # 3. GAS PROCESSING: wet feed gas -> residue dry gas + NGL coproducts
    gas_proc = ProcessingMarginPayoff(
        payoff_id="proc.gas",
        currency="USD",
        process_category=ProcessCategory.GAS_PROCESSING,
        run_unit="MMBtu",
        run_quantity=Decimal("1000"),
        input_streams=(
            ProcessStreamSpec(
                stream_id="wet_gas",
                commodity_reference="WET_GAS",
                ratio_per_run_unit=Decimal("1"),
                unit="MMBtu",
                price_key="P_WET",
            ),
        ),
        output_streams=(
            ProcessStreamSpec(
                stream_id="dry_gas",
                commodity_reference="HH_GAS",
                ratio_per_run_unit=Decimal("0.85"),
                unit="MMBtu",
                price_key="P_DRY",
            ),
        ),
        coproducts=(
            CoproductSpec(
                stream=ProcessStreamSpec(
                    stream_id="ngl",
                    commodity_reference="NGL_BASKET",
                    ratio_per_run_unit=Decimal("0.04"),
                    unit="bbl",
                    price_key="P_NGL",
                ),
                revenue_share=Decimal("0.80"),
            ),
        ),
    )
    # Per MMBtu: dry 0.85*3.00 (2.55) + NGL 0.04*50*0.80 (1.60) - wet 3.50 = +0.65 * 1000 = 650
    assert (
        gas_proc.evaluate(_ctx({"P_WET": Decimal("3.50"), "P_DRY": Decimal("3.00"), "P_NGL": Decimal("50")})).value
        == Decimal("650.0000")
    )


def test_processing_crush_smelting_hydrogen_biofuel_tolling_and_standalone_legs() -> None:
    # 4. OILSEED CRUSHING: 1 t soybeans -> 0.19 t soybean oil + 0.79 t soybean meal
    crush = CrushMarginPayoff(
        payoff_id="proc.crush",
        currency="USD",
        run_unit="t",
        run_quantity=Decimal("100"),
        input_streams=(
            ProcessStreamSpec(
                stream_id="beans",
                commodity_reference="SOYBEANS",
                ratio_per_run_unit=Decimal("1"),
                unit="t",
                price_key="P_BEAN",
            ),
        ),
        output_streams=(
            ProcessStreamSpec(
                stream_id="oil",
                commodity_reference="SOY_OIL",
                ratio_per_run_unit=Decimal("0.19"),
                unit="t",
                price_key="P_OIL",
            ),
            ProcessStreamSpec(
                stream_id="meal",
                commodity_reference="SOY_MEAL",
                ratio_per_run_unit=Decimal("0.79"),
                unit="t",
                price_key="P_MEAL",
            ),
        ),
    )
    # Per t: 0.19*1000 (190) + 0.79*400 (316) - 450 = +56 * 100 = 5600
    assert (
        crush.evaluate(_ctx({"P_BEAN": Decimal("450"), "P_OIL": Decimal("1000"), "P_MEAL": Decimal("400")})).value
        == Decimal("5600.00")
    )

    # 5. SMELTING: copper concentrate + power -> refined copper + sulphuric acid byproduct (net disposal cost)
    smelt = SmeltingMarginPayoff(
        payoff_id="proc.smelt",
        currency="USD",
        run_unit="t",
        run_quantity=Decimal("10"),
        input_streams=(
            ProcessStreamSpec(
                stream_id="conc",
                commodity_reference="CU_CONC",
                ratio_per_run_unit=Decimal("1"),
                unit="t",
                price_key="P_CONC",
            ),
            ProcessStreamSpec(
                stream_id="power",
                commodity_reference="POWER",
                ratio_per_run_unit=Decimal("2"),
                unit="MWh",
                price_key="P_PWR",
            ),
        ),
        output_streams=(
            ProcessStreamSpec(
                stream_id="cathode",
                commodity_reference="LME_CU",
                ratio_per_run_unit=Decimal("0.30"),
                unit="t",
                price_key="P_CU",
            ),
        ),
        byproducts=(
            ByproductSpec(
                stream=ProcessStreamSpec(
                    stream_id="acid",
                    commodity_reference="H2SO4",
                    ratio_per_run_unit=Decimal("0.90"),
                    unit="t",
                    fixed_price=Decimal("10"),
                ),
                disposal_cost_per_unit=Decimal("15"),  # Net -5/t disposal cost
            ),
        ),
    )
    # Per t conc: cathode 0.30*9000 (2700) + acid 0.90*(10-15) (-4.5) - conc 2200 - pwr 2*60 (120) = 375.5 * 10 = 3755
    assert (
        smelt.evaluate(_ctx({"P_CONC": Decimal("2200"), "P_PWR": Decimal("60"), "P_CU": Decimal("9000")})).value
        == Decimal("3755.00")
    )

    # 6. HYDROGEN PRODUCTION (electrolysis with YieldAdjustmentSpec degradation factor)
    h2 = ProcessingMarginPayoff(
        payoff_id="proc.h2",
        currency="EUR",
        process_category=ProcessCategory.HYDROGEN_PRODUCTION,
        run_unit="MWh",
        run_quantity=Decimal("100"),
        input_streams=(
            ProcessStreamSpec(
                stream_id="elec",
                commodity_reference="POWER",
                ratio_per_run_unit=Decimal("1"),
                unit="MWh",
                price_key="P_PWR",
            ),
        ),
        output_streams=(
            ProcessStreamSpec(
                stream_id="h2",
                commodity_reference="GREEN_H2",
                ratio_per_run_unit=Decimal("20"),  # 20 kg H2 per MWh nominal
                unit="kg",
                price_key="P_H2",
            ),
        ),
        yield_adjustment=YieldAdjustmentSpec(base_multiplier=Decimal("0.95")),  # 5% stack degradation
    )
    # Per MWh: 20 * 0.95 * 5 = 95 EUR - 60 EUR = +35 EUR/MWh * 100 = 3500 EUR
    assert h2.evaluate(_ctx({"P_PWR": Decimal("60"), "P_H2": Decimal("5")})).value == Decimal("3500.00")

    # 7. BIOFUEL PRODUCTION (feedstock + energy -> renewable diesel + glycerine byproduct + optional_run_floor_zero)
    bio = ProcessingMarginPayoff(
        payoff_id="proc.biofuel",
        currency="USD",
        process_category=ProcessCategory.BIOFUEL_PRODUCTION,
        run_unit="t",
        run_quantity=Decimal("50"),
        input_streams=(
            ProcessStreamSpec(
                stream_id="uco",
                commodity_reference="UCO",
                ratio_per_run_unit=Decimal("1"),
                unit="t",
                price_key="P_UCO",
            ),
        ),
        output_streams=(
            ProcessStreamSpec(
                stream_id="biodiesel",
                commodity_reference="FAME",
                ratio_per_run_unit=Decimal("0.95"),
                unit="t",
                price_key="P_FAME",
            ),
        ),
        byproducts=(
            ByproductSpec(
                stream=ProcessStreamSpec(
                    stream_id="glycerine",
                    commodity_reference="GLYCERINE",
                    ratio_per_run_unit=Decimal("0.10"),
                    unit="t",
                    fixed_price=Decimal("200"),
                )
            ),
        ),
        fixed_operating_cost=Decimal("500"),
        optional_run_floor_zero=True,
    )
    # Negative variable margin floored at 0, minus 500 fixed opex => -500
    assert bio.evaluate(_ctx({"P_UCO": Decimal("1200"), "P_FAME": Decimal("1000")})).value == Decimal("-500")

    # Standalone ProcessInputCostPayoff, ProcessOutputRevenuePayoff, TollingFeePayoff, compute_conversion_flows
    in_payoff = ProcessInputCostPayoff(
        payoff_id="proc.in",
        currency="USD",
        run_unit="t",
        run_quantity=Decimal("10"),
        input_streams=crush.input_streams,
    )
    assert in_payoff.evaluate(_ctx({"P_BEAN": Decimal("450")})).value == Decimal("4500")

    out_payoff = ProcessOutputRevenuePayoff(
        payoff_id="proc.out",
        currency="USD",
        run_unit="t",
        run_quantity=Decimal("10"),
        output_streams=crush.output_streams,
    )
    assert out_payoff.evaluate(_ctx({"P_OIL": Decimal("1000"), "P_MEAL": Decimal("400")})).value == Decimal("5060.00")

    toll = TollingFeePayoff(
        payoff_id="proc.toll",
        currency="EUR",
        run_unit="MWh",
        run_quantity_key="Q_RUN",
        fixed_capacity_fee=Decimal("10000"),
        variable_tolling_rate=Decimal("4"),
        start_up_count_key="STARTS",
        start_up_fee=Decimal("1500"),
    )
    # 10000 + 2000*4 + 2*1500 = 21,000 EUR
    assert toll.evaluate(_ctx({"Q_RUN": Decimal("2000"), "STARTS": Decimal("2")})).value == Decimal("21000")

    flows = compute_conversion_flows(Decimal("10"), "t", crush.input_streams, crush.output_streams)
    assert flows.input_quantities == (("beans", Decimal("10"), "t"),)
    assert flows.output_quantities == (("oil", Decimal("1.90"), "t"), ("meal", Decimal("7.90"), "t"))
