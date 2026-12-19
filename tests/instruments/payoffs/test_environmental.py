"""Unit tests for Section 25 — Environmental Payoffs (payoffs/environmental/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.environmental import (
    CarbonCreditCategory,
    CertificateKind,
    EmissionsScope,
    GreenhouseGasType,
    GwpBasis,
    RemovalMethod,
    SustainabilityStatus,
    VerificationStatus,
    create_carbon_price_observation,
    create_compliance_observation,
    create_emissions_intensity_observation,
    create_emissions_observation,
    create_retirement_observation,
    create_sustainability_observation,
)
from commodex.instruments.payoffs.context import PayoffContext
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus, PayoffOutcomeType, PayoffRight
from commodex.instruments.payoffs.environmental import (
    AllowancePayoff,
    CarbonLinkedSupplyPayoff,
    CarbonOffsetPayoff,
    CarbonPricePayoff,
    CarbonSpreadPayoff,
    CertificateTransferPayoff,
    ComplianceShortfallPayoff,
    EligibilityAdjustmentPayoff,
    EmissionsCostPayoff,
    EmissionsIntensityPayoff,
    EnvironmentalSettlementMode,
    EnvironmentalUnitIdentity,
    ExternalEligibilityStatus,
    RenewableCertificatePayoff,
    RenewableFuelCreditPayoff,
    RetirementActionKind,
    RetirementPayoff,
    SustainabilityPremiumPayoff,
    ensure_environmental_fungibility,
    validate_environmental_payoff,
)

UTC = timezone.utc

EUA_2026 = EnvironmentalUnitIdentity(
    scheme_id="EU_ETS", registry_id="UNION_REGISTRY", unit_class="EUA", unit="tCO2e", vintage=2026
)
UKA_2026 = EnvironmentalUnitIdentity(
    scheme_id="UK_ETS", registry_id="UK_REGISTRY", unit_class="UKA", unit="tCO2e", vintage=2026
)
VCU_2026 = EnvironmentalUnitIdentity(
    scheme_id="VERRA_VCS", registry_id="VERRA_REGISTRY", unit_class="VCU", unit="tCO2e", vintage=2026
)
EU_GO_2026 = EnvironmentalUnitIdentity(
    scheme_id="AIB_EECS",
    registry_id="EECS_REGISTRY",
    unit_class="GO_WIND",
    unit="MWh",
    vintage=2026,
    certificate_kind=CertificateKind.GUARANTEE_OF_ORIGIN,
)
US_REC_2026 = EnvironmentalUnitIdentity(
    scheme_id="US_REC",
    registry_id="MRETS",
    unit_class="REC_WIND",
    unit="MWh",
    vintage=2026,
    certificate_kind=CertificateKind.REC,
)
RIN_D4_2026 = EnvironmentalUnitIdentity(
    scheme_id="US_RFS",
    registry_id="EPA_EMTS",
    unit_class="RIN_D4",
    unit="RIN",
    vintage=2026,
    certificate_kind=CertificateKind.RIN,
)


def _ctx(values: dict[str, object]) -> PayoffContext:
    return PayoffContext(
        evaluation_mode=EvaluationMode.SCENARIO,
        effective_at=datetime(2026, 10, 1, 12, 0, tzinfo=UTC),
        knowledge_time=datetime(2026, 10, 1, 12, 0, tzinfo=UTC),
        hypothetical_observations=values,
    )


@pytest.mark.parametrize(
    "module_name",
    [
        "commodex.instruments.payoffs.environmental",
        "commodex.instruments.payoffs.environmental.base",
        "commodex.instruments.payoffs.environmental.allowance",
        "commodex.instruments.payoffs.environmental.offset",
        "commodex.instruments.payoffs.environmental.carbon_price",
        "commodex.instruments.payoffs.environmental.carbon_spread",
        "commodex.instruments.payoffs.environmental.emissions_cost",
        "commodex.instruments.payoffs.environmental.emissions_intensity",
        "commodex.instruments.payoffs.environmental.compliance_shortfall",
        "commodex.instruments.payoffs.environmental.renewable_certificate",
        "commodex.instruments.payoffs.environmental.renewable_fuel_credit",
        "commodex.instruments.payoffs.environmental.certificate_transfer",
        "commodex.instruments.payoffs.environmental.eligibility_adjustment",
        "commodex.instruments.payoffs.environmental.retirement",
        "commodex.instruments.payoffs.environmental.sustainability_premium",
        "commodex.instruments.payoffs.environmental.validation",
    ],
)
def test_all_16_environmental_modules_importable(module_name: str) -> None:
    assert importlib.import_module(module_name) is not None


def test_non_fungibility_carbon_price_allowance_offset_and_spread() -> None:
    # Strict non-fungibility despite shared mass (tCO2e) or energy (MWh) dimensions
    with pytest.raises(ValueError, match="Non-fungible"):
        ensure_environmental_fungibility(EUA_2026, UKA_2026)
    with pytest.raises(ValueError, match="Non-fungible"):
        ensure_environmental_fungibility(EUA_2026, VCU_2026)
    with pytest.raises(ValueError, match="Non-fungible"):
        ensure_environmental_fungibility(EU_GO_2026, US_REC_2026)

    # Carbon price difference with CarbonPriceObservation
    px_obs = create_carbon_price_observation(
        "EUA-PX-1", scheme_reference="EU_ETS", price=Decimal("85"), currency="EUR"
    )
    cp = CarbonPricePayoff(
        payoff_id="env.eua.fwd",
        currency="EUR",
        entitlement_identity=EUA_2026,
        carbon_price_key="EUA_PX",
        strike_price=Decimal("75"),
        quantity=Decimal("1000"),
    )
    assert cp.evaluate(_ctx({"EUA_PX": px_obs})).value == Decimal("10000")
    assert validate_environmental_payoff(cp).is_valid

    # Scheme mismatch on CarbonPriceObservation is rejected
    uka_px = create_carbon_price_observation(
        "UKA-PX-1", scheme_reference="UK_ETS", price=Decimal("50"), currency="EUR"
    )
    with pytest.raises(ValueError, match="scheme"):
        cp.evaluate(_ctx({"EUA_PX": uka_px}))

    # Allowance transfer rejects delivering UKA against an EUA contract
    alw = AllowancePayoff(
        payoff_id="env.eua.transfer",
        currency="EUR",
        entitlement_identity=EUA_2026,
        settlement_mode=EnvironmentalSettlementMode.COMPOSITE,
        allowance_quantity=Decimal("500"),
        contract_price=Decimal("80"),
        delivered_identity_key="DEL_ID",
    )
    r_alw = alw.evaluate(_ctx({"DEL_ID": EUA_2026}))
    assert r_alw.outcome_type is PayoffOutcomeType.COMPOSITE
    assert r_alw.value == Decimal("40000")
    with pytest.raises(ValueError, match="Non-fungible"):
        alw.evaluate(_ctx({"DEL_ID": UKA_2026}))

    # Carbon Offset enforces verification status
    off = CarbonOffsetPayoff(
        payoff_id="env.vcu.cdr",
        currency="USD",
        entitlement_identity=VCU_2026,
        credit_category=CarbonCreditCategory.REMOVAL,
        removal_method=RemovalMethod.BIOCHAR,
        credit_quantity=Decimal("200"),
        price_per_credit=Decimal("120"),
        verification_status_key="VER",
        require_verified=True,
    )
    assert off.evaluate(_ctx({"VER": VerificationStatus.VERIFIED})).value == Decimal("24000")
    with pytest.raises(ValueError, match="require_verified"):
        off.evaluate(_ctx({"VER": VerificationStatus.UNVERIFIED}))

    # Carbon Spread rejects cross-scheme unless explicit_cross_scheme_spread=True
    with pytest.raises(ValueError, match="Non-fungible"):
        CarbonSpreadPayoff(
            payoff_id="env.spread.bad",
            currency="EUR",
            leg_1_identity=EUA_2026,
            leg_2_identity=UKA_2026,
            leg_1_price_key="P_EUA",
            leg_2_price_key="P_UKA",
        )
    spread = CarbonSpreadPayoff(
        payoff_id="env.spread.eua_uka",
        currency="EUR",
        leg_1_identity=EUA_2026,
        leg_2_identity=UKA_2026,
        leg_1_price_key="P_EUA",
        leg_2_price_key="P_UKA",
        strike_spread=Decimal("20"),
        quantity=Decimal("1000"),
        option_type=PayoffRight.CALL,
        explicit_cross_scheme_spread=True,
    )
    # 1000 * max(85 - 55 - 20, 0) = 10,000 EUR
    assert spread.evaluate(_ctx({"P_EUA": Decimal("85"), "P_UKA": Decimal("55")})).value == Decimal("10000")


def test_emissions_cost_carbon_linked_supply_and_emissions_intensity() -> None:
    # C_CO2 = E * P_CO2 with EmissionsObservation and 20% free allocation
    em_obs = create_emissions_observation(
        "EM-1",
        quantity=Decimal("1000"),
        unit="tCO2e",
        ghg_type=GreenhouseGasType.CO2E,
        gwp_basis=GwpBasis.IPCC_AR6_100Y,
        measurement_scope=EmissionsScope.SCOPE_1,
        measurement_methodology="CEMS",
    )
    ec = EmissionsCostPayoff(
        payoff_id="env.em.cost",
        currency="EUR",
        emissions_quantity_key="EM_OBS",
        carbon_price_key="P_EUA",
        free_allocation_fraction=Decimal("0.20"),
    )
    # Net emissions = 800 tCO2e * 75 EUR = 60,000 EUR
    assert ec.evaluate(_ctx({"EM_OBS": em_obs, "P_EUA": Decimal("75")})).value == Decimal("60000.00")

    # Carbon-linked physical supply: 500 t steel * 700 EUR/t + 500 * 1.8 tCO2e/t * 80 EUR * 50% pass-through
    # Commodity = 350,000; Carbon = 36,000 => 386,000 EUR
    cls = CarbonLinkedSupplyPayoff(
        payoff_id="env.supply.steel",
        currency="EUR",
        commodity_quantity_key="Q_STEEL",
        fixed_commodity_price=Decimal("700"),
        emissions_factor=Decimal("1.8"),
        carbon_price_key="P_EUA",
        carbon_pass_through_fraction=Decimal("0.50"),
    )
    assert cls.evaluate(_ctx({"Q_STEEL": Decimal("500"), "P_EUA": Decimal("80")})).value == Decimal("386000.000")

    # Emissions intensity: benchmark 0.40 tCO2e/MWh, observed 0.30 => cleaner by 0.10 * 1000 MWh * 80 EUR = +8,000 EUR
    int_obs = create_emissions_intensity_observation(
        "INT-1",
        intensity_value=Decimal("0.30"),
        emissions_unit="tCO2e",
        activity_unit="MWh",
        physical_activity_basis="net_electricity_generation",
        ghg_type=GreenhouseGasType.CO2E,
        gwp_basis=GwpBasis.IPCC_AR6_100Y,
        measurement_scope=EmissionsScope.SCOPE_1,
        measurement_methodology="VERIFIED_CEMS",
    )
    eip = EmissionsIntensityPayoff(
        payoff_id="env.intensity",
        currency="EUR",
        activity_quantity_key="GEN_MWH",
        observed_intensity_key="INT_OBS",
        benchmark_intensity=Decimal("0.40"),
        price_per_intensity_unit=Decimal("80"),
    )
    assert eip.evaluate(_ctx({"GEN_MWH": Decimal("1000"), "INT_OBS": int_obs})).value == Decimal("8000.00")


def test_compliance_shortfall_certificates_fuel_credits_transfer_eligibility_retirement_and_sustainability() -> None:
    # Compliance shortfall requires externally supplied obligation & penalty rate (never hardcoded)
    with pytest.raises(ValueError, match="penalty_rate"):
        ComplianceShortfallPayoff(
            payoff_id="env.comp.no_pen",
            currency="EUR",
            entitlement_identity=EUA_2026,
            compliance_observation_key="COMP_OBS",
        )
    comp_obs = create_compliance_observation(
        "COMP-2026",
        entity_or_installation_id="PLANT-A",
        scheme_reference="EU_ETS",
        compliance_period="2026",
        obligated_quantity=Decimal("10000"),
        surrendered_quantity=Decimal("8500"),
    )
    comp = ComplianceShortfallPayoff(
        payoff_id="env.comp.eua",
        currency="EUR",
        entitlement_identity=EUA_2026,
        compliance_observation_key="COMP_OBS",
        penalty_rate=Decimal("100"),  # Externally supplied statutory penalty
        make_good_surrender_required=True,
    )
    r_comp = comp.evaluate(_ctx({"COMP_OBS": comp_obs}))
    assert r_comp.outcome_type is PayoffOutcomeType.COMPOSITE
    assert r_comp.quantity == Decimal("1500")
    assert r_comp.value == Decimal("-150000")

    # Renewable certificate (EU GO) generation-linked + non-fungibility vs US REC
    go_payoff = RenewableCertificatePayoff(
        payoff_id="env.go.wind",
        currency="EUR",
        entitlement_identity=EU_GO_2026,
        settlement_mode=EnvironmentalSettlementMode.COMPOSITE,
        generation_quantity_key="GEN_MWH",
        certificate_price=Decimal("4.50"),
        delivered_identity_key="CERT_ID",
    )
    assert go_payoff.evaluate(_ctx({"GEN_MWH": Decimal("10000"), "CERT_ID": EU_GO_2026})).value == Decimal("45000.00")
    with pytest.raises(ValueError, match="Non-fungible"):
        go_payoff.evaluate(_ctx({"GEN_MWH": Decimal("10000"), "CERT_ID": US_REC_2026}))

    # Renewable fuel credit (EPA RIN D4): 100,000 gal biodiesel * 1.5 RINs/gal = 150,000 RINs * 0.80 USD = 120,000 USD
    rin = RenewableFuelCreditPayoff(
        payoff_id="env.rin.d4",
        currency="USD",
        entitlement_identity=RIN_D4_2026,
        fuel_volume_key="GAL_BIODIESEL",
        equivalence_factor=Decimal("1.5"),
        credit_price=Decimal("0.80"),
    )
    r_rin = rin.evaluate(_ctx({"GAL_BIODIESEL": Decimal("100000")}))
    assert r_rin.quantity == Decimal("150000.0")
    assert r_rin.value == Decimal("120000.000")

    # Pure registry certificate transfer
    xfer = CertificateTransferPayoff(
        payoff_id="env.xfer.go",
        currency="EUR",
        entitlement_identity=EU_GO_2026,
        transfer_quantity=Decimal("2500"),
        delivered_identity_key="DEL_GO",
    )
    r_xf = xfer.evaluate(_ctx({"DEL_GO": EU_GO_2026}))
    assert r_xf.outcome_type is PayoffOutcomeType.ENTITLEMENT
    assert r_xf.value is None
    assert r_xf.quantity == Decimal("2500")

    # External eligibility adjustment (never self-inferred!)
    elig = EligibilityAdjustmentPayoff(
        payoff_id="env.elig",
        currency="EUR",
        eligibility_status_key="ELIG_ST",
        quantity=Decimal("1000"),
        ineligible_fraction_key="INELIG_FRAC",
        adjustment_rate_per_unit=Decimal("12"),
    )
    assert elig.evaluate(_ctx({"ELIG_ST": ExternalEligibilityStatus.PENDING})).status is EvaluationStatus.UNRESOLVED
    assert elig.evaluate(_ctx({"ELIG_ST": ExternalEligibilityStatus.ELIGIBLE})).value == Decimal("0")
    assert (
        elig.evaluate(_ctx({"ELIG_ST": ExternalEligibilityStatus.PARTIALLY_ELIGIBLE, "INELIG_FRAC": Decimal("0.25")})).value
        == Decimal("-3000.00")
    )
    assert elig.evaluate(_ctx({"ELIG_ST": ExternalEligibilityStatus.INELIGIBLE})).value == Decimal("-12000")

    # Retirement obligation with RetirementObservation
    ret_obs = create_retirement_observation(
        "RET-1",
        scheme_reference="VERRA_VCS",
        registry_reference="VERRA_REGISTRY",
        retired_quantity=Decimal("900"),
        unit="tCO2e",
        retired_at=datetime(2026, 10, 1, 10, 0, tzinfo=UTC),
    )
    ret = RetirementPayoff(
        payoff_id="env.ret.vcu",
        currency="USD",
        entitlement_identity=VCU_2026,
        action_kind=RetirementActionKind.RETIREMENT,
        required_quantity=Decimal("1000"),
        confirmed_retirement_key="RET_OBS",
        service_fee_per_unit=Decimal("0.50"),
        unretired_shortfall_rate=Decimal("20"),
    )
    # 900 * 0.50 (450) - 100 shortfall * 20 (2000) = -1,550 USD
    assert ret.evaluate(_ctx({"RET_OBS": ret_obs})).value == Decimal("-1550.00")

    # Sustainability premium gated on external SustainabilityObservation
    sus_ok = create_sustainability_observation(
        "SUS-1",
        commodity="SAF",
        scheme_reference="ISCC_EU",
        sustainability_status=SustainabilityStatus.CERTIFIED,
    )
    sus_pending = create_sustainability_observation(
        "SUS-2",
        commodity="SAF",
        scheme_reference="ISCC_EU",
        sustainability_status=SustainabilityStatus.PROVISIONAL,
    )
    sus_bad = create_sustainability_observation(
        "SUS-3",
        commodity="SAF",
        scheme_reference="ISCC_EU",
        sustainability_status=SustainabilityStatus.NON_COMPLIANT,
    )
    sp = SustainabilityPremiumPayoff(
        payoff_id="env.sus.saf",
        currency="USD",
        commodity_quantity_key="Q_SAF",
        sustainability_status_key="SUS_OBS",
        fixed_premium_per_unit=Decimal("150"),
        required_scheme="ISCC_EU",
    )
    assert sp.evaluate(_ctx({"Q_SAF": Decimal("100"), "SUS_OBS": sus_ok})).value == Decimal("15000")
    assert sp.evaluate(_ctx({"Q_SAF": Decimal("100"), "SUS_OBS": sus_pending})).status is EvaluationStatus.UNRESOLVED
    assert sp.evaluate(_ctx({"Q_SAF": Decimal("100"), "SUS_OBS": sus_bad})).value == Decimal("0")
    assert validate_environmental_payoff(sp).is_valid
