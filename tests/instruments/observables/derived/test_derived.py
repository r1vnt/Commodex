"""Unit tests for Section 33 — Derived observables (observables/derived/)."""

from __future__ import annotations

import importlib
from datetime import date
from decimal import Decimal

import pytest

from commodex.instruments.observables.derived import (
    DeclarativeExpression,
    DerivedInputValue,
    DerivedObservableDefinition,
    DerivedObservableKind,
    DerivedObservableRegistry,
    derive_basket_value,
    derive_bid_ask_midpoint,
    derive_by_transformation,
    derive_calendar_spread,
    derive_cdd_index,
    derive_clean_spark_margin,
    derive_emissions_intensity,
    derive_hdd_index,
    derive_imbalance,
    derive_inventory_change,
    derive_production_efficiency,
    derive_weighted_average,
    detect_derived_cycles,
    evaluate_declarative_expression,
    evaluate_derived_observable,
    fingerprint_derivation,
    get_derivation_provenance,
    get_derived_dependencies,
    register_custom_observable,
    register_derived_observable,
    register_expression_observable,
    resolve_derived_inputs,
    validate_derived_graph,
    validate_derived_observation,
    validate_expression,
)
from commodex.instruments.observables.transformations import UnitConversionTransformation


def test_all_nineteen_derived_modules_importable() -> None:
    modules = (
        "base",
        "types",
        "expression",
        "dependencies",
        "evaluator",
        "registry",
        "midpoint",
        "spread",
        "basket",
        "weighted_average",
        "degree_days",
        "inventory_balance",
        "imbalance",
        "production_efficiency",
        "emissions_intensity",
        "conversion",
        "custom",
        "validation",
    )
    base = "commodex.instruments.observables.derived"
    pkg = importlib.import_module(base)
    assert hasattr(pkg, "DerivedObservation")
    for mod in modules:
        imported = importlib.import_module(f"{base}.{mod}")
        assert imported is not None


def test_section_33_3_declarative_expressions_dag_cycles_evaluation_and_fingerprinting() -> None:
    # Safe declarative expression validation blocks unsafe constructs
    assert validate_expression("power - gas * heat_rate - carbon * cf").is_valid
    assert not validate_expression("__import__('os').system('echo hi')").is_valid
    assert not validate_expression("power.value + 1").is_valid
    assert evaluate_declarative_expression("max(base - temp, 0)", {"base": Decimal("18"), "temp": Decimal("10")}) == Decimal("8")

    expr = DeclarativeExpression(expression="(bid + ask) / 2")
    assert expr.variables == ("ask", "bid")
    assert expr.evaluate({"bid": Decimal("79"), "ask": Decimal("81")}) == Decimal("80")

    # Multi-stage DAG: mid_power = (bid + ask) / 2 -> clean_spark = mid_power - gas * hr - carbon * cf
    reg = DerivedObservableRegistry()
    register_expression_observable(
        reg,
        derived_id="mid_power",
        input_dependencies=("bid_power", "ask_power"),
        expression="(bid_power + ask_power) / 2",
        output_unit="EUR/MWh",
        output_currency="EUR",
    )
    register_expression_observable(
        reg,
        derived_id="clean_spark",
        input_dependencies=("mid_power", "gas", "carbon"),
        expression="mid_power - gas * hr - carbon * cf",
        parameters={"hr": Decimal("2"), "cf": Decimal("0.4")},
        output_unit="EUR/MWh",
        output_currency="EUR",
    )

    deps = get_derived_dependencies("clean_spark", reg.definitions_snapshot(), transitive=True)
    assert "bid_power" in deps and "ask_power" in deps and "mid_power" in deps

    supplied = {
        "bid_power": DerivedInputValue(observable_id="bid_power", value=Decimal("99"), unit="EUR/MWh", currency="EUR", revision=1),
        "ask_power": DerivedInputValue(observable_id="ask_power", value=Decimal("101"), unit="EUR/MWh", currency="EUR", revision=1),
        "gas": DerivedInputValue(observable_id="gas", value=Decimal("30"), unit="EUR/MWh", currency="EUR", revision=1),
        "carbon": DerivedInputValue(observable_id="carbon", value=Decimal("50"), unit="EUR/tCO2", currency="EUR", revision=1),
    }
    # mid_power = 100; clean_spark = 100 - 30*2 - 50*0.4 = 100 - 60 - 20 = 20
    res = evaluate_derived_observable("clean_spark", registry=reg, supplied_inputs=supplied, as_of_date=date(2026, 6, 1))
    assert res.value == Decimal("20.0")
    assert validate_derived_observation(res).is_valid
    prov = get_derivation_provenance(res)
    assert prov.dependency_order == ("mid_power", "clean_spark")
    assert prov.fingerprint == fingerprint_derivation(
        derived_id=prov.derived_id,
        kind=prov.kind,
        inputs_used=prov.inputs_used,
        parameters_used=prov.parameters_used,
        expression_or_formula=prov.expression_or_formula,
    )

    # Custom callable registration
    register_custom_observable(
        reg,
        derived_id="custom_spread",
        input_dependencies=("gas", "carbon"),
        implementation=lambda inp, params: inp["gas"].value + inp["carbon"].value * params["mult"],
        parameters={"mult": Decimal("0.5")},
        output_unit="EUR/MWh",
        output_currency="EUR",
    )
    cust_res = evaluate_derived_observable("custom_spread", registry=reg, supplied_inputs=supplied)
    assert cust_res.value == Decimal("55.0")

    # Cycle detection blocks circular definitions
    cyc_defs = {
        "A": DerivedObservableDefinition(derived_id="A", kind=DerivedObservableKind.EXPRESSION, input_dependencies=("B",), output_unit="u", expression="B + 1"),
        "B": DerivedObservableDefinition(derived_id="B", kind=DerivedObservableKind.EXPRESSION, input_dependencies=("A",), output_unit="u", expression="A + 1"),
    }
    assert len(detect_derived_cycles(cyc_defs)) >= 1
    assert "CIRCULAR_DERIVED_DEPENDENCY" in validate_derived_graph(cyc_defs).error_codes

    with pytest.raises(ValueError, match="cycle"):
        register_derived_observable(
            reg,
            DerivedObservableDefinition(
                derived_id="self_loop",
                kind=DerivedObservableKind.EXPRESSION,
                input_dependencies=("self_loop",),
                output_unit="u",
                expression="self_loop + 1",
            ),
        )

    # Missing inputs raise KeyError
    with pytest.raises(KeyError, match="Missing required input"):
        resolve_derived_inputs(reg.get("mid_power"), {"bid_power": supplied["bid_power"]})


def test_section_33_1_all_domain_derived_observable_builders() -> None:
    # Bid-ask midpoint
    bid = DerivedInputValue(observable_id="BID", value=Decimal("74.5"), unit="USD/bbl", currency="USD")
    ask = DerivedInputValue(observable_id="ASK", value=Decimal("75.5"), unit="USD/bbl", currency="USD")
    mid = derive_bid_ask_midpoint(bid, ask, derived_id="MID", observation_id="MID-1")
    assert mid.value == Decimal("75.0")

    # Calendar spread & Clean spark margin
    far = DerivedInputValue(observable_id="FAR", value=Decimal("73.0"), unit="USD/bbl", currency="USD")
    cal_sp = derive_calendar_spread(mid_in := DerivedInputValue(observable_id="NEAR", value=Decimal("75.0"), unit="USD/bbl", currency="USD"), far, derived_id="CAL_SP", observation_id="CS-1")
    assert cal_sp.value == Decimal("2.0")

    pwr = DerivedInputValue(observable_id="PWR", value=Decimal("100"), unit="EUR/MWh", currency="EUR")
    gas = DerivedInputValue(observable_id="GAS", value=Decimal("30"), unit="EUR/MWh", currency="EUR")
    carb = DerivedInputValue(observable_id="EUA", value=Decimal("50"), unit="EUR/tCO2", currency="EUR")
    css = derive_clean_spark_margin(
        pwr,
        gas,
        carb,
        derived_id="CSS-1",
        observation_id="CSS-OBS-1",
        efficiency=Decimal("0.5"),
        carbon_emissions_factor=Decimal("0.4"),
        carbon_factor_source="EXT_FACTOR_2026",
    )
    assert css.value == Decimal("20.0")

    # Basket & weighted average
    basket = derive_basket_value(
        {"a": bid, "b": ask},
        {"a": Decimal("0.25"), "b": Decimal("0.75")},
        derived_id="BSK-1",
        observation_id="BSK-OBS-1",
    )
    assert basket.value == Decimal("75.25")
    wavg = derive_weighted_average((bid, ask), derived_id="WAVG", observation_id="WAVG-1")
    assert wavg.value == Decimal("75.0")

    # HDD & CDD indices
    t1 = DerivedInputValue(observable_id="T1", value=Decimal("10"), unit="C")
    t2 = DerivedInputValue(observable_id="T2", value=Decimal("22"), unit="C")
    hdd = derive_hdd_index((t1, t2), derived_id="HDD-IDX", observation_id="HDD-1", base_temperature=Decimal("18"), methodology_reference="MIN_MAX")
    cdd = derive_cdd_index((t1, t2), derived_id="CDD-IDX", observation_id="CDD-1", base_temperature=Decimal("18"), methodology_reference="MIN_MAX")
    assert hdd.value == Decimal("8")
    assert cdd.value == Decimal("4")

    # Inventory change & Imbalance
    inv_open = DerivedInputValue(observable_id="INV_O", value=Decimal("1000"), unit="bbl")
    inv_close = DerivedInputValue(observable_id="INV_C", value=Decimal("850"), unit="bbl")
    assert derive_inventory_change(inv_open, inv_close, derived_id="INV_CHG", observation_id="IC-1").value == Decimal("-150")

    sched = DerivedInputValue(observable_id="SCH", value=Decimal("500"), unit="MWh")
    act = DerivedInputValue(observable_id="ACT", value=Decimal("520"), unit="MWh")
    assert derive_imbalance(sched, act, derived_id="IMB", observation_id="IMB-1").value == Decimal("20")

    # Production efficiency & Emissions intensity & Conversion wrapper
    out_e = DerivedInputValue(observable_id="OUT", value=Decimal("50"), unit="MWh")
    in_e = DerivedInputValue(observable_id="IN", value=Decimal("100"), unit="MWh")
    assert derive_production_efficiency(out_e, in_e, derived_id="EFF", observation_id="EFF-1").value == Decimal("0.5")

    em = DerivedInputValue(observable_id="EM", value=Decimal("200"), unit="tCO2")
    ei = derive_emissions_intensity(
        em,
        out_e,
        derived_id="EI",
        observation_id="EI-1",
        ghg_type="co2",
        measurement_scope="direct_stack",
        methodology_reference="EU_ETS",
    )
    assert ei.value == Decimal("4")
    assert ei.unit == "tCO2/MWh"

    cu_t = DerivedInputValue(observable_id="CU", value=Decimal("9000"), unit="USD/t", currency="USD")
    cu_kg = derive_by_transformation(cu_t, UnitConversionTransformation("USD/kg"), derived_id="CU_KG", observation_id="CK-1")
    assert cu_kg.value == Decimal("9")
    assert validate_derived_observation(cu_kg).is_valid
