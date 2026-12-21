"""Synthetic transportation payoff tests."""
from __future__ import annotations
from datetime import datetime, timezone
from decimal import Decimal
from commodex.instruments.payoffs.capacity import CapacityRateSpec, CapacityRateTimeBasis
from commodex.instruments.payoffs.context import ExerciseDecision, PayoffContext
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus, PayoffOutcomeType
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
