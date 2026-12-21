"""Synthetic processing payoff tests."""
from __future__ import annotations
from datetime import datetime, timezone
from decimal import Decimal
from commodex.instruments.payoffs.context import ExerciseDecision, PayoffContext
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus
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


UTC = timezone.utc


def _ctx(values: dict[str, object], *, decisions: tuple[ExerciseDecision, ...] = ()) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
        knowledge_time=datetime(2026, 7, 1, 12, 0, tzinfo=UTC),
        hypothetical_observations=values,
        exercise_decisions=decisions,
    )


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
