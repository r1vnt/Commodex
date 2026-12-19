"""Tests for Section 21 infrastructure capacity observables (`commodex.instruments.observables.capacity`)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import importlib

import pytest

from commodex.instruments.observables.capacity import (
    CapacityAssetKind,
    CapacityCategory,
    CapacityDimensionKind,
    CapacityFirmness,
    OutageKind,
    compute_effective_available_capacity,
    compute_remaining_capacity,
    compute_utilisation_ratio,
    create_available_capacity,
    create_booked_capacity,
    create_confirmed_capacity,
    create_derated_capacity,
    create_generation_capacity,
    create_nominated_capacity,
    create_outage_capacity,
    create_pipeline_capacity,
    create_processing_capacity,
    create_remaining_capacity,
    create_reserved_capacity,
    create_restricted_capacity,
    create_storage_rate_capacity,
    create_storage_stock_capacity,
    create_technical_capacity,
    create_terminal_capacity,
    create_transmission_capacity,
    create_utilised_capacity,
    ensure_matching_capacity_dimension,
    validate_capacity_against_technical,
    validate_capacity_observation,
)

CAPACITY_MODULES = (
    "__init__",
    "types",
    "technical",
    "available",
    "booked",
    "reserved",
    "nominated",
    "utilised",
    "remaining",
    "pipeline",
    "transmission",
    "generation",
    "storage",
    "terminal",
    "processing",
    "outage",
    "derating",
    "restrictions",
    "validation",
)


def test_all_nineteen_capacity_modules_importable() -> None:
    for mod in CAPACITY_MODULES:
        target = (
            "commodex.instruments.observables.capacity"
            if mod == "__init__"
            else f"commodex.instruments.observables.capacity.{mod}"
        )
        assert importlib.import_module(target) is not None


def test_stock_vs_throughput_rate_dimensional_separation() -> None:
    d = date(2027, 6, 1)

    stock_cap = create_storage_stock_capacity("STOR.STOCK", facility_id="CAV_1", value=Decimal("1000000"), unit="MWh", as_of_date=d)
    inj_rate = create_storage_rate_capacity("STOR.INJ", facility_id="CAV_1", value=Decimal("25000"), unit="MWh/d", direction="injection", as_of_date=d)

    assert stock_cap.is_stock_measure is True and stock_cap.is_throughput_rate is False
    assert inj_rate.is_throughput_rate is True and inj_rate.is_stock_measure is False

    # Must strictly refuse mixing stock capacity with throughput-rate capacity!
    with pytest.raises(ValueError, match="Incompatible capacity dimension kinds"):
        ensure_matching_capacity_dimension(stock_cap, inj_rate)
    with pytest.raises(ValueError, match="dimensionally distinct"):
        compute_remaining_capacity(stock_cap, inj_rate, capacity_id="BAD.REM")
    with pytest.raises(ValueError, match="Cannot compute utilisation"):
        compute_utilisation_ratio(inj_rate, stock_cap)

    res = validate_capacity_against_technical(inj_rate, stock_cap)
    assert res.is_valid is False
    assert "STOCK_VS_THROUGHPUT_MISMATCH" in res.error_codes


def test_all_capacity_stages_netting_utilisation_remaining_and_asset_domains() -> None:
    d = date(2027, 6, 1)

    tech = create_technical_capacity("GEN.TECH", asset_id="CCGT_A", value=Decimal("500"), unit="MW", as_of_date=d)
    outage = create_outage_capacity("GEN.OUT", asset_id="CCGT_A", value=Decimal("50"), unit="MW", outage_kind=OutageKind.PLANNED, outage_event_id="REMIT-01")
    derate = create_derated_capacity("GEN.DER", asset_id="CCGT_A", value=Decimal("25"), unit="MW", derating_reason="High ambient temp")
    restr = create_restricted_capacity("GEN.RES", asset_id="CCGT_A", value=Decimal("400"), unit="MW", restriction_type="grid_export_cap")

    # Effective available = min(500 - 50 - 25 = 425, restriction 400) = 400 MW
    eff_avail = compute_effective_available_capacity(
        tech, capacity_id="GEN.AVAIL.EFF", outages=(outage,), deratings=(derate,), restrictions=(restr,)
    )
    assert eff_avail.value == Decimal("400") and eff_avail.category is CapacityCategory.AVAILABLE

    booked = create_booked_capacity("GEN.BOOK", asset_id="CCGT_A", value=Decimal("320"), unit="MW", firmness=CapacityFirmness.FIRM)
    util = create_utilised_capacity("GEN.UTIL", asset_id="CCGT_A", value=Decimal("300"), unit="MW")

    rem = compute_remaining_capacity(eff_avail, booked, capacity_id="GEN.REM")
    assert rem.value == Decimal("80") and rem.category is CapacityCategory.REMAINING
    assert compute_utilisation_ratio(util, eff_avail) == Decimal("0.75")
    assert validate_capacity_against_technical(eff_avail, tech).is_valid is True
    assert validate_capacity_observation(tech).is_valid is True

    # Remaining stage & asset-domain constructors
    assert create_available_capacity("A1", asset_id="X", value=Decimal("100"), unit="MW").category is CapacityCategory.AVAILABLE
    assert create_reserved_capacity("R1", asset_id="X", value=Decimal("40"), unit="MW").category is CapacityCategory.RESERVED
    assert create_nominated_capacity("N1", asset_id="X", value=Decimal("35"), unit="MW").category is CapacityCategory.NOMINATED
    assert create_confirmed_capacity("C1", asset_id="X", value=Decimal("35"), unit="MW").category is CapacityCategory.CONFIRMED
    assert create_remaining_capacity("M1", asset_id="X", value=Decimal("60"), unit="MW").category is CapacityCategory.REMAINING
    assert create_pipeline_capacity("P1", pipeline_id="PIPE_1", value=Decimal("50000"), unit="MWh/d").asset_kind is CapacityAssetKind.PIPELINE
    assert create_transmission_capacity("T1", interconnector_id="IC_1", value=Decimal("1000"), unit="MW").asset_kind is CapacityAssetKind.TRANSMISSION
    assert create_generation_capacity("G1", unit_id="UNIT_1", value=Decimal("400"), unit="MW").asset_kind is CapacityAssetKind.GENERATION
    assert create_terminal_capacity("TM1", terminal_id="LNG_1", value=Decimal("150000"), unit="m^3", dimension_kind=CapacityDimensionKind.STOCK).asset_kind is CapacityAssetKind.TERMINAL
    assert create_processing_capacity("PR1", plant_id="REF_1", value=Decimal("200000"), unit="bbl/d").asset_kind is CapacityAssetKind.PROCESSING
