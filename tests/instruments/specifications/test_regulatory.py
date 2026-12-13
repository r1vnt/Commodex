"""Unit tests for commodex.instruments.specifications.regulatory."""

from __future__ import annotations

from datetime import date

import pytest

from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.specifications.regulatory import (
    ClearingEligibilitySpecification,
    ClearingRequirementStatus,
    EnvironmentalSchemeSpecification,
    ExemptionReference,
    JurisdictionReference,
    PositionLimitReference,
    RegulatoryClassification,
    RegulatoryPositionLimitSpecification,
    RegulatorySpecification,
    ReportingEligibilitySpecification,
    ReportingRequirementStatus,
    TradingEligibilitySpecification,
    TradingRestrictionReference,
    TradingRestrictionType,
)


def test_regulatory_metadata_socket_full_coverage() -> None:
    eff = EffectivePeriod(start=date(2027, 1, 1), end=date(2028, 1, 1))
    hedge_exemption = ExemptionReference(
        exemption_id="EXEMPT.HEDGING.001",
        regime_id="MIFID_II",
        jurisdiction_code="eu",
        effective_period=eff,
        provider_id="compliance_team",
    )

    spec = RegulatorySpecification(
        jurisdictions=(
            JurisdictionReference(
                jurisdiction_code="eu",
                regime_id="EMIR",
                authority_id="ESMA",
                effective_period=eff,
                rule_version="2027.1",
            ),
            JurisdictionReference(jurisdiction_code="uk", regime_id="UK_EMIR", authority_id="FCA"),
        ),
        classifications=(
            RegulatoryClassification(
                scheme_id="CFI",
                classification_code="FFCPSX",
                jurisdiction_code="EU",
                provider_id="ANNA_DSB",
                version="2027",
            ),
            RegulatoryClassification(
                scheme_id="UPI",
                classification_code="QZ1234567890",
                provider_id="ANNA_DSB",
            ),
        ),
        reporting=(
            ReportingEligibilitySpecification(
                regime_id="EMIR_REFIT",
                status=ReportingRequirementStatus.REPORTABLE,
                jurisdiction_code="EU",
                product_identifier_scheme="UPI",
                product_identifier="QZ1234567890",
                repository_id="DTCC_EU",
                effective_period=eff,
            ),
        ),
        clearing_eligibility=(
            ClearingEligibilitySpecification(
                status=ClearingRequirementStatus.VOLUNTARY_ELIGIBLE,
                regime_id="EMIR",
                jurisdiction_code="EU",
                eligible_clearing_houses=("ICE_CLEAR_EUROPE", "ECC"),
                effective_period=eff,
            ),
        ),
        trading_eligibility=TradingEligibilitySpecification(
            permitted_participant_categories=("ELIGIBLE_COUNTERPARTY", "PROFESSIONAL"),
            restricted_jurisdictions=("kp",),
            restrictions=(
                TradingRestrictionReference(
                    restriction_id="RESTR.RETAIL.01",
                    restriction_type=TradingRestrictionType.RETAIL_PROHIBITION,
                    jurisdiction_code="EU",
                ),
            ),
            venue_trading_mandate_regime="MIFIR",
            effective_period=eff,
        ),
        position_limits=(
            RegulatoryPositionLimitSpecification(
                regime_id="MIFID_II",
                jurisdiction_code="EU",
                limit_references=(PositionLimitReference(rule_id="ESMA.TTF.SPOT.2027", provider_id="ESMA"),),
                spot_month_rule_id="ESMA.TTF.SPOT.2027",
                all_months_rule_id="ESMA.TTF.OTHER.2027",
                exemptions=(hedge_exemption,),
            ),
        ),
        environmental_schemes=(
            EnvironmentalSchemeSpecification(
                scheme_id="EU_ETS",
                instrument_category="allowance",
                registry_id="EU_UNION_REGISTRY",
                jurisdiction_code="EU",
                eligible_vintages=(2027, 2026),
                eligible_compliance_periods=("PHASE_4",),
                methodology_ids=("EU_DIRECTIVE_2003_87_EC",),
            ),
        ),
        exemptions=(
            ExemptionReference(exemption_id="EXEMPT.INTRAGROUP.01", regime_id="EMIR", jurisdiction_code="EU"),
        ),
        effective_period=eff,
        provider_id="internal_compliance_feed",
        rule_version="2027.Q1",
    )

    assert spec.is_effective_on(date(2027, 6, 1)) is True
    assert spec.is_effective_on(date(2028, 1, 1)) is False
    assert spec.jurisdiction_codes == ("EU", "UK")
    assert set(spec.referenced_regimes) == {"EMIR", "UK_EMIR", "EMIR_REFIT", "MIFID_II", "MIFIR"}
    assert len(spec.all_exemptions) == 2
    assert spec.environmental_schemes[0].eligible_vintages == (2026, 2027)
    assert spec.trading_eligibility is not None
    assert spec.trading_eligibility.restricted_jurisdictions == ("KP",)


def test_regulatory_validation_checks() -> None:
    # Duplicate classification entry rejected
    c1 = RegulatoryClassification(scheme_id="CFI", classification_code="FFCPSX", jurisdiction_code="EU", version="1")
    c2 = RegulatoryClassification(scheme_id="CFI", classification_code="FFCCSX", jurisdiction_code="EU", version="1")
    with pytest.raises(ValueError, match="Duplicate regulatory classification"):
        RegulatorySpecification(classifications=(c1, c2))

    # Duplicate top-level exemption ID rejected
    e1 = ExemptionReference(exemption_id="EX.1")
    e2 = ExemptionReference(exemption_id="EX.1")
    with pytest.raises(ValueError, match="duplicate exemption_id"):
        RegulatorySpecification(exemptions=(e1, e2))

    # Invalid environmental vintage rejected
    with pytest.raises(ValueError, match="4-digit calendar years"):
        EnvironmentalSchemeSpecification(scheme_id="EU_ETS", eligible_vintages=(25,))

    # Non-exact date rejected on is_effective_on
    empty = RegulatorySpecification()
    with pytest.raises(TypeError, match="exact date"):
        empty.is_effective_on("2027-01-01")  # type: ignore[arg-type]
