"""Tests for Section 19 production observables (`commodex.instruments.observables.production`)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import importlib

import pytest

from commodex.instruments.observables.production import (
    CurtailmentReason,
    ProductionBasisKind,
    ProductionCategory,
    ProductionMeasurementKind,
    ProductionObservationRegistry,
    compute_availability_factor,
    compute_conversion_efficiency,
    compute_deemed_generation,
    compute_loss_fraction,
    compute_production_shortfall,
    compute_refinery_yield,
    create_agricultural_yield,
    create_available_production,
    create_curtailment_observation,
    create_efficiency_observation,
    create_electricity_generation,
    create_feedstock_consumption,
    create_gas_production,
    create_generation_capacity,
    create_heat_rate_observation,
    create_mining_output,
    create_nameplate_capacity,
    create_oil_production,
    create_plant_output,
    create_processing_output,
    create_production_forecast,
    create_production_loss,
    create_production_rate,
    create_production_volume,
    create_refinery_output,
    ensure_actual_production,
    heat_rate_to_thermal_efficiency,
    thermal_efficiency_to_heat_rate,
    validate_actual_against_capacity,
    validate_production_observation,
)

PRODUCTION_MODULES = (
    "__init__",
    "base",
    "types",
    "generation",
    "extraction",
    "refining",
    "processing",
    "agricultural_yield",
    "plant_output",
    "production_rate",
    "production_volume",
    "consumption",
    "curtailment",
    "availability",
    "efficiency",
    "heat_rate",
    "losses",
    "forecast",
    "validation",
)


def test_all_nineteen_production_modules_importable() -> None:
    for mod in PRODUCTION_MODULES:
        target = (
            "commodex.instruments.observables.production"
            if mod == "__init__"
            else f"commodex.instruments.observables.production.{mod}"
        )
        assert importlib.import_module(target) is not None


def test_actual_vs_forecast_vs_theoretical_capacity_distinction_and_shortfall() -> None:
    d = date(2027, 6, 1)
    issued = datetime(2027, 5, 31, 12, 0, tzinfo=timezone.utc)

    actual_gen = create_electricity_generation(
        "GEN.ACT.1", asset_id="WIND_FARM_A", value=Decimal("180"), unit="MWh", technology="offshore_wind", reference_date=d
    )
    forecast_gen = create_production_forecast(
        "GEN.FCST.1",
        asset_id="WIND_FARM_A",
        commodity="electricity",
        value=Decimal("220"),
        unit="MWh",
        forecast_issued_at=issued,
        category=ProductionCategory.GENERATION,
        percentile="P50",
        reference_date=d,
    )
    cap = create_generation_capacity(
        "GEN.CAP.1", asset_id="WIND_FARM_A", value=Decimal("100"), unit="MW", technology="offshore_wind"
    )
    avail = create_available_production(
        "GEN.AVAIL.1", asset_id="WIND_FARM_A", commodity="electricity", value=Decimal("90"), unit="MW"
    )

    assert actual_gen.is_actual is True
    assert forecast_gen.is_forecast is True
    assert cap.is_theoretical_capacity is True
    assert avail.basis_kind is ProductionBasisKind.AVAILABLE_CAPACITY

    # Guard refuses forecast or theoretical capacity where actual production is required
    assert ensure_actual_production(actual_gen) is actual_gen
    with pytest.raises(ValueError, match="cannot substitute for actual"):
        ensure_actual_production(forecast_gen)
    with pytest.raises(ValueError, match="cannot substitute for actual"):
        ensure_actual_production(cap)
    assert validate_production_observation(forecast_gen, require_actual=True).is_valid is False

    # Shortfall vs forecast = max(0, 220 - 180) = 40 MWh
    sf = compute_production_shortfall(actual_gen, forecast_gen, shortfall_id="SF.1")
    assert sf.shortfall_value == Decimal("40") and sf.unit == "MWh"

    # Availability factor = 90 / 100 = 0.9
    assert compute_availability_factor(avail, cap) == Decimal("0.9")
    assert validate_actual_against_capacity(avail, cap).is_valid is True

    over_rate = create_production_rate("RATE.OVER", asset_id="WIND_FARM_A", commodity="electricity", value=Decimal("110"), unit="MW")
    assert "EXCEEDS_THEORETICAL_CAPACITY" in validate_actual_against_capacity(over_rate, cap).error_codes

    # Curtailment + deemed generation = 180 + 35 = 215 MWh
    curt = create_curtailment_observation(
        "CURT.1", asset_id="WIND_FARM_A", value=Decimal("35"), unit="MWh", reason=CurtailmentReason.GRID_CONGESTION
    )
    deemed = compute_deemed_generation(actual_gen, curt, production_id="DEEMED.1")
    assert deemed.value == Decimal("215") and deemed.basis_kind is ProductionBasisKind.DEEMED


def test_all_section_19_1_production_sectors_efficiency_heat_rate_losses_and_registry() -> None:
    d = date(2027, 6, 1)

    oil = create_oil_production("OIL.1", asset_id="FIELD_A", value=Decimal("50000"), unit="bbl", reference_date=d)
    gas = create_gas_production("GAS.1", asset_id="BASIN_B", value=Decimal("120000"), unit="MMBtu", reference_date=d)
    mine = create_mining_output("MINE.1", asset_id="MINE_C", commodity="copper", value=Decimal("450"), unit="t", reference_date=d)
    ref_in = create_feedstock_consumption("REF.IN", asset_id="REFINERY_1", commodity="crude_oil", value=Decimal("100000"), unit="bbl")
    ref_out = create_refinery_output("REF.OUT", asset_id="REFINERY_1", commodity="gasoline", value=Decimal("45000"), unit="bbl")
    assert compute_refinery_yield(ref_out, ref_in) == Decimal("0.45")

    proc = create_processing_output("PROC.1", asset_id="SMELTER_1", commodity="aluminium", value=Decimal("1200"), unit="t")
    crop = create_agricultural_yield("CROP.1", asset_id="REGION_MIDWEST", commodity="corn", value=Decimal("11.2"), unit="t/ha", crop_year="2027")
    plant = create_plant_output("PLANT.1", asset_id="PLANT_1", commodity="ammonia", value=Decimal("800"), unit="t")
    nameplate = create_nameplate_capacity("CAP.1", asset_id="PLANT_1", commodity="ammonia", value=Decimal("1000"), unit="t/d")
    vol = create_production_volume("VOL.1", asset_id="PLANT_1", commodity="ammonia", value=Decimal("800"), unit="t")

    assert oil.category is ProductionCategory.OIL_PRODUCTION
    assert gas.category is ProductionCategory.GAS_PRODUCTION
    assert mine.category is ProductionCategory.MINING_OUTPUT
    assert proc.category is ProductionCategory.PROCESSING
    assert crop.measurement_kind is ProductionMeasurementKind.YIELD_PER_AREA
    assert plant.is_actual is True and nameplate.is_theoretical_capacity is True and vol.measurement_kind is ProductionMeasurementKind.VOLUME

    # Conversion efficiency & heat rate
    pwr_out = create_electricity_generation("CCGT.OUT", asset_id="CCGT_1", value=Decimal("500"), unit="MWh")
    gas_in = create_feedstock_consumption("CCGT.IN", asset_id="CCGT_1", commodity="natural_gas", value=Decimal("1000"), unit="MWh")
    eff = compute_conversion_efficiency(pwr_out, gas_in, efficiency_id="EFF.1")
    assert eff.efficiency_ratio == Decimal("0.5")
    assert create_efficiency_observation("EFF.DIR", asset_id="CCGT_1", efficiency_ratio=Decimal("0.55")).efficiency_ratio == Decimal("0.55")

    hr = create_heat_rate_observation("HR.1", asset_id="CCGT_1", value=Decimal("2.0"), unit="MWh_th/MWh_e")
    assert heat_rate_to_thermal_efficiency(hr) == Decimal("0.5")
    assert thermal_efficiency_to_heat_rate(Decimal("0.5"), unit="MWh_th/MWh_e") == Decimal("2")

    # Technical losses
    loss = create_production_loss("LOSS.1", asset_id="FIELD_A", commodity="crude_oil", value=Decimal("500"), unit="bbl", loss_type="shrinkage")
    assert compute_loss_fraction(loss, oil) == Decimal("0.01")

    # Registry
    reg = ProductionObservationRegistry()
    reg.add(oil)
    reg.add(gas)
    reg.add(nameplate)
    assert len(reg.list_observations(basis_kind=ProductionBasisKind.ACTUAL)) == 2
    assert len(reg.list_observations(basis_kind=ProductionBasisKind.THEORETICAL_CAPACITY)) == 1
