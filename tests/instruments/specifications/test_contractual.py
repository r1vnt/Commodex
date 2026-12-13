"""Unit tests for commodex.instruments.specifications.contractual (Sections 15.1–15.2)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from commodex.core.conventions.contract import (
    NoticeDayCountUnit,
    NoticeRule,
    NoticeType,
    TakeOrPayRule,
    TerminationRight,
)
from commodex.core.conventions.delivery import (
    DeliveryDocumentRequirement,
    DeliveryLocation,
    LocationType,
    default_incoterm_2020,
)
from commodex.core.conventions.payment import default_payment_terms
from commodex.instruments.specifications.contractual import (
    CapacityFirmness,
    CapacityRightsSpecification,
    CapacityType,
    CarryForwardDirection,
    CarryForwardRightsSpecification,
    ContractualDeliveryTerms,
    ContractualPaymentTerms,
    ContractualSpecification,
    DeliveryLocationOption,
    DisruptionPolicySpecification,
    DisruptionResponseAction,
    DocumentCategory,
    DocumentaryRequirementsSpecification,
    Incoterm2020,
    LocationOptionalitySpecification,
    MakeUpPricingBasis,
    MakeUpRightsSpecification,
    OptionHolder,
    PaymentAnchorType,
    PaymentTermType,
    PhysicalDeliveryMechanism,
    QualityOptionalitySpecification,
    QualitySubstitutionOption,
    QuantityOptionalitySpecification,
    RiskTransferTrigger,
    SettlementDisruptionType,
    StorageFacilityType,
    StorageRightsSpecification,
    SwingPeriodUnit,
    SwingRightsSpecification,
    TakeOrPayShortfallTreatment,
    TakeOrPaySpecification,
    TerminationSpecification,
    TerminationTriggerType,
    TitleTransferTrigger,
)


def test_long_term_gas_supply_and_storage_capacity_terms() -> None:
    # Long-term natural gas supply contract with ToP, MAQ, MDQ, swing, make-up, carry-forward, storage, transport
    loc = DeliveryLocation(location_id="TTF_HUB", name="Title Transfer Facility", location_type=LocationType.HUB)
    notice = NoticeRule(
        notice_type=NoticeType.SWING_NOMINATION,
        notice_period=1,
        unit=NoticeDayCountUnit.BUSINESS_DAYS,
    )

    spec = ContractualSpecification(
        delivery_terms=ContractualDeliveryTerms(
            named_location=loc,
            incoterm=Incoterm2020.DAP,
            incoterm_convention=default_incoterm_2020(Incoterm2020.DAP, named_place="TTF_HUB"),
            delivery_mechanism=PhysicalDeliveryMechanism.PIPELINE_DELIVERY,
            title_transfer_trigger=TitleTransferTrigger.FLANGE_PASSAGE,
            risk_transfer_trigger=RiskTransferTrigger.DELIVERY,
            optional_delivery_permitted=True,
            delivery_calendar_id="GAS_NL",
            convention_id="CONV.DELIVERY.TTF",
        ),
        payment_terms=ContractualPaymentTerms(
            term_type=PaymentTermType.NET_N,
            payment_terms_rule=default_payment_terms(PaymentTermType.NET_N, lag_days=20),
            anchor=PaymentAnchorType.INVOICE_DATE,
            payment_calendar_id="TARGET2",
            provisional_payment_permitted=True,
            convention_id="CONV.PAY.NET20",
        ),
        quantity_optionality=QuantityOptionalitySpecification(
            quantity_unit="MWh",
            holder=OptionHolder.BUYER,
            annual_contract_quantity=Decimal("1000000"),
            min_annual_quantity=Decimal("800000"),
            max_annual_quantity=Decimal("1100000"),
            daily_contract_quantity=Decimal("2740"),
            min_daily_quantity=Decimal("1500"),
            max_daily_quantity=Decimal("3500"),
            carry_forward=CarryForwardRightsSpecification(
                direction=CarryForwardDirection.FORWARD,
                max_carry_percentage=Decimal("0.10"),
                carry_window_periods=2,
            ),
            notice_rule=notice,
        ),
        take_or_pay=TakeOrPaySpecification(
            quantity_unit="MWh",
            take_or_pay_percentage=Decimal("0.80"),
            minimum_annual_quantity=Decimal("800000"),
            annual_contract_quantity=Decimal("1000000"),
            shortfall_treatment=TakeOrPayShortfallTreatment.COMBINED_PAYMENT_AND_MAKE_UP,
            core_rule=TakeOrPayRule(minimum_take_fraction=Decimal("0.80")),
            convention_id="CONV.TOP.80",
        ),
        make_up_rights=MakeUpRightsSpecification(
            recovery_window_years=3,
            pricing_basis=MakeUpPricingBasis.PRICE_DIFFERENTIAL_TRUE_UP,
            max_annual_recovery_percentage=Decimal("0.20"),
            quantity_unit="MWh",
        ),
        swing=SwingRightsSpecification(
            quantity_unit="MWh",
            period_unit=SwingPeriodUnit.DAILY,
            min_period_quantity=Decimal("1500"),
            nominal_period_quantity=Decimal("2740"),
            max_period_quantity=Decimal("3500"),
            min_total_quantity=Decimal("800000"),
            max_total_quantity=Decimal("1100000"),
            max_swing_up_events=30,
            nomination_calendar_id="GAS_NL",
            notice_rule=notice,
        ),
        storage_rights=StorageRightsSpecification(
            facility_id="BERGERMEER_UGS",
            facility_type=StorageFacilityType.DEPLETED_FIELD,
            storage_capacity=Decimal("500000"),
            capacity_unit="MWh",
            injection_capacity=Decimal("5000"),
            withdrawal_capacity=Decimal("7500"),
            rate_unit="MWh/day",
            min_inventory=Decimal("25000"),
            injection_loss_percentage=Decimal("0.005"),
            ratchet_curve_convention_id="CONV.STORAGE.RATCHET.1",
            storage_calendar_id="GAS_NL",
        ),
        capacity_rights=CapacityRightsSpecification(
            capacity_type=CapacityType.PIPELINE,
            reserved_capacity=Decimal("4000"),
            capacity_unit="MWh/day",
            firmness=CapacityFirmness.FIRM,
            entry_point_id="NORWAY_ENTRY",
            exit_point_id="TTF_HUB",
            network_operator_id="GTS",
            imbalance_tolerance_percentage=Decimal("0.02"),
            tariff_convention_id="CONV.TSO.GTS",
            operational_calendar_id="GAS_NL",
        ),
        governing_law_jurisdiction="NL",
        master_agreement_reference="EFET_GAS_2007",
    )

    assert spec.has_optionality is True
    assert "CONV.DELIVERY.TTF" in spec.referenced_conventions
    assert "CONV.STORAGE.RATCHET.1" in spec.referenced_conventions
    assert "CONV.TSO.GTS" in spec.referenced_conventions
    assert spec.referenced_calendars == ("GAS_NL", "TARGET2")
    assert set(spec.referenced_locations) == {"TTF_HUB", "BERGERMEER_UGS", "NORWAY_ENTRY"}


def test_physical_cargo_substitution_termination_disruption_and_docs() -> None:
    spec = ContractualSpecification(
        delivery_terms=ContractualDeliveryTerms(
            named_location="ROTTERDAM_PORT",
            incoterm=Incoterm2020.CIF,
            delivery_mechanism=PhysicalDeliveryMechanism.VESSEL_DISCHARGE,
            title_transfer_trigger=TitleTransferTrigger.DOCUMENT_TENDER,
            risk_transfer_trigger=RiskTransferTrigger.VESSEL_LOADING,
        ),
        quality_optionality=QualityOptionalitySpecification(
            primary_grade_id="BRENT_BLEND",
            substitute_grades=(
                QualitySubstitutionOption(
                    grade_id="FORTIES",
                    price_adjustment=Decimal("-0.35"),
                    adjustment_currency="USD",
                ),
                QualitySubstitutionOption(
                    grade_id="EKOFISK",
                    price_adjustment=Decimal("0.45"),
                    adjustment_currency="USD",
                ),
            ),
            holder=OptionHolder.SELLER,
        ),
        location_optionality=LocationOptionalitySpecification(
            primary_location_id="ROTTERDAM_PORT",
            alternative_locations=(
                DeliveryLocationOption(
                    location_id="ANTWERP_PORT",
                    location_differential=Decimal("0.20"),
                    differential_currency="USD",
                ),
            ),
            optional_delivery_periods=("2027-05", "2027-06"),
        ),
        termination=TerminationSpecification(
            triggers=(
                TerminationTriggerType.MATURITY,
                TerminationTriggerType.EVENT_OF_DEFAULT,
                TerminationTriggerType.FORCE_MAJEURE,
            ),
            termination_rights=(
                TerminationRight(
                    trigger_type=TerminationTriggerType.MUTUAL_TERMINATION,
                    exercisable_by=OptionHolder.MUTUAL,
                ),
            ),
            close_out_valuation_convention_id="CONV.CLOSEOUT.ISDA",
        ),
        disruption=DisruptionPolicySpecification(
            covered_disruptions=(
                SettlementDisruptionType.FORCE_MAJEURE,
                SettlementDisruptionType.DELIVERY_SHORTFALL,
                SettlementDisruptionType.MISSING_BENCHMARK,
            ),
            default_action=DisruptionResponseAction.REQUIRE_CONTRACTUAL_RESOLUTION,
            force_majeure_notice_days=5,
            prolonged_disruption_termination_days=60,
        ),
        documentation=DocumentaryRequirementsSpecification(
            required_categories=(
                DocumentCategory.BILL_OF_LADING,
                DocumentCategory.COMMERCIAL_INVOICE,
                DocumentCategory.ORIGIN_CERTIFICATE,
            ),
            document_requirements=(
                DeliveryDocumentRequirement(category=DocumentCategory.QUALITY_CERTIFICATE, mandatory=True),
                DeliveryDocumentRequirement(category=DocumentCategory.QUANTITY_CERTIFICATE, mandatory=True),
            ),
            presentation_deadline_days=7,
            electronic_documents_permitted=True,
            letter_of_indemnity_permitted=True,
        ),
    )

    assert spec.termination is not None and spec.termination.supports_early_termination is True
    assert spec.documentation is not None
    assert DocumentCategory.BILL_OF_LADING in spec.documentation.all_required_categories
    assert DocumentCategory.QUALITY_CERTIFICATE in spec.documentation.all_required_categories
    assert spec.referenced_locations == ("ROTTERDAM_PORT", "ANTWERP_PORT")


def test_contractual_validation_errors() -> None:
    # Mismatched primary location between delivery_terms and location_optionality
    with pytest.raises(ValueError, match="conflicts with location_optionality.primary_location_id"):
        ContractualSpecification(
            delivery_terms=ContractualDeliveryTerms(named_location="HUB_A"),
            location_optionality=LocationOptionalitySpecification(
                primary_location_id="HUB_B",
                alternative_locations=(DeliveryLocationOption(location_id="HUB_C"),),
            ),
        )

    # Take-or-pay MAQ exceeding quantity_optionality MaxAQ
    with pytest.raises(ValueError, match="cannot exceed quantity_optionality.max_annual_quantity"):
        ContractualSpecification(
            take_or_pay=TakeOrPaySpecification(quantity_unit="MWh", minimum_annual_quantity=Decimal("1000")),
            quantity_optionality=QuantityOptionalitySpecification(
                quantity_unit="MWh", max_annual_quantity=Decimal("800")
            ),
        )

    # Storage min_inventory > max_inventory and missing rate_unit
    with pytest.raises(ValueError, match="rate_unit is required"):
        StorageRightsSpecification(
            facility_id="S1",
            storage_capacity=Decimal("100"),
            capacity_unit="MWh",
            injection_capacity=Decimal("10"),
        )
    with pytest.raises(ValueError, match="max_inventory cannot exceed storage_capacity"):
        StorageRightsSpecification(
            facility_id="S1",
            storage_capacity=Decimal("100"),
            capacity_unit="MWh",
            max_inventory=Decimal("120"),
        )

    # Capacity requires at least entry or exit point
    with pytest.raises(ValueError, match="entry_point_id or exit_point_id"):
        CapacityRightsSpecification(
            capacity_type=CapacityType.TRANSPORTATION,
            reserved_capacity=Decimal("100"),
            capacity_unit="MWh/day",
        )

    # Binary float rejected
    with pytest.raises(TypeError, match="exact Decimal"):
        TakeOrPaySpecification(quantity_unit="MWh", take_or_pay_percentage=0.8)  # type: ignore[arg-type]
