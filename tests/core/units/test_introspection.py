"""Conversion route introspection, required-metadata discovery, and failure explanation tests."""
from __future__ import annotations

from decimal import Decimal as D
import pytest

import commodex.core.units as u
from commodex.core.units.advanced import (
    GenerationProcess,
    discover_required_metadata,
    explain_conversion,
    inspect_conversion_route,
)


def test_discover_required_metadata_across_physical_and_financial_routes():
    # Exact dimensional scaling needs no extra metadata
    assert discover_required_metadata("kg", "metric_ton") == ()
    # Currency vs non-currency returns empty metadata (inconvertible)
    assert discover_required_metadata("USD", "kg") == ()

    # Cross-currency + volume/mass requires both FX rates and density assay
    params = [m.parameter for m in discover_required_metadata("USD / bbl", "EUR / metric_ton")]
    assert params == ["rates", "assay"]

    # Gauge <-> absolute pressure discovers optional p_atm
    p_meta = discover_required_metadata("psig", "psia")
    assert len(p_meta) == 1 and p_meta[0].parameter == "p_atm" and not p_meta[0].required

    # Ore basis transitions
    assert [m.parameter for m in discover_required_metadata("wmt", "dmt")] == ["moisture_fraction"]
    assert [m.parameter for m in discover_required_metadata("dmt", "contained_metal_tonne")] == ["grade"]
    assert [m.parameter for m in discover_required_metadata("wmt", "payable_metal_tonne")] == ["moisture_fraction", "assay"]

    # Thermal <-> electrical energy role crossing
    assert [m.parameter for m in discover_required_metadata("MWh_th", "MWh_e")] == ["energy_process"]

    # Gas metering reference conditions
    assert [m.parameter for m in discover_required_metadata("Sm3", "Nm3")] == ["source_reference", "target_reference"]

    # Fuel <-> energy & mass <-> mole
    fuel_meta = discover_required_metadata("metric_ton", "MWh_th")
    assert [m.parameter for m in fuel_meta] == ["assay", "basis"]
    assert [m.parameter for m in discover_required_metadata("kg", "mol")] == ["assay"]


def test_explain_conversion_diagnoses_invalid_nonfungible_missing_and_policy_blocks():
    # 1. Invalid unit expression
    bad_u = explain_conversion("not_a_real_unit_xyz", "kg")
    assert not bad_u.convertible

    # 2. Non-fungible regulatory allowances (EUA vs UKA)
    cert = explain_conversion("EUA", "UKA")
    assert not cert.convertible
    assert cert.error_code == "IncompatibleCommodityError"
    assert "non-fungible" in cert.summary

    # 3. Currency vs physical quantity without price
    ccy = explain_conversion("USD", "oil_barrel")
    assert not ccy.convertible
    assert ccy.error_code == "UnsupportedConversionError"

    # 4. Missing required assay metadata
    no_assay = explain_conversion("bbl", "metric_ton")
    assert not no_assay.convertible
    assert "assay" in no_assay.missing_metadata

    # 5. Legacy observed_temp shortcut blocked under STRICT policy
    strict_vcf = explain_conversion("bbl", "metric_ton", assay=u.CrudeAssay.brent(), observed_temp=D(80))
    assert not strict_vcf.convertible
    assert strict_vcf.error_code == "StandardsApplicabilityError"

    # 6. Supported conversion with assay
    ok = explain_conversion(u.Q_(D(10), "bbl"), u.parse_unit("metric_ton"), assay=u.CrudeAssay.brent())
    assert ok.convertible
    assert ok.error_code is None


def test_inspect_conversion_route_returns_complete_plan_for_supported_and_blocked_routes():
    supported = inspect_conversion_route("bbl", "metric_ton", assay=u.CrudeAssay.brent())
    assert supported.supported
    assert supported.classification == "assay_dependent"
    assert len(supported.steps) >= 1
    assert supported.missing_metadata == ()

    blocked = inspect_conversion_route("MWh_th", "MWh_e")
    assert not blocked.supported
    assert blocked.missing_metadata == ("energy_process",)

    gen_ok = inspect_conversion_route("MWh_th", "MWh_e", energy_process=GenerationProcess(efficiency=D("0.5")))
    assert gen_ok.supported
