"""Tests for typed conversion request objects and ConversionPolicy execution."""
from decimal import Decimal as D
import pytest

import commodex.core.units as u
from commodex.core.units.advanced import (
    GenerationProcess,
    constant_coefficient_liquid_method,
    convert_actual_to_standard_gas_volume,
    convert_heat_content,
    convert_pressure,
)


def test_conversion_policy_defaults_to_strict_and_supports_context_and_overrides():
    assert u.get_conversion_policy() == u.ConversionPolicy.STRICT
    assert u.resolve_conversion_policy() == u.ConversionPolicy.STRICT
    assert u.resolve_conversion_policy(strict=True) == u.ConversionPolicy.STRICT
    assert u.resolve_conversion_policy(strict=False) == u.ConversionPolicy.LEGACY
    assert u.resolve_conversion_policy(policy="research") == u.ConversionPolicy.RESEARCH
    assert u.resolve_conversion_policy(policy=u.ConversionPolicy.LEGACY, strict=False) == u.ConversionPolicy.LEGACY
    assert u.resolve_conversion_policy(policy=u.ConversionPolicy.STRICT, strict=True) == u.ConversionPolicy.STRICT

    with pytest.raises(TypeError):
        u.resolve_conversion_policy(strict="yes")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        u.resolve_conversion_policy(policy=123)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Unknown conversion policy"):
        u.resolve_conversion_policy(policy="permissive")
    with pytest.raises(ValueError, match="Conflicting"):
        u.resolve_conversion_policy(policy=u.ConversionPolicy.RESEARCH, strict=True)
    with pytest.raises(ValueError, match="Conflicting"):
        u.resolve_conversion_policy(policy=u.ConversionPolicy.STRICT, strict=False)

    with u.conversion_policy("research") as active:
        assert active == u.ConversionPolicy.RESEARCH
        assert u.get_conversion_policy() == u.ConversionPolicy.RESEARCH
    assert u.get_conversion_policy() == u.ConversionPolicy.STRICT

    try:
        u.set_conversion_policy(u.ConversionPolicy.LEGACY)
        assert u.get_conversion_policy() == u.ConversionPolicy.LEGACY
    finally:
        u.set_conversion_policy(u.ConversionPolicy.STRICT)


def test_strict_default_blocks_approximations_while_research_and_legacy_unlock_scoped_tiers():
    brent = u.CrudeAssay.brent()
    # 1. Legacy observed_temp rejected in STRICT and RESEARCH, allowed in LEGACY / strict=False
    with pytest.raises(u.StandardsApplicabilityError):
        u.convert(u.Q_(1000, "bbl"), "metric_ton", assay=brent, observed_temp=85.0)
    with u.conversion_policy(u.ConversionPolicy.RESEARCH):
        with pytest.raises(u.StandardsApplicabilityError):
            u.convert(u.Q_(1000, "bbl"), "metric_ton", assay=brent, observed_temp=85.0)
    legacy_mt = u.convert(u.Q_(1000, "bbl"), "metric_ton", assay=brent, observed_temp=85.0, policy=u.ConversionPolicy.LEGACY)
    assert legacy_mt.magnitude > 0

    # 2. Unqualified neutral pressure unit in gauge/abs datum shift rejected in STRICT, allowed in LEGACY
    with pytest.raises(u.MissingReferenceConditionsError):
        convert_pressure(u.Q_(100.0, "psig"), "psi")
    assert convert_pressure(u.Q_(0.0, "psig"), "psi", strict=False).magnitude > 14.0

    # 3. Auto Z-factor rejected in STRICT, allowed in RESEARCH
    with pytest.raises(u.MissingReferenceConditionsError):
        convert_actual_to_standard_gas_volume(u.Q_(100.0, "m^3"), u.Q_(2000.0, "kpaa"), u.Q_(300.0, "K"))
    research_gas = convert_actual_to_standard_gas_volume(
        u.Q_(100.0, "m^3"), u.Q_(2000.0, "kpaa"), u.Q_(300.0, "K"), policy=u.ConversionPolicy.RESEARCH
    )
    assert research_gas.magnitude > 100.0

    # 4. Latent-water NCV approximation rejected in STRICT, allowed in RESEARCH
    hc = u.HeatContentAssay(gcv=u.Q_(D("25"), "MJ/kg"), hydrogen_pct=5.0, moisture_pct=10.0, method="latent_water")
    with pytest.raises(u.StandardsApplicabilityError):
        convert_heat_content(u.Q_(10.0, "kg"), "MJ", assay=hc, basis="lhv")
    assert convert_heat_content(u.Q_(10.0, "kg"), "MJ", assay=hc, basis="lhv", policy=u.ConversionPolicy.RESEARCH).magnitude > 0


def test_all_six_typed_conversion_requests_execute_and_match_convert():
    brent = u.CrudeAssay.brent()

    # 1. PhysicalConversionRequest
    phys_req = u.PhysicalConversionRequest(
        quantity=u.Q_(D("1000"), "bbl"),
        target_unit="metric_ton",
        assay=brent,
        return_metadata=True,
    )
    assert phys_req.resolved_policy == u.ConversionPolicy.STRICT
    phys_res = u.convert(phys_req)
    assert isinstance(phys_res, u.ConversionResult)
    assert phys_res.quantity == phys_req.execute().quantity

    # 2. FinancialConversionRequest
    fin_req = u.FinancialConversionRequest(
        quantity=u.Q_(D("80"), "USD/bbl"),
        target_unit="EUR/metric_ton",
        rates={"USD/EUR": D("0.92")},
        assay=brent,
        quantize_settlement=True,
    )
    fin_res = u.convert(fin_req)
    assert fin_res.units == u.parse_unit("EUR/metric_ton")

    # 3. GasConversionRequest (both reference-volume and calorific energy modes)
    src_ref = u.GasReferenceConditions.from_standard("iso15", compressibility_factor=D("0.998"))
    dst_ref = u.GasReferenceConditions.from_standard("din0", compressibility_factor=D("0.9976"))
    gas_vol_req = u.GasConversionRequest(
        quantity=u.Q_(D("1000"), "Sm3"),
        target_unit="Nm3",
        source_reference=src_ref,
        target_reference=dst_ref,
    )
    assert u.convert(gas_vol_req).magnitude > D("900")

    gas_eng_req = u.GasConversionRequest(
        quantity=u.Q_(D("1000"), "scf"),
        target_unit="MMBtu",
        btu_per_scf=1030.0,
        basis="gcv",
    )
    assert abs(u.convert(gas_eng_req).magnitude - D("1.03")) < D("1e-12")

    # 4. ThermalConversionRequest
    therm_req = u.ThermalConversionRequest(
        quantity=u.Q_(D("10"), "metric_ton"),
        target_unit="MWh",
        assay=u.CoalAssay.api2_cif_ara(),
        basis="lhv",
    )
    assert u.convert(therm_req).magnitude > D("50")

    therm_ab_req = u.ThermalConversionRequest(
        quantity=u.Q_(D("25"), "MJ/kg"),
        target_unit="GJ/metric_ton",
        heat_content=u.HeatContentAssay(ncv=u.Q_(D("25"), "MJ/kg"), basis="AR", moisture_pct=10.0,
                                      moisture_correction_method="latent_water"),
        basis="lhv",
        analytical_basis="DB",
    )
    assert u.convert(therm_ab_req).magnitude > D("25")

    # 5. CustodyTransferRequest
    from commodex.core.units.assays.energy.petroleum import LiquidApplicability
    bounds=LiquidApplicability((u.Q_(0,'degC'),u.Q_(80,'degC')),
        (u.Q_(10000,'Pa'),u.Q_(5000000,'Pa')),(u.Q_(500,'kg/m^3'),u.Q_(1200,'kg/m^3')))
    ct_method = constant_coefficient_liquid_method(product='crude',thermal_expansion=u.Q_(D('.0008'),'1/K'),
        compressibility=u.Q_(D('1e-9'),'1/Pa'),applicability=bounds,source='synthetic measured coefficients')
    ct_state = u.LiquidState(temperature=u.Q_(D("25"), "degC"), absolute_pressure=u.Q_(D("101325"), "paa"))
    ct_spec=u.LiquidProductSpec('declared test crude','crude',
        u.LiquidState(u.Q_(D(15),'degC'),u.Q_(D(101325),'Pa')),u.Q_(D(800),'kg/m^3'))
    ct_req = u.CustodyTransferRequest(
        quantity=u.Q_(D("1000"), "bbl"),
        target_unit="metric_ton",
        assay=ct_spec,
        liquid_method=ct_method,
        liquid_observed_state=ct_state,
    )
    assert u.convert(ct_req).magnitude > 0

    # 6. ProcessingConversionRequest
    proc = GenerationProcess(efficiency=D("0.5"), output_basis="net")
    proc_req = u.ProcessingConversionRequest(
        quantity=u.Q_(D("100"), "MWh_th"),
        target_unit="MWh_e",
        energy_process=proc,
    )
    assert proc_req.resolved_policy == u.ConversionPolicy.STRICT
    assert u.convert(proc_req) == u.Q_(D("50"), "MWh_e")


def test_typed_request_validation_and_dispatcher_argument_guards():
    with pytest.raises(TypeError):
        u.PhysicalConversionRequest(quantity=100, target_unit="kg")  # type: ignore[arg-type]
    with pytest.raises(u.MissingReferenceConditionsError):
        u.GasConversionRequest(
            quantity=u.Q_(10, "Sm3"),
            target_unit="Nm3",
            source_reference=u.GasReferenceConditions.from_standard("iso15"),
        )
    with pytest.raises(u.UnsupportedConversionError):
        u.GasConversionRequest(
            quantity=u.Q_(10, "Sm3"),
            target_unit="Nm3",
            source_reference=u.GasReferenceConditions.from_standard("iso15"),
            target_reference=u.GasReferenceConditions.from_standard("din0"),
            btu_per_scf=1000.0,
        )
    with pytest.raises(u.MissingReferenceConditionsError):
        u.GasConversionRequest(quantity=u.Q_(10, "Sm3"), target_unit="Nm3", gas_conservation="total_gas")
    with pytest.raises(u.MissingReferenceConditionsError):
        u.CustodyTransferRequest(quantity=u.Q_(10, "bbl"), target_unit="m^3", liquid_method=object())  # type: ignore[arg-type]
    with pytest.raises(u.UnsupportedConversionError):
        u.CustodyTransferRequest(
            quantity=u.Q_(10, "bbl"),
            target_unit="m^3",
            liquid_method=object(),  # type: ignore[arg-type]
            liquid_observed_state=object(),  # type: ignore[arg-type]
            observed_temp=20.0,
        )
    with pytest.raises(u.UnsupportedConversionError):
        u.ProcessingConversionRequest(
            quantity=u.Q_(10, "MWh_th"),
            target_unit="MWh_e",
            energy_process=GenerationProcess(efficiency=0.5),
            assay=u.CrudeAssay.brent(),
        )

    req = u.PhysicalConversionRequest(quantity=u.Q_(1, "kg"), target_unit="g")
    assert req.resolved_policy == u.ConversionPolicy.STRICT
    assert u.FinancialConversionRequest(quantity=u.Q_(1, "USD"), target_unit="USD").resolved_policy == u.ConversionPolicy.STRICT
    assert u.GasConversionRequest(quantity=u.Q_(1, "scf"), target_unit="scf").resolved_policy == u.ConversionPolicy.STRICT
    assert u.ThermalConversionRequest(quantity=u.Q_(1, "MJ"), target_unit="kJ").resolved_policy == u.ConversionPolicy.STRICT
    assert u.CustodyTransferRequest(quantity=u.Q_(1, "bbl"), target_unit="liter").resolved_policy == u.ConversionPolicy.STRICT
    with pytest.raises(u.UnsupportedConversionError):
        u.convert(req, "g")
    with pytest.raises(u.UnsupportedConversionError):
        u.convert(req, return_metadata=True)
    with pytest.raises(TypeError, match="target_unit"):
        u.convert(u.Q_(1, "kg"))
