"""Section 46: All 50 End-to-End Synthetic Commodity Scenarios verifying Payoffs development completeness.

Every scenario uses purely synthetic data and exercises the real Commodex Payoffs modules end-to-end.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal as D

from commodex.core.conventions.pricing.differentials import DifferentialCategory, PriceDifferential
from commodex.instruments.observables.snapshots.snapshot import ObservationSnapshot
from commodex.instruments.observables.snapshots.types import SnapshotObservationEntry
from commodex.instruments.observables.weather import (
    TemperatureMethodology,
    TemperatureUnit,
    create_mean_temperature,
    create_rainfall_observation,
)
from commodex.instruments.payoffs import (
    EvaluationMode,
    EvaluationStatus,
    PayoffContext,
    PayoffDefinition,
    PayoffEngine,
    PayoffRegistry,
    VanillaPayoff,
)
from commodex.instruments.payoffs.adapters import CustomPayoffAdapter
from commodex.instruments.payoffs.averaging import (
    AsianAverageStrikeCallPayoff,
    AsianCallPayoff,
    compute_weighted_average,
)
from commodex.instruments.payoffs.barrier import UpAndOutPayoff
from commodex.instruments.payoffs.basket import BasketConstituent, BasketWeightBasis, WeightedBasketPayoff
from commodex.instruments.payoffs.capacity import CapacityRateSpec, CapacityRateTimeBasis, ReservationFeePayoff
from commodex.instruments.payoffs.context import ExerciseDecision
from commodex.instruments.payoffs.correlation import BasketCorrelationMember, CorrelationSwapPayoff
from commodex.instruments.payoffs.digital import evaluate_cash_or_nothing
from commodex.instruments.payoffs.enums import (
    BoundaryTreatment,
    ExerciseTreatment,
    ObservationTreatment,
    PayoffOutcomeType,
    PayoffType,
)
from commodex.instruments.payoffs.environmental import (
    AllowancePayoff,
    EnvironmentalSettlementMode,
    EnvironmentalUnitIdentity,
)
from commodex.instruments.payoffs.expressions.arithmetic import Add, Multiply
from commodex.instruments.payoffs.expressions.variables import ContractParameter, ObservableValue
from commodex.instruments.payoffs.financing import FixedInterestPayoff
from commodex.instruments.payoffs.forward_start import PercentageStrikeOptionPayoff
from commodex.instruments.payoffs.freight import DemurragePayoff, FreightForwardAgreementPayoff, LaytimeTimeUnit
from commodex.instruments.payoffs.linear import (
    BasisSwapPayoff,
    FixedFloatingSwapPayoff,
    FixedPayoff,
    ForwardPayoff,
    LinearPeriodSpec,
    VariationSettlementPayoff,
)
from commodex.instruments.payoffs.lookback import FixedStrikeLookbackCallPayoff
from commodex.instruments.payoffs.physical import (
    BenchmarkPlusDifferentialPayoff,
    FinalPhysicalPayoff,
    PayableContentPhysicalPayoff,
    PhysicalSalePayoff,
    PhysicalSide,
    ProvisionalSettlementEntry,
    TakeOrPayPayoff,
    TrueUpPhysicalPayoff,
)
from commodex.instruments.payoffs.quantity import ProfiledQuantityPayoff, RateBasedQuantityPayoff
from commodex.instruments.payoffs.quantity.profiled import ProfileBlockSpec
from commodex.instruments.payoffs.rainbow import BestOfPayoff, RainbowAssetSpec, RainbowComparisonBasis
from commodex.instruments.payoffs.results import (
    MonetaryResultComponent,
    PhysicalResultComponent,
    build_composite_result,
)
from commodex.instruments.payoffs.settlement import PositionCreationOutcome, PositionDirection
from commodex.instruments.payoffs.spread import (
    CalendarSpreadPayoff,
    CleanSparkSpreadPayoff,
    CrackSpreadPayoff,
    CrushSpreadPayoff,
    ProcessingInputLeg,
    ProcessingOutputLeg,
    SpreadPayoffMode,
)
from commodex.instruments.payoffs.storage import (
    BatteryDispatchPayoff,
    InjectionConstraintSpec,
    StorageDispatchDecision,
    StorageEfficiencySpec,
    StorageMarginPayoff,
    StoragePeriodSpec,
    WithdrawalConstraintSpec,
)
from commodex.instruments.payoffs.strategies import CollarPayoff, CollarPerspective
from commodex.instruments.payoffs.structured import (
    AccumulatorFixingSpec,
    AccumulatorPayoff,
    CommodityLinkedNotePayoff,
    TargetPeriodSpec,
    TargetRedemptionPayoff,
)
from commodex.instruments.payoffs.swing import (
    DailySwingConstraint,
    DailySwingPayoff,
    GlobalSwingConstraint,
    SwingExerciseStep,
    SwingPeriodSpec,
)
from commodex.instruments.payoffs.transportation import (
    FinancialTransmissionRightPayoff,
    FTRIntervalSpec,
    FTRStyle,
)
from commodex.instruments.payoffs.types import PayoffExpression, PayoffReference
from commodex.instruments.payoffs.vanilla import CallPayoff, VanillaSettlementMethod
from commodex.instruments.payoffs.variance import VarianceSwapPayoff
from commodex.instruments.payoffs.volatility import VolatilitySwapPayoff
from commodex.instruments.payoffs.weather import (
    HDDPayoff,
    WeatherDigitalPayoff,
    WeatherPayoffStructure,
    WeatherTriggerDirection,
)

_UTC = timezone.utc
_T0 = datetime(2027, 6, 15, 16, 0, tzinfo=_UTC)
_T1 = datetime(2027, 6, 16, 16, 0, tzinfo=_UTC)
_ENGINE = PayoffEngine()


def _ctx(obs: dict, *, decisions: tuple[ExerciseDecision, ...] = ()) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=_T0,
        knowledge_time=_T0,
        hypothetical_observations=obs,
        exercise_decisions=decisions,
    )


# 1. Crude oil cash-settled forward
def test_scenario_01_crude_cash_settled_forward() -> None:
    fwd = ForwardPayoff(payoff_id="s01", currency="USD", reference_price_key="CRUDE", strike_price=D(75), quantity=D(1000))
    assert _ENGINE.evaluate(fwd, _ctx({"CRUDE": D(82)})).components[0].amount == D(7000)


# 2. Crude oil physical forward (physical delivery + monetary invoice)
def test_scenario_02_crude_physical_forward() -> None:
    sale = PhysicalSalePayoff(payoff_id="s02", commodity_reference="EXAMPLE_CRUDE", quantity_unit="bbl", currency="USD", quantity=D(1000), contract_price=D(75))
    phys = sale.evaluate_physical({})
    assert phys is not None and phys.quantity == D(1000) and phys.invoice_value == D(75000)


# 3. Daily futures variation
def test_scenario_03_daily_futures_variation() -> None:
    var = VariationSettlementPayoff(payoff_id="s03", currency="USD", current_settlement_key="S_T", previous_settlement_key="S_PREV", contract_count=D(10), contract_multiplier=D(1000))
    assert var.evaluate(_ctx({"S_PREV": D("74.50"), "S_T": D("76.00")})).value == D("15000.00")


# 4. Natural gas monthly swap
def test_scenario_04_natural_gas_monthly_swap() -> None:
    swap = FixedFloatingSwapPayoff(
        payoff_id="s04", currency="USD",
        periods=(LinearPeriodSpec(period_id="2027-06", quantity=D(10000), fixed_price=D("3.20"), reference_key="GAS_AVG"),),
    )
    assert swap.evaluate(_ctx({"GAS_AVG": D("3.55")})).value == D("3500.00")


# 5. Two-hub gas basis swap
def test_scenario_05_two_hub_gas_basis_swap() -> None:
    basis = BasisSwapPayoff(payoff_id="s05", currency="USD", local_reference_key="HUB_A", benchmark_reference_key="HUB_B", agreed_basis=D("0.25"), quantity=D(10000))
    assert basis.evaluate(_ctx({"HUB_A": D("4.10"), "HUB_B": D("3.60")})).value == D("2500.00")


# 6. Power baseload contract (rate * duration)
def test_scenario_06_power_baseload_rate_duration() -> None:
    base = RateBasedQuantityPayoff(payoff_id="s06", quantity_unit="MWh", delivery_rate=D(50), duration=D(720), rate_unit="MW", duration_unit="h")
    res = base.evaluate({})
    assert res.quantity == D(36000) and res.outcome_type is PayoffOutcomeType.QUANTITY


# 7. Peakload power swap (profiled delivery)
def test_scenario_07_peakload_power_profiled() -> None:
    prof = ProfiledQuantityPayoff(
        payoff_id="s07", quantity_unit="MWh",
        blocks=(
            ProfileBlockSpec(block_id="B1", rate=D(25), duration=D(4), rate_unit="MW", duration_unit="h"),
            ProfileBlockSpec(block_id="B2", rate=D(30), duration=D(4), rate_unit="MW", duration_unit="h"),
            ProfileBlockSpec(block_id="B3", rate=D(20), duration=D(4), rate_unit="MW", duration_unit="h"),
        ),
    )
    assert prof.evaluate({}).quantity == D(300)


# 8. Negative-price power option
def test_scenario_08_negative_price_power_option() -> None:
    put = VanillaPayoff(right="put", strike=D(10), quantity=D(100), quotation_unit="EUR/MWh", quantity_unit="MWh")
    assert _ENGINE.evaluate(put, _ctx({"settlement_price": D(-25)})).components[0].amount == D(3500)


# 9. European futures call
def test_scenario_09_european_futures_call() -> None:
    call = VanillaPayoff(right="call", strike=D(75), quantity=D(1000), quotation_unit="USD/bbl", quantity_unit="bbl")
    assert _ENGINE.evaluate(call, _ctx({"settlement_price": D(90)})).components[0].amount == D(15000)


# 10. American option with supplied exercise decision
def test_scenario_10_american_option_supplied_exercise() -> None:
    opt = CallPayoff(
        payoff_id="s10", currency="USD", reference_price_key="WTI", strike_price=D(75), quantity=D(1000),
        exercise_treatment=ExerciseTreatment.EXPLICIT,
    )
    assert opt.evaluate(_ctx({"WTI": D(85)})).status is EvaluationStatus.UNRESOLVED
    dec = ExerciseDecision(decision_id="EX_1", exercised=True, decision_time=_T0, exercise_quantity=D(600))
    assert opt.evaluate(_ctx({"WTI": D(85)}, decisions=(dec,))).value == D(6000)


# 11. Futures option exercise -> Position creation
def test_scenario_11_futures_option_position_creation() -> None:
    opt = CallPayoff(
        payoff_id="s11", currency="USD", reference_price_key="FUT_27Z", strike_price=D(75), quantity=D(10),
        settlement_method=VanillaSettlementMethod.FUTURES, underlying_instrument_ref="FUTURE.CRUDE.2027Z",
    )
    res = opt.evaluate(_ctx({"FUT_27Z": D(82)}))
    assert res.outcome_type is PayoffOutcomeType.POSITION_CREATION
    pos = PositionCreationOutcome(underlying_reference="FUTURE.CRUDE.2027Z", direction=PositionDirection.LONG, quantity=D(10), contractual_entry_price=D(75), price_currency="USD")
    assert pos.direction is PositionDirection.LONG and pos.quantity == D(10)


# 12. Partially fixed Asian option -> Residual expression
def test_scenario_12_partially_fixed_asian_residual() -> None:
    asian = AsianCallPayoff(payoff_id="s12", series_key="fix", currency="USD", strike_price=D(75), quantity=D(1000), expected_fixing_count=4)
    part = _ENGINE.partially_evaluate(asian, {"fix": [D(70), D(80)]})
    assert len(part.outstanding_requirements) == 2 and part.residual_expression is not None
    rem = {r.input_name: D(90) for r in part.outstanding_requirements}
    assert part.residual_expression.evaluate(observations=rem).value == D(7500)


# 13. Quantity-weighted Asian option
def test_scenario_13_quantity_weighted_asian() -> None:
    avg = compute_weighted_average([D(70), D(90)], weights=[D(100), D(300)]).value
    assert avg == D(85)


# 14. Average-strike Asian option
def test_scenario_14_average_strike_asian() -> None:
    avgs = AsianAverageStrikeCallPayoff(payoff_id="s14", series_key="P", terminal_price_key="S_T", currency="USD", quantity=D(100))
    assert avgs.evaluate(_ctx({"P": [D(70), D(80)], "S_T": D(85)})).value == D(1000)


# 15. Digital commodity option (threshold equality)
def test_scenario_15_digital_threshold_equality() -> None:
    assert evaluate_cash_or_nothing(settlement_price=D(75), strike_price=D(75), payout_amount=D(5000), boundary=BoundaryTreatment.STRICT, currency="USD").value == D(0)
    assert evaluate_cash_or_nothing(settlement_price=D(75), strike_price=D(75), payout_amount=D(5000), boundary=BoundaryTreatment.INCLUSIVE, currency="USD").value == D(5000)


# 16. Upper knock-out option
def test_scenario_16_upper_knock_out_option() -> None:
    call = VanillaPayoff(right="call", strike=D(75), quantity=D(1000))
    ko = UpAndOutPayoff(payoff_id="s16", path_key="P", underlying_payoff=call, barrier_level=D(100), currency="USD")
    assert ko.evaluate(_ctx({"P": [D(80), D(105), D(90)], "settlement_price": D(90)})).value == D(0)
    assert ko.evaluate(_ctx({"P": [D(80), D(95), D(90)], "settlement_price": D(90)})).value == D(15000)


# 17. Continuous barrier with incomplete evidence -> Indeterminate result
def test_scenario_17_continuous_barrier_incomplete_evidence() -> None:
    call = VanillaPayoff(right="call", strike=D(75), quantity=D(1000))
    cb = UpAndOutPayoff(payoff_id="s17", path_key="P", underlying_payoff=call, barrier_level=D(100), currency="USD", monitoring=ObservationTreatment.CONTINUOUS)
    res = cb.evaluate(_ctx({"P": [D(80), D(90)], "settlement_price": D(90)}))
    assert res.status in (EvaluationStatus.UNRESOLVED, EvaluationStatus.PARTIAL)


# 18. Lookback option (historical extrema)
def test_scenario_18_lookback_historical_extrema() -> None:
    lb = FixedStrikeLookbackCallPayoff(payoff_id="s18", path_key="P", strike_price=D(75), quantity=D(1000), currency="USD")
    assert lb.evaluate(_ctx({"P": [D(80), D(110), D(85)]})).value == D(35000)


# 19. Calendar spread option
def test_scenario_19_calendar_spread_option() -> None:
    cs = CalendarSpreadPayoff(payoff_id="s19", near_price_key="M1", deferred_price_key="M2", mode=SpreadPayoffMode.CALL, strike=D("0.50"), quantity=D(1000), currency="USD")
    assert cs.evaluate(_ctx({"M1": D(80), "M2": D(75)})).value == D("4500.00")


# 20. Crack spread option (3:2:1 refining ratio)
def test_scenario_20_crack_spread_option() -> None:
    crack = CrackSpreadPayoff(
        payoff_id="s20", currency="USD", mode=SpreadPayoffMode.CALL, strike=D(10), quantity=D(100),
        outputs=(
            ProcessingOutputLeg(leg_id="gaso", price_key="GASO", yield_ratio=D(2)),
            ProcessingOutputLeg(leg_id="dist", price_key="DIST", yield_ratio=D(1)),
        ),
        inputs=(ProcessingInputLeg(leg_id="crude", price_key="CRUDE", input_ratio=D(3)),),
    )
    # 2*95 + 1*100 - 3*80 = 50 -> max(50 - 10, 0) * 100 = 4000
    assert crack.evaluate(_ctx({"CRUDE": D(80), "GASO": D(95), "DIST": D(100)})).value == D(4000)


# 21. Clean spark spread option (power - gas*HR - carbon*EF)
def test_scenario_21_clean_spark_spread_option() -> None:
    css = CleanSparkSpreadPayoff(
        payoff_id="s21", power_price_key="PWR", gas_price_key="GAS", carbon_price_key="EUA",
        heat_rate=D(2), electric_emissions_factor=D("0.4"), mode=SpreadPayoffMode.CALL, strike=D(5), quantity=D(100), currency="EUR",
    )
    assert css.evaluate(_ctx({"PWR": D(100), "GAS": D(30), "EUA": D(50)})).value == D("1500.0")


# 22. Agricultural crush spread
def test_scenario_22_agricultural_crush_spread() -> None:
    crush = CrushSpreadPayoff(
        payoff_id="s22", currency="USD", mode=SpreadPayoffMode.LINEAR, quantity=D(10),
        outputs=(
            ProcessingOutputLeg(leg_id="meal", price_key="MEAL", yield_ratio=D("0.022")),
            ProcessingOutputLeg(leg_id="oil", price_key="OIL", yield_ratio=D(11)),
        ),
        inputs=(ProcessingInputLeg(leg_id="soy", price_key="SOY", input_ratio=D(1)),),
    )
    # 400*0.022 + 0.55*11 - 12 = 8.8 + 6.05 - 12 = 2.85 -> * 10 = 28.50
    assert crush.evaluate(_ctx({"SOY": D(12), "MEAL": D(400), "OIL": D("0.55")})).value == D("28.500")


# 23. Multi-commodity basket
def test_scenario_23_multi_commodity_basket() -> None:
    bsk = WeightedBasketPayoff(
        payoff_id="s23", currency="USD", weight_basis=BasketWeightBasis.DIMENSIONLESS_ALLOCATION,
        constituents=(
            BasketConstituent(constituent_id="A", price_key="OIL", weight=D("0.6")),
            BasketConstituent(constituent_id="B", price_key="GAS", weight=D("0.4")),
        ),
    )
    assert bsk.evaluate(_ctx({"OIL": D(80), "GAS": D(5)})).value == D("50.0")


# 24. Best-of commodity option
def test_scenario_24_best_of_commodity_option() -> None:
    bo = BestOfPayoff(
        payoff_id="s24", currency="USD", strike=D(80), quantity=D(10),
        comparison_basis=RainbowComparisonBasis.COMMON_UNIT_PRICE, comparison_unit="USD/unit",
        assets=(
            RainbowAssetSpec(asset_id="OIL", price_key="OIL", unit="USD/unit"),
            RainbowAssetSpec(asset_id="GAS", price_key="GAS", unit="USD/unit"),
            RainbowAssetSpec(asset_id="COPPER", price_key="COPPER", unit="USD/unit"),
        ),
    )
    assert bo.evaluate(_ctx({"OIL": D(75), "GAS": D(60), "COPPER": D(95)})).value == D(150)


# 25. Forward-start option (deferred percentage strike)
def test_scenario_25_forward_start_option() -> None:
    fs = PercentageStrikeOptionPayoff(payoff_id="s25", currency="USD", strike_fixing_key="S0", settlement_price_key="ST", strike_multiplier=D("1.05"), quantity=D(100))
    assert fs.evaluate(_ctx({"S0": D(100), "ST": D(120)})).value == D("1500.00")


# 26. Commodity variance swap
def test_scenario_26_commodity_variance_swap() -> None:
    vs = VarianceSwapPayoff(payoff_id="s26", series_key="P", variance_strike=D("0.04"), notional=D(10000), currency="USD")
    res = vs.evaluate({"P": [D(100), D(105), D(102), D(108), D(104)]})
    assert res.status is EvaluationStatus.COMPLETE and res.value is not None


# 27. Commodity volatility swap
def test_scenario_27_commodity_volatility_swap() -> None:
    vol = VolatilitySwapPayoff(payoff_id="s27", series_key="P", volatility_strike=D("0.20"), notional=D(1000), currency="USD")
    res = vol.evaluate({"P": [D(100), D(105), D(102), D(108), D(104)]})
    assert res.status is EvaluationStatus.COMPLETE and res.value is not None


# 28. Correlation swap
def test_scenario_28_correlation_swap() -> None:
    corr = CorrelationSwapPayoff(
        payoff_id="s28", correlation_strike=D("0.50"), notional=D(10000), currency="USD",
        members=(
            BasketCorrelationMember(asset_id="A", series_key="A"),
            BasketCorrelationMember(asset_id="B", series_key="B"),
        ),
    )
    res = corr.evaluate({"A": [D(100), D(110), D(121), D(133.1)], "B": [D(50), D(55), D(60.5), D(66.55)]})
    assert res.status is EvaluationStatus.COMPLETE and res.value > D(4900)


# 29. LNG physical cargo (quality & quantity adjustments)
def test_scenario_29_lng_physical_cargo() -> None:
    lng = BenchmarkPlusDifferentialPayoff(
        payoff_id="s29", commodity_reference="LNG", quantity=D(3000000), quantity_unit="MMBtu", price_unit="USD/MMBtu", currency="USD",
        benchmark_key="JKM",
        differentials=(
            PriceDifferential.additive(DifferentialCategory.QUALITY, D("0.15"), unit="USD/MMBtu"),
            PriceDifferential.additive(DifferentialCategory.LOCATION, D("0.10"), unit="USD/MMBtu"),
        ),
    )
    # (12.00 + 0.15 + 0.10) * 3,000,000 = 36,750,000
    assert lng.evaluate_physical({"JKM": D("12.00")}).invoice_value == D("36750000.00")


# 30. Copper concentrate agreement (assay & payable metal)
def test_scenario_30_copper_concentrate_payable() -> None:
    pay = PayableContentPhysicalPayoff(
        payoff_id="s30", commodity_reference="CU_CONC", quantity_unit="dmt", currency="USD",
        wet_mass_key="WET", moisture_fraction_key="MOIST", metal_grade_key="CU_PCT", metal_price_key="LME_CU",
        payability_fraction=D("0.965"), treatment_charge_per_dry_unit=D(80), refining_charge_per_payable_unit=D(80),
    )
    # dry = 1000*(1-0.1)=900 dmt; payable = 900*0.30*0.965 = 260.55 t; gross = 260.55*9000 - 900*80 - 260.55*80
    out = pay.evaluate_physical(_ctx({"WET": D(1000), "MOIST": D("0.10"), "CU_PCT": D("0.30"), "LME_CU": D(9000)}))
    assert out is not None and out.invoice_value > D(2000000)


# 31. Provisional physical invoice & subsequent true-up
def test_scenario_31_provisional_invoice_and_true_up() -> None:
    sale = PhysicalSalePayoff(payoff_id="s31_sale", commodity_reference="OIL", quantity_unit="bbl", currency="USD", quantity_key="Q", contract_price=D(75))
    fin = FinalPhysicalPayoff(payoff_id="s31_fin", underlying_physical=sale, commodity_reference="OIL", quantity_unit="bbl", currency="USD")
    tu = TrueUpPhysicalPayoff(payoff_id="s31", final_payoff=fin, side=PhysicalSide.SELLER, currency="USD")
    prior = ProvisionalSettlementEntry(settlement_id="PROV_1", recognised_amount=D(1000000), amount_paid=D(1000000))
    assert tu.evaluate_true_up({"Q": D(14000), "provisional_entries": (prior,)}).obligation_correction == D(50000)


# 32. Gas take-or-pay (minimum purchase shortfall)
def test_scenario_32_gas_take_or_pay() -> None:
    top = TakeOrPayPayoff(
        payoff_id="s32", commodity_reference="GAS", quantity_unit="MMBtu", currency="USD",
        contract_quantity=D(5000), take_or_pay_fraction=D("1.0"), taken_quantity_key="TAKEN", contract_price=D("4.00"),
    )
    # 4200 taken + 800 deficiency * 4.00 -> total payment = 20,000 (deficiency component = 3200)
    out = top.evaluate_physical(_ctx({"TAKEN": D(4200)}))
    assert out is not None and out.invoice_value == D("20000.00")


# 33. Gas swing contract (multiple exercise quantities)
def test_scenario_33_gas_swing_contract() -> None:
    swing = DailySwingPayoff(
        payoff_id="s33", currency="USD", quantity_unit="MMBtu",
        periods=(
            SwingPeriodSpec(period_id="d1", price_key="S1", strike=D(3)),
            SwingPeriodSpec(period_id="d2", price_key="S2", strike=D(3)),
        ),
        daily_constraint=DailySwingConstraint(min_quantity=D(0), max_quantity=D(50)),
        global_constraint=GlobalSwingConstraint(min_cumulative=D(40), max_cumulative=D(80)),
        schedule_key="swing_steps",
    )
    steps = (
        SwingExerciseStep(period_id="d1", quantity=D(40)),
        SwingExerciseStep(period_id="d2", quantity=D(30)),
    )
    assert swing.evaluate({"S1": D(5), "S2": D(6), "swing_steps": steps}).value == D(170)


# 34. Gas storage contract (inventory & dispatch state)
def test_scenario_34_gas_storage_contract() -> None:
    st_pay = StorageMarginPayoff(
        payoff_id="s34", currency="USD", inventory_unit="MMBtu", min_inventory=D(0), max_inventory=D(500), initial_inventory=D(100),
        injection_constraint=InjectionConstraintSpec(max_injection_rate=D(200)),
        withdrawal_constraint=WithdrawalConstraintSpec(max_withdrawal_rate=D(200)),
        periods=(
            StoragePeriodSpec(period_id="m1", price_key="P1"),
            StoragePeriodSpec(period_id="m2", price_key="P2"),
        ),
        dispatch_key="dispatch",
    )
    res = st_pay.evaluate({
        "P1": D(3),
        "P2": D(5),
        "dispatch": (
            StorageDispatchDecision(period_id="m1", injection_quantity=D(100), withdrawal_quantity=D(0)),
            StorageDispatchDecision(period_id="m2", injection_quantity=D(0), withdrawal_quantity=D(150)),
        ),
    })
    assert res.status is EvaluationStatus.COMPLETE and res.outcome_type is PayoffOutcomeType.COMPOSITE
    assert res.component_results[0].value == D(450)
    assert "terminal_inventory=50" in res.diagnostics


# 35. Battery storage contract (power, energy, efficiency)
def test_scenario_35_battery_storage_contract() -> None:
    bat = BatteryDispatchPayoff(
        payoff_id="s35", currency="USD", inventory_unit="MWh", min_inventory=D(0), max_inventory=D(100), initial_inventory=D(0),
        injection_constraint=InjectionConstraintSpec(max_injection_rate=D(100)),
        withdrawal_constraint=WithdrawalConstraintSpec(max_withdrawal_rate=D(100)),
        efficiency=StorageEfficiencySpec(injection_efficiency=D("0.9"), withdrawal_efficiency=D("0.9")),
        periods=(
            StoragePeriodSpec(period_id="h1", price_key="P1"),
            StoragePeriodSpec(period_id="h2", price_key="P2"),
        ),
        dispatch_key="dispatch",
    )
    res = bat.evaluate({
        "P1": D(20),
        "P2": D(80),
        "dispatch": (
            StorageDispatchDecision(period_id="h1", injection_quantity=D(50), withdrawal_quantity=D(0)),
            StorageDispatchDecision(period_id="h2", injection_quantity=D(0), withdrawal_quantity=D(36)),
        ),
    })
    assert res.status is EvaluationStatus.COMPLETE and res.outcome_type is PayoffOutcomeType.COMPOSITE
    assert res.component_results[0].value == D(1880)
    assert "terminal_inventory=5" in res.diagnostics


# 36. Pipeline capacity reservation (capacity-rate dimensions)
def test_scenario_36_pipeline_capacity_reservation() -> None:
    rate = CapacityRateSpec(rate=D(15), capacity_unit="MW", time_basis=CapacityRateTimeBasis.PER_MONTH, currency="EUR")
    cap = ReservationFeePayoff(payoff_id="s36", currency="EUR", capacity_unit="MW", reserved_capacity=D(100), rate_spec=rate, billing_periods=D(3), billing_time_basis=CapacityRateTimeBasis.PER_MONTH)
    assert cap.evaluate({}).value == D(4500)


# 37. Financial transmission right (congestion price difference)
def test_scenario_37_financial_transmission_right() -> None:
    ftr = FinancialTransmissionRightPayoff(
        payoff_id="s37", currency="USD", quantity_unit="MWh", ftr_style=FTRStyle.OBLIGATION,
        intervals=(FTRIntervalSpec(interval_id="H1", source_price_key="SRC", sink_price_key="SNK", quantity=D(100)),),
    )
    assert ftr.evaluate(_ctx({"SRC": D(40), "SNK": D(65)})).value == D(2500)


# 38. Freight forward agreement (index & multiplier)
def test_scenario_38_freight_forward_agreement() -> None:
    ffa = FreightForwardAgreementPayoff(payoff_id="s38", currency="USD", route_rate_keys=("R1", "R2"), agreed_rate=D("10.00"), contract_quantity=D(100000))
    assert ffa.evaluate(_ctx({"R1": D("11.00"), "R2": D("12.00")})).value == D("150000.00")


# 39. Demurrage calculation (operational time conventions)
def test_scenario_39_demurrage_calculation() -> None:
    dem = DemurragePayoff(
        payoff_id="s39", currency="USD", allowed_laytime=D(72), counted_laytime_key="USED_H",
        laytime_unit=LaytimeTimeUnit.HOURS, rate_time_unit=LaytimeTimeUnit.DAYS, demurrage_rate=D(24000),
    )
    assert dem.evaluate(_ctx({"USED_H": D(96)})).value == D(24000)


# 40. HDD option (weather observation payoff)
def test_scenario_40_hdd_option() -> None:
    t1 = create_mean_temperature("T1", station_reference="NYC", value=D(55), unit=TemperatureUnit.FAHRENHEIT, observation_date=date(2027, 1, 1))
    t2 = create_mean_temperature("T2", station_reference="NYC", value=D(50), unit=TemperatureUnit.FAHRENHEIT, observation_date=date(2027, 1, 2))
    t3 = create_mean_temperature("T3", station_reference="NYC", value=D(60), unit=TemperatureUnit.FAHRENHEIT, observation_date=date(2027, 1, 3))
    hdd = HDDPayoff(
        payoff_id="s40", currency="USD", observations_key="TEMPS", base_temperature=D(65),
        base_unit=TemperatureUnit.FAHRENHEIT, methodology=TemperatureMethodology.MIN_MAX_AVERAGE,
        strike=D(20), tick_size=D(100), structure=WeatherPayoffStructure.CALL,
    )
    assert hdd.evaluate(_ctx({"TEMPS": (t1, t2, t3)})).value == D(1000)


# 41. Rainfall digital (parametric threshold)
def test_scenario_41_rainfall_digital() -> None:
    r_hi = create_rainfall_observation("R1", station_reference="ST1", value=D(120), observation_date=date(2027, 5, 1))
    r_lo = create_rainfall_observation("R2", station_reference="ST1", value=D(80), observation_date=date(2027, 5, 2))
    dig = WeatherDigitalPayoff(
        payoff_id="s41", currency="USD", observations_key="RAIN", threshold=D(100),
        payout_amount=D(50000), trigger_direction=WeatherTriggerDirection.ABOVE,
    )
    assert dig.evaluate(_ctx({"RAIN": (r_hi,)})).value == D(50000)
    assert dig.evaluate(_ctx({"RAIN": (r_lo,)})).value == D(0)


# 42. Carbon allowance transfer (entitlement outcome)
def test_scenario_42_carbon_allowance_transfer() -> None:
    eua_id = EnvironmentalUnitIdentity(scheme_id="EU_ETS", registry_id="UNION_REGISTRY", unit_class="EUA", unit="tCO2e", vintage=2027)
    eua = AllowancePayoff(
        payoff_id="s42", currency="EUR", entitlement_identity=eua_id,
        settlement_mode=EnvironmentalSettlementMode.ENTITLEMENT_TRANSFER, allowance_quantity=D(500),
    )
    res = eua.evaluate({})
    assert res.outcome_type is PayoffOutcomeType.ENTITLEMENT and res.quantity == D(500)


# 43. Commodity financing (interest accrual)
def test_scenario_43_commodity_financing_interest() -> None:
    fi = FixedInterestPayoff(payoff_id="s43", currency="USD", principal=D(1000000), fixed_rate=D("0.06"), day_count_convention="ACT/360", accrual_fraction=D("0.5"))
    assert fi.evaluate({}).value == D("30000.000")


# 44. Commodity accumulator (conditional quantity state)
def test_scenario_44_commodity_accumulator() -> None:
    acc = AccumulatorPayoff(
        payoff_id="s44", currency="USD", strike=D(70), knock_out_barrier=D(90), base_quantity=D(100),
        above_strike_multiplier=D(1), below_strike_multiplier=D(2),
        fixings=(AccumulatorFixingSpec(period_id="f1", price_key="S1"), AccumulatorFixingSpec(period_id="f2", price_key="S2")),
    )
    # S1=65 (<70 -> 200*(65-70)=-1000); S2=75 (in [70,90) -> 100*(75-70)=+500) -> net -500
    assert acc.evaluate(_ctx({"S1": D(65), "S2": D(75)})).value == D(-500)


# 45. Target-redemption product (path-dependent termination)
def test_scenario_45_target_redemption_product() -> None:
    tarn = TargetRedemptionPayoff(
        payoff_id="s45", currency="USD", target_amount=D(100), strike=D(70), quantity=D(10),
        periods=(
            TargetPeriodSpec(period_id="p1", price_key="S1"),
            TargetPeriodSpec(period_id="p2", price_key="S2"),
            TargetPeriodSpec(period_id="p3", price_key="S3"),
        ),
    )
    # p1: 10*(76-70)=60; p2: raw 80 truncated to 40 -> total 100 (terminated before p3!)
    assert tarn.evaluate(_ctx({"S1": D(76), "S2": D(78), "S3": D(95)})).value == D(100)


# 46. Commodity-linked note (coupon + redemption + commodity leg components)
def test_scenario_46_commodity_linked_note() -> None:
    cln = CommodityLinkedNotePayoff(
        payoff_id="s46", currency="USD", notional=D(100000),
        redemption_payoff=FixedPayoff(payoff_id="red", amount=D(100000), currency="USD"),
        coupon_payoff=FixedPayoff(payoff_id="cpn", amount=D(5000), currency="USD"),
        commodity_leg_payoff=CallPayoff(payoff_id="gold_call", currency="USD", reference_price_key="GOLD", strike_price=D(2000), quantity=D(50)),
    )
    # 100,000 + 5,000 + 50 * max(2200 - 2000, 0) = 115,000
    assert cln.evaluate(_ctx({"GOLD": D(2200)})).value == D(115000)


# 47. Producer collar (signed multi-leg options)
def test_scenario_47_producer_collar() -> None:
    collar = CollarPayoff(payoff_id="s47", currency="USD", reference_price_key="WTI", floor_strike=D(60), cap_strike=D(90), quantity=D(100), perspective=CollarPerspective.PRODUCER, include_underlying_exposure=True)
    assert collar.evaluate(_ctx({"WTI": D(50)})).value == D(6000)
    assert collar.evaluate(_ctx({"WTI": D(75)})).value == D(7500)
    assert collar.evaluate(_ctx({"WTI": D(110)})).value == D(9000)


# 48. Multi-currency structured supply (currency-specific outcomes preserved separately)
def test_scenario_48_multi_currency_structured_supply() -> None:
    ref = PayoffReference(payoff_id="s48", payoff_type="composite", currency="USD")
    res = build_composite_result(
        payoff_reference=ref,
        components=(
            MonetaryResultComponent(component_id="usd_leg", leg_id="L1", amount=D(100000), currency="USD"),
            MonetaryResultComponent(component_id="eur_leg", leg_id="L2", amount=D(50000), currency="EUR"),
            PhysicalResultComponent(component_id="pwr_leg", leg_id="L3", commodity_reference="POWER", quantity=D(10000), unit="MWh"),
        ),
    )
    assert len(res.components) == 3 and res.currencies == ("USD", "EUR") and "MWh" in res.units


# 49. Historical benchmark revision (knowledge-time consistency)
def test_scenario_49_historical_benchmark_revision() -> None:
    def _snap(price: D, rev: int, kt: datetime) -> ObservationSnapshot:
        entry = SnapshotObservationEntry(
            observation_id=f"obs-rev-{rev}", observable_id="settlement_price", series_key="day",
            value=price, revision_number=rev, knowledge_time=kt,
        )
        return ObservationSnapshot(snapshot_id=f"snap-{rev}", observations=(entry,), knowledge_time=kt, implementation_version="1")

    opt = VanillaPayoff(right="call", strike=D(75), quantity=D(1000))
    ctx_prelim = PayoffContext(effective_at=_T0, knowledge_time=_T0, evaluation_mode=EvaluationMode.REALISED, observation_snapshot=_snap(D(80), 1, _T0))
    ctx_revised = PayoffContext(effective_at=_T0, knowledge_time=_T1, evaluation_mode=EvaluationMode.REALISED, observation_snapshot=_snap(D(83), 2, _T1))
    assert _ENGINE.evaluate(opt, ctx_prelim).components[0].amount == D(5000)
    assert _ENGINE.evaluate(opt, ctx_revised).components[0].amount == D(8000)


# 50. Custom external payoff definition (complete provider socket)
def test_scenario_50_custom_external_payoff_provider_socket() -> None:
    ast = Add(Multiply(ContractParameter("slope"), ObservableValue("JCC")), ContractParameter("const"))
    lng_def = PayoffDefinition(
        payoff_id="CUSTOM.LNG.DES", payoff_type=PayoffType.CUSTOM, version="1.0", currency="USD",
        expression=PayoffExpression(expression_id="lng_des", root=ast),
    )
    provider = CustomPayoffAdapter(provider_id="trading_desk", resolver=lambda pid, ctx: lng_def if pid == "CUSTOM.LNG.DES" else None)
    reg = PayoffRegistry()
    reg.register_provider(provider)
    resolved = reg.get_payoff("CUSTOM.LNG.DES")
    res = _ENGINE.evaluate(resolved, {"JCC": D(80), "slope": D("0.145"), "const": D("0.60")})
    assert res.is_complete and res.components[0].amount == D("12.200")
