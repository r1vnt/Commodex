"""Unit tests for Section 21 — Commodity and Battery Storage Payoffs (payoffs/storage/)."""

from __future__ import annotations

import importlib
from decimal import Decimal

import pytest

from commodex.instruments.payoffs.enums import EvaluationStatus, PayoffOutcomeType
from commodex.instruments.payoffs.storage import (
    BaseStoragePayoff,
    BatteryDispatchPayoff,
    FixedCapacityFeeSpec,
    FuelUseMode,
    FuelUseSpec,
    InjectionConstraintSpec,
    InjectionFeeSpec,
    InventoryRatchetBand,
    StandingLossSpec,
    StorageAssetClass,
    StorageContractMode,
    StorageDispatchDecision,
    StorageEfficiencySpec,
    StorageInventoryState,
    StorageMarginPayoff,
    StoragePeriodSpec,
    StorageRatchetSchedule,
    TerminalInventorySpec,
    TerminalInventoryTreatment,
    ThroughputFeeSpec,
    WithdrawalConstraintSpec,
    WithdrawalFeeSpec,
    step_inventory_balance,
    validate_storage_payoff,
)


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.storage",
        "commodex.instruments.payoffs.storage.base",
        "commodex.instruments.payoffs.storage.injection",
        "commodex.instruments.payoffs.storage.withdrawal",
        "commodex.instruments.payoffs.storage.inventory",
        "commodex.instruments.payoffs.storage.inventory_balance",
        "commodex.instruments.payoffs.storage.efficiency",
        "commodex.instruments.payoffs.storage.fuel_use",
        "commodex.instruments.payoffs.storage.losses",
        "commodex.instruments.payoffs.storage.fixed_capacity_fee",
        "commodex.instruments.payoffs.storage.injection_fee",
        "commodex.instruments.payoffs.storage.withdrawal_fee",
        "commodex.instruments.payoffs.storage.throughput_fee",
        "commodex.instruments.payoffs.storage.ratchets",
        "commodex.instruments.payoffs.storage.cycling",
        "commodex.instruments.payoffs.storage.terminal_inventory",
        "commodex.instruments.payoffs.storage.penalties",
        "commodex.instruments.payoffs.storage.storage_margin",
        "commodex.instruments.payoffs.storage.battery_dispatch",
        "commodex.instruments.payoffs.storage.decision_evaluation",
        "commodex.instruments.payoffs.storage.validation",
    ],
)
def test_all_21_storage_modules_importable(module_name: str) -> None:
    assert importlib.import_module(module_name) is not None


def test_inventory_balance_equation_with_efficiency_losses_and_fuel() -> None:
    # I_0 = 100, eta_in = 0.90, eta_out = 0.80, q_in = 50, q_out = 0, standing_loss = 2% of 100 = 2, fuel_in_kind = 10% of 50 = 5
    # I_1 = 100 + 0.90*50 - 0 - 2 - 5 = 138
    st0 = StorageInventoryState(inventory_level=Decimal("100"))
    eff = StorageEfficiencySpec(injection_efficiency=Decimal("0.90"), withdrawal_efficiency=Decimal("0.80"))
    loss = StandingLossSpec(proportional_loss_rate=Decimal("0.02"))
    fuel = FuelUseSpec(injection_fuel_rate=Decimal("0.10"), mode=FuelUseMode.IN_KIND_INVENTORY)

    step1 = step_inventory_balance(
        st0, q_in=Decimal("50"), q_out=Decimal("0"), min_inventory=Decimal("10"), max_inventory=Decimal("200"),
        efficiency=eff, loss_spec=loss, fuel_spec=fuel,
    )
    assert step1.is_within_bounds
    assert step1.inventory_after == Decimal("138.00")

    # Withdraw q_out = 80 => inventory draw = 80 / 0.80 = 100; standing loss = 2% of 138 = 2.76 => I_2 = 138 - 100 - 2.76 = 35.24
    step2 = step_inventory_balance(
        step1.next_state, q_in=Decimal("0"), q_out=Decimal("80"), min_inventory=Decimal("10"), max_inventory=Decimal("200"),
        efficiency=eff, loss_spec=loss,
    )
    assert step2.is_within_bounds
    assert step2.inventory_after == Decimal("35.2400")
    # Round-trip PayoffState <-> StorageInventoryState
    rt = StorageInventoryState.from_payoff_state(step2.next_state.to_payoff_state())
    assert rt.inventory_level == Decimal("35.2400")


def test_merchant_gas_storage_margin_ratchets_outage_and_terminal_inventory() -> None:
    # Gas cavern with state-dependent ratchets:
    # fill in [0, 0.5]: max_in=100, max_out=60; fill in (0.5, 1.0]: max_in=50, max_out=100
    ratchets = StorageRatchetSchedule(
        bands=(
            InventoryRatchetBand(min_fill_fraction=Decimal("0"), max_fill_fraction=Decimal("0.5"), max_injection_rate=Decimal("100"), max_withdrawal_rate=Decimal("60")),
            InventoryRatchetBand(min_fill_fraction=Decimal("0.5"), max_fill_fraction=Decimal("1"), max_injection_rate=Decimal("50"), max_withdrawal_rate=Decimal("100")),
        )
    )
    periods = (
        StoragePeriodSpec(period_id="T1", price_key="P1"),
        StoragePeriodSpec(period_id="T2", price_key="P2"),
        StoragePeriodSpec(period_id="T3", price_key="P3", availability_key="AV3"),
    )
    gas_st = StorageMarginPayoff(
        payoff_id="st.gas.merchant",
        currency="EUR",
        inventory_unit="MWh",
        asset_class=StorageAssetClass.GAS,
        periods=periods,
        min_inventory=Decimal("0"),
        max_inventory=Decimal("200"),
        initial_inventory=Decimal("0"),
        injection_constraint=InjectionConstraintSpec(max_injection_rate=Decimal("100")),
        withdrawal_constraint=WithdrawalConstraintSpec(max_withdrawal_rate=Decimal("100")),
        ratchets=ratchets,
        fixed_capacity_fee=FixedCapacityFeeSpec(reserved_capacity=Decimal("200"), fee_per_capacity_unit=Decimal("0.10")),  # 20/period * 3 = 60
        injection_fee=InjectionFeeSpec(rate_per_unit=Decimal("0.50")),
        withdrawal_fee=WithdrawalFeeSpec(rate_per_unit=Decimal("0.50")),
        terminal_spec=TerminalInventorySpec(
            treatment=TerminalInventoryTreatment.CASH_OUT_AT_PRICE,
            terminal_price_key="P_TERM",
        ),
    )
    assert validate_storage_payoff(gas_st, raise_on_error=True).is_valid

    # Missing dispatch -> UNRESOLVED (never optimises injection/withdrawal!)
    assert gas_st.evaluate({"P1": Decimal("30"), "P2": Decimal("32"), "P3": Decimal("50"), "AV3": Decimal("1")}).status is EvaluationStatus.UNRESOLVED

    # Feasible dispatch:
    # T1 (I=0, fill=0 -> max_in=100): inject 100 @ 30 => margin -3000, fee -50; I_1=100 (fill=0.5)
    # T2 (I=100, fill=0.5 -> max_in=100): inject 40 @ 32 => margin -1280, fee -20; I_2=140 (fill=0.7)
    # T3 (I=140, fill=0.7 -> max_out=100): withdraw 100 @ 50 => margin +5000, fee -50; I_3=40
    # Terminal cash-out of remaining 40 MWh @ 45 => +1800
    # Net cash = (-3000 - 1280 + 5000) - (50 + 20 + 50) - 60 + 1800 = 720 - 120 - 60 + 1800 = 2340
    ctx = {
        "P1": Decimal("30"),
        "P2": Decimal("32"),
        "P3": Decimal("50"),
        "AV3": Decimal("1"),
        "P_TERM": Decimal("45"),
        "storage_dispatch": [
            StorageDispatchDecision(period_id="T1", injection_quantity=Decimal("100")),
            StorageDispatchDecision(period_id="T2", injection_quantity=Decimal("40")),
            StorageDispatchDecision(period_id="T3", withdrawal_quantity=Decimal("100")),
        ],
    }
    res = gas_st.evaluate(ctx)
    assert res.status is EvaluationStatus.COMPLETE
    assert res.value == Decimal("2340.00")

    # Availability outage on T3 (AV3=0) makes withdrawal 100 infeasible -> INVALID
    ctx_outage = {**ctx, "AV3": Decimal("0")}
    res_out = gas_st.evaluate(ctx_outage)
    assert res_out.status is EvaluationStatus.INVALID
    assert any("WITHDRAWAL_RATE_EXCEEDED" in d for d in res_out.diagnostics)


def test_service_only_oil_storage_never_earns_commodity_margin() -> None:
    # Oil tank storage service contract: NO commodity ownership, NO prices required!
    svc = BaseStoragePayoff(
        payoff_id="st.oil.service",
        currency="USD",
        inventory_unit="bbl",
        asset_class=StorageAssetClass.OIL,
        contract_mode=StorageContractMode.SERVICE_ONLY,
        periods=(StoragePeriodSpec(period_id="M1"), StoragePeriodSpec(period_id="M2")),
        min_inventory=Decimal("0"),
        max_inventory=Decimal("50000"),
        initial_inventory=Decimal("10000"),
        injection_constraint=InjectionConstraintSpec(max_injection_rate=Decimal("20000")),
        withdrawal_constraint=WithdrawalConstraintSpec(max_withdrawal_rate=Decimal("20000")),
        fixed_capacity_fee=FixedCapacityFeeSpec(flat_fee_per_period=Decimal("5000")),  # 10,000 total
        throughput_fee=ThroughputFeeSpec(rate_per_unit=Decimal("0.20")),
    )
    assert validate_storage_payoff(svc, raise_on_error=True).is_valid
    # M1 inject 10,000, M2 withdraw 5,000 => throughput = 15,000 * 0.20 = 3,000 + fixed 10,000 = -13,000 fee; terminal inv = 15,000 bbl
    res = svc.evaluate({"storage_dispatch": [(Decimal("10000"), Decimal("0")), (Decimal("0"), Decimal("5000"))]})
    assert res.status is EvaluationStatus.COMPLETE
    assert res.outcome_type is PayoffOutcomeType.COMPOSITE
    assert res.value is None  # Service-only + physical inventory MUST NOT collapse into 1 trading scalar!
    assert res.component_results[0].outcome_type is PayoffOutcomeType.CASH
    assert res.component_results[0].value == Decimal("-13000.00")
    assert res.component_results[1].outcome_type is PayoffOutcomeType.SERVICE
    assert res.component_results[2].outcome_type is PayoffOutcomeType.QUANTITY
    assert res.component_results[2].quantity == Decimal("15000")


def test_battery_dispatch_efficiency_soc_self_discharge_and_cycling_limit() -> None:
    # 100 MWh BESS, SoC [10%, 90%] => usable = 80 MWh, init = 50 MWh, eff 90% in / 90% out, max_cycles = 0.50 (40 MWh discharge)
    bess = BatteryDispatchPayoff.create_bess(
        payoff_id="bess.ercot",
        currency="USD",
        periods=(
            StoragePeriodSpec(period_id="H1", price_key="P1"),
            StoragePeriodSpec(period_id="H2", price_key="P2"),
        ),
        energy_capacity_mwh=Decimal("100"),
        max_charge_mwh_per_period=Decimal("40"),
        max_discharge_mwh_per_period=Decimal("50"),
        charge_efficiency=Decimal("0.90"),
        discharge_efficiency=Decimal("0.90"),
        max_cycles=Decimal("0.50"),
        degradation_cost_per_mwh=Decimal("5"),
    )
    # H1 charge 30 MWh @ 20 => margin -600, I_1 = 50 + 27 = 77 MWh
    # H2 discharge 36 MWh @ 120 => margin +4320, draw = 36/0.9 = 40 => I_2 = 37 MWh; degradation = 36*5 = 180; FEC = 36/80 = 0.45 <= 0.50
    se_ok = bess.evaluate_schedule(
        {
            "P1": Decimal("20"),
            "P2": Decimal("120"),
            "storage_dispatch": [(Decimal("30"), Decimal("0")), (Decimal("0"), Decimal("36"))],
        }
    )
    assert se_ok.is_complete and se_ok.is_feasible
    assert se_ok.net_cash_flow == Decimal("3540")  # -600 + 4320 - 180
    assert se_ok.final_state.inventory_level == Decimal("37")
    assert se_ok.cycling_check is not None and se_ok.cycling_check.equivalent_cycles == Decimal("0.45")

    # Exceed cycling limit: discharge 45 MWh => FEC = 45/80 = 0.5625 > 0.50 => INVALID!
    res_cyc = bess.evaluate(
        {
            "P1": Decimal("20"),
            "P2": Decimal("120"),
            "storage_dispatch": [(Decimal("30"), Decimal("0")), (Decimal("0"), Decimal("45"))],
        }
    )
    assert res_cyc.status is EvaluationStatus.INVALID
    assert any("MAX_CYCLES_EXCEEDED" in d for d in res_cyc.diagnostics)
