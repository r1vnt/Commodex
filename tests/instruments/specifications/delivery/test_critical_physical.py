"""Critical physical specification tests (Section 24.3 — all 11 cases)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from commodex.core.conventions.delivery import (
    DeliveryLocation,
    DeliveryToleranceConvention,
    LocationType,
    PhysicalDeliveryMechanism,
    SubstitutionConvention,
    SubstitutionOption,
    SubstitutionScope,
    evaluate_delivery_tolerance,
    validate_substitution,
)
from commodex.core.conventions.quality import (
    QualitySpecification as CoreQualitySpec,
    evaluate_attribute_specification,
)
from commodex.instruments.specifications.base import ProductSpecification
from commodex.instruments.specifications.commodity_profiles import get_commodity_profile
from commodex.instruments.specifications.enums import InstrumentType, MarketType, SettlementType
from commodex.instruments.specifications.regulatory import (
    EnvironmentalSchemeSpecification,
    RegulatorySpecification,
)
from commodex.instruments.specifications.validation import (
    SpecificationValidationContext,
    validate_specification,
)


def test_delivery_locations_virtual_points_tolerances_and_registry_entitlement() -> None:
    # 1 & 2. Eligible vs ineligible delivery location
    spec = ProductSpecification(
        specification_id="PHYS.OIL.1",
        version="1.0.0",
        product_id="OIL_PHYS",
        commodity_id="CRUDE_OIL",
        instrument_type=InstrumentType.FORWARD,
        name="Physical Crude",
        market_type=MarketType.PHYSICAL,
        quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": "0.01"},
        quantity={"lot_size": "10000", "quantity_unit": "bbl"},
        settlement={"method": "physical", "currency": "USD"},
        delivery={"mechanism": "pipeline_transfer", "delivery_point_id": "CUSHING_HUB"},
        lifecycle={"expiry": "monthly"},
    )
    ok_res = validate_specification(
        spec,
        context=SpecificationValidationContext(known_delivery_points=frozenset({"CUSHING_HUB"})),
    )
    assert ok_res.is_valid is True

    bad_res = validate_specification(
        spec,
        context=SpecificationValidationContext(known_delivery_points=frozenset({"ROTTERDAM"})),
    )
    assert any(i.code == "SPEC_LOC_MISSING" for i in bad_res.errors)

    # 3. Virtual delivery point requires no physical coordinates
    virtual_hub = DeliveryLocation(location_id="TTF_VTP", name="TTF Virtual Trading Point", location_type=LocationType.HUB)
    assert virtual_hub.location_id == "TTF_VTP"
    assert virtual_hub.location_type is LocationType.HUB

    # 9. Quantity tolerance boundary eligibility (+/- 5% around 50,000 tonnes -> [47,500, 52,500])
    tol = DeliveryToleranceConvention(
        under_fraction=Decimal("0.05"),
        over_fraction=Decimal("0.05"),
    )
    assert evaluate_delivery_tolerance(tol, contracted_quantity=Decimal("50000"), delivered_quantity=Decimal("47500")).within_tolerance is True
    assert evaluate_delivery_tolerance(tol, contracted_quantity=Decimal("50000"), delivered_quantity=Decimal("52500")).within_tolerance is True
    assert evaluate_delivery_tolerance(tol, contracted_quantity=Decimal("50000"), delivered_quantity=Decimal("47499")).within_tolerance is False
    assert evaluate_delivery_tolerance(tol, contracted_quantity=Decimal("50000"), delivered_quantity=Decimal("52501")).within_tolerance is False

    # 10 & 11. Environmental vintage applicability & registry entitlement transfer specification
    env_scheme = EnvironmentalSchemeSpecification(
        scheme_id="EU_ETS",
        instrument_category="allowance",
        registry_id="UNION_REGISTRY",
        jurisdiction_code="EU",
        eligible_vintages=(2026, 2027),
        eligible_compliance_periods=("PHASE_4",),
    )
    assert 2027 in env_scheme.eligible_vintages
    assert 2020 not in env_scheme.eligible_vintages

    carbon_prof = get_commodity_profile("carbon_allowances")
    eua_spec = carbon_prof.compose_template(
        specification_id="PHYS.EUA.1",
        version="1.0.0",
        product_id="EUA_SPOT",
        commodity_id="CARBON_ALLOWANCE",
        name="Synthetic EUA Registry Entitlement",
        instrument_type=InstrumentType.SPOT,
        settlement_type=SettlementType.PHYSICAL,
        market_type=MarketType.EXCHANGE,
        quotation={"currency": "EUR", "price_unit": "EUR/tonne", "tick_size": "0.01"},
        quantity={"lot_size": "1000", "quantity_unit": "tonne"},
        lifecycle={"expiry": "spot"},
        settlement={"method": "physical", "currency": "EUR"},
        delivery={
            "mechanism": PhysicalDeliveryMechanism.REGISTRY_TRANSFER.value,
            "registry_id": "UNION_REGISTRY",
        },
        regulatory=RegulatorySpecification(environmental_schemes=(env_scheme,)),
    )
    assert validate_specification(eua_spec).is_valid is True


def test_grade_compliance_missing_assay_basis_and_substitutions() -> None:
    # 4. Grade compliance threshold evaluation (API gravity 37..42)
    api_spec = CoreQualitySpec(
        attribute_id="api_gravity",
        measurement_unit="dimensionless",
        target_value=Decimal("39.5"),
        minimum_value=Decimal("37.0"),
        maximum_value=Decimal("42.0"),
    )
    ok_eval = evaluate_attribute_specification(api_spec, Decimal("39.0"))
    bad_eval = evaluate_attribute_specification(api_spec, Decimal("31.0"))
    assert ok_eval.within_spec is True
    assert bad_eval.within_spec is False

    # 5. Missing assay -> insufficient information / explicit error
    with pytest.raises((TypeError, ValueError)):
        evaluate_attribute_specification(api_spec, None)  # type: ignore[arg-type]

    # 6. Incorrect measurement basis rejected unless explicit conversion supplied
    bad_basis = ProductSpecification(
        specification_id="PHYS.BASIS.BAD",
        version="1.0.0",
        product_id="OIL_BASIS",
        commodity_id="CRUDE_OIL",
        instrument_type=InstrumentType.FORWARD,
        name="Mismatched Measurement Basis",
        market_type=MarketType.PHYSICAL,
        quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": "0.01"},
        quantity={"lot_size": "1000", "quantity_unit": "tonne"},
        settlement={"method": "physical", "currency": "USD"},
        delivery={"mechanism": "vessel_loading", "delivery_point_id": "PORT_A"},
        lifecycle={"expiry": "monthly"},
    )
    assert any(i.code == "SPEC_DIM_MISMATCH" for i in validate_specification(bad_basis).errors)

    # 7 & 8. Permitted grade substitution accepted; non-permitted substitution rejected
    sub_conv = SubstitutionConvention(
        scope=SubstitutionScope.GRADE_ONLY,
        permitted_options=(
            SubstitutionOption(grade_id="FORTIES", price_differential=Decimal("-0.35")),
        ),
        requires_counterparty_consent=True,
    )
    matched = validate_substitution(sub_conv, proposed_grade_id="FORTIES", counterparty_consented=True)
    assert matched.grade_id == "FORTIES" and matched.price_differential == Decimal("-0.35")
    with pytest.raises(ValueError):
        validate_substitution(sub_conv, proposed_grade_id="FORTIES", counterparty_consented=False)
    with pytest.raises(ValueError):
        validate_substitution(sub_conv, proposed_grade_id="URALS", counterparty_consented=True)
