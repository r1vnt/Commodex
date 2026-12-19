"""Unit tests for Section 25 — Environmental observables (observables/environmental/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.environmental import (
    CarbonCreditCategory,
    CertificateKind,
    ChainOfCustodyModel,
    ComplianceStatus,
    EmissionsFactorRegistry,
    EmissionsScope,
    EnvironmentalCategory,
    EnvironmentalMeasurementContext,
    EnvironmentalObservation,
    EnvironmentalObservationRegistry,
    GreenhouseGasType,
    GwpBasis,
    LifecycleBoundary,
    LifecycleStageEmissions,
    RemovalMethod,
    RenewableEnergySource,
    SustainabilityStatus,
    VerificationStatus,
    compute_emissions_from_activity,
    compute_emissions_intensity,
    convert_ghg_to_co2e,
    create_allowance_balance,
    create_carbon_credit_issuance,
    create_carbon_price_observation,
    create_carbon_removal_observation,
    create_certificate_issuance,
    create_compliance_observation,
    create_emissions_factor_observation,
    create_emissions_intensity_observation,
    create_emissions_observation,
    create_lifecycle_emissions_observation,
    create_renewable_generation_observation,
    create_retirement_observation,
    create_surrender_observation,
    create_sustainability_observation,
    create_verification_observation,
    evaluate_compliance_position,
    reconcile_allowance_balance,
    validate_certificate_against_generation,
    validate_emissions_factor,
    validate_emissions_observation,
    validate_lifecycle_stage_balance,
)
from commodex.instruments.observables.types import ObservationWindow


def _utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def test_all_nineteen_environmental_modules_importable() -> None:
    modules = (
        "base",
        "types",
        "emissions",
        "emissions_intensity",
        "emissions_factor",
        "carbon_prices",
        "allowance_balance",
        "renewable_generation",
        "certificate_issuance",
        "carbon_credit_issuance",
        "sustainability",
        "lifecycle_emissions",
        "carbon_removal",
        "verification",
        "compliance",
        "retirement",
        "surrender",
        "validation",
    )
    base = "commodex.instruments.observables.environmental"
    pkg = importlib.import_module(base)
    assert hasattr(pkg, "EmissionsObservation")
    for mod in modules:
        imported = importlib.import_module(f"{base}.{mod}")
        assert imported is not None


def test_section_25_2_external_emissions_factors_gwp_basis_and_intensity() -> None:
    # Registry starts empty: zero hardcoded universal emissions factors
    ef_reg = EmissionsFactorRegistry()
    assert ef_reg.list_factors() == ()

    # Externally supplied emissions factor with full Section 25.2 context
    gas_factor = create_emissions_factor_observation(
        "EF-GAS-2026-EXT",
        factor_value=Decimal("0.202"),
        emissions_unit="tCO2",
        activity_unit="MWh",
        physical_activity_basis="natural_gas_thermal_input_NCV",
        ghg_type=GreenhouseGasType.CO2,
        measurement_scope=EmissionsScope.DIRECT_STACK,
        measurement_methodology="EU_ETS_MRR_TIER_3",
        emissions_factor_source="EXTERNAL_OPERATOR_LAB_2026",
        commodity_or_fuel="natural_gas",
        scheme_reference="EU_ETS",
        effective_from=date(2026, 1, 1),
        effective_to=date(2026, 12, 31),
        verification_status=VerificationStatus.VERIFIED,
    )
    ef_reg.register(gas_factor)
    assert ef_reg.get("EF-GAS-2026-EXT") == gas_factor
    assert gas_factor.unit_label == "tCO2/MWh"
    assert validate_emissions_factor(gas_factor).is_valid

    # CO2e requires explicit GWP basis
    with pytest.raises(ValueError, match="gwp_basis"):
        create_emissions_observation(
            "EM-BAD-CO2E",
            quantity=Decimal("100"),
            unit="tCO2e",
            ghg_type=GreenhouseGasType.CO2E,
            measurement_scope=EmissionsScope.SCOPE_1,
            measurement_methodology="GHG_PROTOCOL",
            gwp_basis=GwpBasis.NOT_APPLICABLE,
        )

    # Calculate CO2 emissions from physical activity using external factor
    period = ObservationWindow(start=_utc(2026, 1, 1), end=_utc(2026, 2, 1))
    co2_obs = compute_emissions_from_activity(
        emissions_id="EM-CCGT-JAN",
        activity_quantity=Decimal("10000"),
        activity_unit="MWh",
        emissions_factor=gas_factor,
        measurement_period=period,
        facility_or_entity_id="CCGT-PLANT-1",
    )
    assert co2_obs.quantity == Decimal("2020.000")
    assert co2_obs.emissions_factor_source == "EXTERNAL_OPERATOR_LAB_2026"
    assert co2_obs.measurement_methodology == "EU_ETS_MRR_TIER_3"

    # Explicit external GWP conversion: CH4 -> CO2e using supplied AR6 multiplier
    ch4_obs = create_emissions_observation(
        "EM-CH4-1",
        quantity=Decimal("10"),
        unit="t",
        ghg_type=GreenhouseGasType.CH4,
        measurement_scope=EmissionsScope.SCOPE_1,
        measurement_methodology="OGMP_2_0",
        verification_status=VerificationStatus.VERIFIED,
        scheme_reference="EU_METHANE_REG",
        registry_reference="REG-001",
    )
    co2e_obs = convert_ghg_to_co2e(
        ch4_obs,
        emissions_id="EM-CH4-CO2E-1",
        gwp_multiplier=Decimal("29.8"),
        gwp_basis=GwpBasis.IPCC_AR6_100Y,
        gwp_source="IPCC_AR6_TABLE_7_SM_7",
    )
    assert co2e_obs.quantity == Decimal("298.0")
    assert co2e_obs.ghg_type is GreenhouseGasType.CO2E
    assert co2e_obs.gwp_basis is GwpBasis.IPCC_AR6_100Y
    assert validate_emissions_observation(co2e_obs, require_verified=True, require_scheme_and_registry=True).is_valid

    # Emissions intensity
    intensity = compute_emissions_intensity(
        co2_obs,
        intensity_id="EI-CCGT-JAN",
        activity_quantity=Decimal("5000"),
        activity_unit="MWh",
        physical_activity_basis="net_electricity_generated",
        commodity="power",
    )
    assert intensity.intensity_value == Decimal("0.404")
    direct_ei = create_emissions_intensity_observation(
        "EI-DIRECT",
        intensity_value=Decimal("0.404"),
        emissions_unit="tCO2",
        activity_unit="MWh",
        physical_activity_basis="net_electricity_generated",
        ghg_type=GreenhouseGasType.CO2,
        measurement_scope=EmissionsScope.DIRECT_STACK,
        measurement_methodology="EU_ETS_MRR",
    )
    assert direct_ei.unit_label == "tCO2/MWh"


def test_section_25_1_prices_allowances_certificates_credits_sustainability_lca_and_compliance() -> None:
    period = ObservationWindow(start=_utc(2026, 3, 1), end=_utc(2026, 4, 1))

    # Base observation & registry with full 10-field context
    ctx = EnvironmentalMeasurementContext(
        ghg_type=GreenhouseGasType.CO2E,
        measurement_scope=EmissionsScope.WELL_TO_WAKE,
        measurement_period=period,
        measurement_methodology="FUEL_EU_MARITIME",
        emissions_factor_source="EXT_FACTOR_DB_2026",
        gwp_basis=GwpBasis.IPCC_AR6_100Y,
        scheme_reference="EU_ETS",
        registry_reference="UNION_REGISTRY_ACC_1",
        verification_status=VerificationStatus.REASONABLE_ASSURANCE,
        physical_activity_basis="per_MJ_bunker_fuel",
    )
    env_obs = EnvironmentalObservation(
        observation_id="ENV-1",
        category=EnvironmentalCategory.EMISSIONS_INTENSITY,
        value=Decimal("88.5"),
        unit="gCO2e/MJ",
        context=ctx,
    )
    reg = EnvironmentalObservationRegistry()
    reg.add(env_obs)
    assert len(reg.list_observations(scheme_reference="EU_ETS")) == 1

    # Carbon price & allowance balance reconciliation
    c_price = create_carbon_price_observation(
        "CP-EUA-DEC26",
        scheme_reference="EU_ETS",
        price=Decimal("74.50"),
        currency="EUR",
        quotation_unit="tCO2e",
        compliance_period="2026",
    )
    assert c_price.currency == "EUR"

    open_bal = create_allowance_balance(
        "BAL-OPEN",
        account_reference="ACC-1",
        scheme_reference="EU_ETS",
        registry_reference="UNION_REGISTRY",
        quantity=Decimal("10000"),
    )
    close_bal = create_allowance_balance(
        "BAL-CLOSE",
        account_reference="ACC-1",
        scheme_reference="EU_ETS",
        registry_reference="UNION_REGISTRY",
        quantity=Decimal("7500"),
    )
    bal_rec = reconcile_allowance_balance(
        open_bal,
        close_bal,
        allocated=Decimal("2000"),
        acquired=Decimal("500"),
        surrendered=Decimal("5000"),
    )
    assert bal_rec.is_reconciled is True
    assert bal_rec.variance == Decimal("0")

    # Renewable generation & certificate issuance validation
    ren_gen = create_renewable_generation_observation(
        "GEN-WIND-1",
        facility_id="WIND-FARM-NORTH",
        energy_source=RenewableEnergySource.OFFSHORE_WIND,
        metered_quantity=Decimal("1000"),
        eligible_quantity=Decimal("980"),
        unit="MWh",
        measurement_period=period,
    )
    cert_ok = create_certificate_issuance(
        "CERT-1",
        certificate_kind=CertificateKind.GUARANTEE_OF_ORIGIN,
        scheme_reference="AIB_EECS",
        registry_reference="REG-NL",
        issued_quantity=Decimal("980"),
        facility_id="WIND-FARM-NORTH",
    )
    assert validate_certificate_against_generation(cert_ok, ren_gen).is_valid

    cert_over = create_certificate_issuance(
        "CERT-OVER",
        certificate_kind=CertificateKind.GUARANTEE_OF_ORIGIN,
        scheme_reference="AIB_EECS",
        registry_reference="REG-NL",
        issued_quantity=Decimal("1005"),
        facility_id="WIND-FARM-NORTH",
    )
    over_res = validate_certificate_against_generation(cert_over, ren_gen)
    assert not over_res.is_valid
    assert "CERTIFICATES_EXCEED_GENERATION" in over_res.error_codes

    # Carbon credit issuance, carbon removal, verification
    credit = create_carbon_credit_issuance(
        "CC-1",
        project_id="PROJ-DAC-01",
        scheme_reference="EXT_CDR_STANDARD",
        registry_reference="CDR-REG-1",
        issued_quantity=Decimal("500"),
        credit_category=CarbonCreditCategory.REMOVAL,
        measurement_methodology="CDR_METH_V2",
        vintage_year=2026,
        has_corresponding_adjustment=True,
    )
    removal = create_carbon_removal_observation(
        "REM-1",
        project_id="PROJ-DAC-01",
        removal_method=RemovalMethod.DIRECT_AIR_CAPTURE,
        gross_removed_quantity=Decimal("550"),
        net_removed_quantity=Decimal("500"),
        measurement_methodology="CDR_METH_V2",
        durability_years=1000,
        verification_status=VerificationStatus.VERIFIED,
    )
    verif = create_verification_observation(
        "VER-1",
        target_observation_reference="REM-1",
        verifier_reference="ACCREDITED_VERIFIER_A",
        verification_status=VerificationStatus.REASONABLE_ASSURANCE,
        verified_at=_utc(2026, 4, 5),
        verified_quantity=Decimal("500"),
        unit="tCO2",
    )
    assert credit.has_corresponding_adjustment is True
    assert removal.durability_years == 1000
    assert verif.verification_status is VerificationStatus.REASONABLE_ASSURANCE

    # Sustainability & lifecycle emissions
    sust = create_sustainability_observation(
        "SUST-1",
        commodity="SAF",
        scheme_reference="ISCC_EU",
        sustainability_status=SustainabilityStatus.CERTIFIED,
        chain_of_custody=ChainOfCustodyModel.MASS_BALANCE,
        ghg_savings_pct=Decimal("82.5"),
        valid_from=date(2026, 1, 1),
        valid_to=date(2026, 12, 31),
    )
    assert sust.is_valid_on(date(2026, 6, 15)) is True
    assert sust.is_valid_on(date(2027, 1, 1)) is False

    stages = (
        LifecycleStageEmissions(stage_name="upstream", value=Decimal("12.5"), unit="kgCO2e/MMBtu"),
        LifecycleStageEmissions(stage_name="liquefaction", value=Decimal("8.0"), unit="kgCO2e/MMBtu"),
        LifecycleStageEmissions(stage_name="shipping", value=Decimal("4.5"), unit="kgCO2e/MMBtu"),
    )
    lca = create_lifecycle_emissions_observation(
        "LCA-LNG-1",
        commodity="LNG",
        unit="kgCO2e/MMBtu",
        boundary=LifecycleBoundary.WELL_TO_TANK,
        measurement_methodology="GIIGNL_MRV",
        stages=stages,
    )
    assert lca.total_emissions == Decimal("25.0")
    assert validate_lifecycle_stage_balance(lca).is_valid

    # Compliance, retirement, and surrender
    ret = create_retirement_observation(
        "RET-1",
        scheme_reference="AIB_EECS",
        registry_reference="REG-NL",
        retired_quantity=Decimal("500"),
        unit="certificate",
        retired_at=_utc(2026, 4, 10),
        beneficiary_reference="CORP_BUYER_A",
    )
    surr = create_surrender_observation(
        "SURR-1",
        entity_or_installation_id="INST-001",
        scheme_reference="EU_ETS",
        registry_reference="UNION_REGISTRY",
        compliance_period="2025",
        surrendered_quantity=Decimal("4500"),
        surrendered_at=_utc(2026, 4, 20),
    )
    comp = create_compliance_observation(
        "COMP-1",
        entity_or_installation_id="INST-001",
        scheme_reference="EU_ETS",
        compliance_period="2025",
        obligated_quantity=Decimal("5000"),
        surrendered_quantity=surr.surrendered_quantity,
        compliance_status=ComplianceStatus.DEFICIT,
    )
    summary = evaluate_compliance_position(comp)
    assert summary.shortfall == Decimal("500")
    assert summary.surplus == Decimal("0")
    assert ret.is_irreversible is True
