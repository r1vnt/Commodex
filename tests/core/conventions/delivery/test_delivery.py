from datetime import date, time
from decimal import Decimal

import pytest

from commodex.core.calendar.types import DateRange, DeliveryPeriod
from commodex.core.conventions import delivery
from commodex.core.conventions.delivery import (
    BilateralDeliveryTermType,
    BilateralDeliveryTerms,
    DeliveryConvention,
    DeliveryDocumentationConvention,
    DeliveryDocumentRequirement,
    DeliveryLocation,
    DeliveryMechanismConvention,
    DeliveryNominationConvention,
    DeliveryToleranceConvention,
    DeliveryValidationError,
    DeliveryWindowReference,
    DocumentCategory,
    ImbalanceConvention,
    ImbalanceTreatment,
    Incoterm2020,
    IncotermTransportMode,
    LocationType,
    PartialDeliveryConvention,
    PartyRole,
    PhysicalDeliveryMechanism,
    RiskTransferConvention,
    RiskTransferTrigger,
    SubstitutionConvention,
    SubstitutionOption,
    SubstitutionScope,
    TitleTransferConvention,
    TitleTransferTrigger,
    ToleranceOptionHolder,
    default_incoterm_2020,
    evaluate_delivery_imbalance,
    evaluate_delivery_tolerance,
    validate_delivery_convention,
    validate_delivery_documents,
    validate_partial_delivery,
    validate_substitution,
)


def test_all_eleven_incoterms_2020_and_non_inference_of_title_or_payment():
    expected = ("EXW", "FCA", "CPT", "CIP", "DAP", "DPU", "DDP", "FAS", "FOB", "CFR", "CIF")
    assert tuple(t.name for t in Incoterm2020) == expected

    sea_only = {Incoterm2020.FAS, Incoterm2020.FOB, Incoterm2020.CFR, Incoterm2020.CIF}
    for term in Incoterm2020:
        inc = default_incoterm_2020(term, "Rotterdam")
        assert inc.version == "2020"
        assert inc.full_name
        assert inc.defines_title_transfer is False
        assert inc.defines_payment_terms is False
        if term in sea_only:
            assert inc.transport_mode is IncotermTransportMode.SEA_AND_INLAND_WATERWAY
        else:
            assert inc.transport_mode is IncotermTransportMode.ANY_MODE
        assert "Incoterms 2020" in inc.formatted_label


def test_full_maritime_delivery_convention_with_incoterm_and_explicit_title_transfer():
    period = DeliveryPeriod(DateRange(date(2026, 7, 10), date(2026, 7, 13)), commodity="WTI")
    conv = DeliveryConvention(
        convention_id="FOB-HOUSTON-CRUDE",
        version="2026.1",
        mechanism=DeliveryMechanismConvention(PhysicalDeliveryMechanism.VESSEL_LOADING),
        location=DeliveryLocation("HOUSTON-TERMINAL", LocationType.PORT, country="US"),
        delivery_window=DeliveryWindowReference(calendar_id="US-OIL", period=period),
        incoterm=default_incoterm_2020(Incoterm2020.FOB, "Houston"),
        title_transfer=TitleTransferConvention(
            trigger=TitleTransferTrigger.FLANGE_PASSAGE,
            transfer_point="vessel_permanent_hose_connection",
        ),
        risk_transfer=RiskTransferConvention(
            trigger=RiskTransferTrigger.FLANGE_PASSAGE,
            transfer_point="vessel_permanent_hose_connection",
            insurance_party=PartyRole.BUYER,
        ),
        nomination=DeliveryNominationConvention(
            notice_days=15,
            nominating_party=PartyRole.BUYER,
            cutoff_time=time(17, 0),
            timezone="America/Chicago",
            allow_renomination=True,
            renomination_notice_hours=48,
        ),
        documentation=DeliveryDocumentationConvention(
            requirements=(
                DeliveryDocumentRequirement(DocumentCategory.BILL_OF_LADING, mandatory=True),
                DeliveryDocumentRequirement(DocumentCategory.QUANTITY_CERTIFICATE, mandatory=True),
                DeliveryDocumentRequirement(DocumentCategory.QUALITY_CERTIFICATE, mandatory=True),
                DeliveryDocumentRequirement(DocumentCategory.ORIGIN_CERTIFICATE, mandatory=False),
            )
        ),
        tolerance=DeliveryToleranceConvention.symmetric_fraction(
            Decimal("0.05"), option_holder=ToleranceOptionHolder.BUYER
        ),
        partial_delivery=PartialDeliveryConvention(allowed=False),
        imbalance=ImbalanceConvention(
            under_delivery_treatment=ImbalanceTreatment.CASH_OUT,
            over_delivery_treatment=ImbalanceTreatment.CASH_OUT,
            deadband_fraction=Decimal("0.01"),
            imbalance_price_reference="PLATTS-WTI-MEH",
        ),
        substitution=SubstitutionConvention(
            scope=SubstitutionScope.GRADE_ONLY,
            permitted_options=(
                SubstitutionOption(
                    grade_id="WTI-CUSHING",
                    price_differential=Decimal("-0.35"),
                    differential_unit="USD/bbl",
                ),
            ),
            requires_counterparty_consent=True,
            requires_price_adjustment=True,
        ),
    )

    validate_delivery_convention(conv, require_explicit_title_transfer=True)
    assert conv.has_explicit_title_transfer is True

    # Documentation check
    validate_delivery_documents(
        conv.documentation,
        [
            DocumentCategory.BILL_OF_LADING,
            DocumentCategory.QUANTITY_CERTIFICATE,
            DocumentCategory.QUALITY_CERTIFICATE,
        ],
    )
    with pytest.raises(ValueError, match="bill_of_lading"):
        validate_delivery_documents(conv.documentation, [DocumentCategory.QUALITY_CERTIFICATE])

    # Tolerance check (+/- 5% around 500,000 bbl = [475,000, 525,000])
    tol_ok = evaluate_delivery_tolerance(
        conv.tolerance, contracted_quantity=500_000, delivered_quantity=520_000
    )
    assert tol_ok.within_tolerance is True
    assert tol_ok.excess_beyond_tolerance == Decimal(0)

    tol_over = evaluate_delivery_tolerance(
        conv.tolerance, contracted_quantity=500_000, delivered_quantity=530_000
    )
    assert tol_over.within_tolerance is False
    assert tol_over.excess_beyond_tolerance == Decimal("5000")

    # Partial delivery check
    validate_partial_delivery(conv.partial_delivery, [Decimal("500000")])
    with pytest.raises(ValueError, match="prohibited"):
        validate_partial_delivery(conv.partial_delivery, [Decimal("250000"), Decimal("250000")])

    # Imbalance check (deadband 1% of 10,000 = 100)
    imb_ok = evaluate_delivery_imbalance(
        conv.imbalance, scheduled_quantity=10_000, delivered_quantity=9_950
    )
    assert imb_ok.within_deadband is True
    assert imb_ok.applicable_treatment is ImbalanceTreatment.TOLERANCE_WAIVER

    imb_short = evaluate_delivery_imbalance(
        conv.imbalance, scheduled_quantity=10_000, delivered_quantity=9_700
    )
    assert imb_short.within_deadband is False
    assert imb_short.direction == "under_delivery"
    assert imb_short.applicable_treatment is ImbalanceTreatment.CASH_OUT

    # Substitution check
    opt = validate_substitution(
        conv.substitution,
        proposed_grade_id="WTI-CUSHING",
        counterparty_consented=True,
        price_adjustment_supplied=True,
    )
    assert opt.price_differential == Decimal("-0.35")
    with pytest.raises(ValueError, match="counterparty consent"):
        validate_substitution(
            conv.substitution,
            proposed_grade_id="WTI-CUSHING",
            counterparty_consented=False,
            price_adjustment_supplied=True,
        )


def test_bilateral_delivery_terms_and_validation_guards():
    # Gas hub bilateral delivery independent of Incoterms
    gas_conv = DeliveryConvention(
        convention_id="NBP-GAS-DELIV",
        version="1",
        mechanism=DeliveryMechanismConvention(PhysicalDeliveryMechanism.PIPELINE_DELIVERY),
        location=DeliveryLocation("NBP-UK", LocationType.HUB, country="GB"),
        bilateral_terms=BilateralDeliveryTerms(
            term_type=BilateralDeliveryTermType.AT_HUB,
            named_location="National Balancing Point",
            seller_responsibility="Submit matching disposal trade nomination",
            buyer_responsibility="Submit matching acquisition trade nomination",
        ),
        title_transfer=TitleTransferConvention(
            trigger=TitleTransferTrigger.DELIVERY,
            transfer_point="NBP virtual balancing point",
        ),
        partial_delivery=PartialDeliveryConvention(allowed=True, min_tranche_quantity=Decimal("1000"), max_tranches=5),
    )
    validate_delivery_convention(gas_conv, require_explicit_title_transfer=True)
    validate_partial_delivery(gas_conv.partial_delivery, [Decimal("1500"), Decimal("2000")])

    # Validation refuses inferring title transfer from Incoterm when require_explicit_title_transfer=True
    no_title = DeliveryConvention(
        convention_id="FOB-NO-TITLE",
        version="1",
        mechanism=DeliveryMechanismConvention(PhysicalDeliveryMechanism.VESSEL_LOADING),
        location=DeliveryLocation("RTM", LocationType.PORT),
        incoterm=default_incoterm_2020(Incoterm2020.FOB, "Rotterdam"),
    )
    with pytest.raises(DeliveryValidationError, match="cannot be inferred"):
        validate_delivery_convention(no_title, require_explicit_title_transfer=True)

    # Validation catches sea-only Incoterm (FOB) paired with pipeline/grid mechanism
    bad_maritime = DeliveryConvention(
        convention_id="FOB-PIPELINE-BAD",
        version="1",
        mechanism=DeliveryMechanismConvention(PhysicalDeliveryMechanism.PIPELINE_DELIVERY),
        location=DeliveryLocation("HH", LocationType.HUB),
        incoterm=default_incoterm_2020(Incoterm2020.FOB, "Henry Hub"),
    )
    with pytest.raises(DeliveryValidationError, match="incompatible"):
        validate_delivery_convention(bad_maritime)


def test_delivery_package_all_exports_resolvable():
    for name in delivery.__all__:
        assert hasattr(delivery, name)
