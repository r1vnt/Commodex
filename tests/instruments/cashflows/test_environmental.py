"""Comprehensive unit tests for cashflows/environmental/ (Section 11)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from commodex.instruments.cashflows import (
    CashFlowType,
    ConditionalAmount,
    EconomicPurpose,
    ObligationStatus,
    PartyReference,
    UnresolvedAmount,
    ZeroAmount,
)
from commodex.instruments.cashflows.environmental import (
    AllowancePaymentSpec,
    CarbonInstrumentKind,
    CertificatePaymentSpec,
    ComplianceChargeKind,
    ComplianceChargeSpec,
    ConditionalIssuanceSpec,
    EnvironmentalCertificateKind,
    IssuanceVerificationStatus,
    RegistryActionKind,
    SustainabilityPaymentKind,
    SustainabilityPerformanceSpec,
    VerificationState,
    build_allowance_payment,
    build_certificate_payment,
    build_compliance_charge,
    build_issuance_payment,
    build_performance_payment,
)

BUYER = PartyReference(party_id="PARTY-BUYER", role="buyer")
SELLER = PartyReference(party_id="PARTY-SELLER", role="seller")


class TestCarbonMarkets:
    def test_allowance_offset_forward_and_distinct_non_monetary_registry_obligation(self) -> None:
        res = build_allowance_payment(
            AllowancePaymentSpec(
                cashflow_id="CF-EUA-2026",
                instrument_id="INST-EUA-FWD-2026",
                currency="EUR",
                buyer=BUYER,
                seller=SELLER,
                payment_date=date(2026, 12, 18),
                instrument_kind=CarbonInstrumentKind.FORWARD_ALLOWANCE,
                quantity=Decimal("10000"),
                unit_price=Decimal("72.50"),
                registry_action=RegistryActionKind.TRANSFER,
                registry_name="UNION_REGISTRY",
                vintage="2026",
            ),
            perspective_party=BUYER,
        )
        assert res.cashflow.cashflow_type is CashFlowType.ALLOWANCE_PAYMENT
        assert res.cashflow.signed_amount == Decimal("-725000.00")
        assert res.registry_obligation is not None
        assert res.registry_obligation.is_non_monetary is True
        assert res.registry_obligation.action is RegistryActionKind.TRANSFER
        assert res.registry_obligation.quantity == Decimal("10000")

        # Permanence guarantee fee
        pg = build_allowance_payment(
            AllowancePaymentSpec(
                cashflow_id="CF-PERM-GUAR",
                instrument_id="INST-OFF-1",
                currency="USD",
                buyer=BUYER,
                seller=SELLER,
                payment_date=date(2026, 4, 10),
                instrument_kind=CarbonInstrumentKind.PERMANENCE_GUARANTEE,
                fixed_amount=Decimal("15000"),
                registry_action=None,
            ),
            perspective_party=BUYER,
        )
        assert pg.cashflow.cashflow_type is CashFlowType.FEE
        assert pg.registry_obligation is None

    def test_conditional_offset_issuance_pending_partial_and_rejected(self) -> None:
        spec = ConditionalIssuanceSpec(
            cashflow_id="CF-OFF-ISS-1",
            instrument_id="INST-ERPA-1",
            currency="USD",
            buyer=BUYER,
            project_developer=SELLER,
            expected_quantity=Decimal("20000"),
            unit_price=Decimal("18"),
            registry_name="REGISTRY_EXAMPLE",
            vintage="2026",
        )
        pending = build_issuance_payment(spec, verification_status=IssuanceVerificationStatus.PENDING_VERIFICATION)
        assert isinstance(pending.cashflow.amount, ConditionalAmount)
        assert pending.cashflow.payment_date is None
        assert pending.registry_obligation is None

        partial = build_issuance_payment(
            spec,
            verification_status=IssuanceVerificationStatus.PARTIALLY_ISSUED,
            verified_issued_quantity=Decimal("14000"),
            issuance_date=date(2026, 9, 15),
            payment_date=date(2026, 9, 22),
            perspective_party=BUYER,
        )
        assert partial.issued_quantity == Decimal("14000")
        assert partial.cashflow.signed_amount == Decimal("-252000")
        assert partial.registry_obligation is not None
        assert partial.registry_obligation.action is RegistryActionKind.ISSUANCE
        assert partial.registry_obligation.is_non_monetary is True

        rejected = build_issuance_payment(spec, verification_status=IssuanceVerificationStatus.REJECTED_OR_FAILED)
        assert isinstance(rejected.cashflow.amount, ZeroAmount)
        assert rejected.cashflow.state is not None
        assert rejected.cashflow.state.obligation_status is ObligationStatus.EXTINGUISHED

    def test_invalidation_compensation_and_replacement_credit_cost(self) -> None:
        # Replacement differential: market $30 - original $18 = $12/t * 5,000 invalidated credits = $60,000
        comp = build_compliance_charge(
            ComplianceChargeSpec(
                cashflow_id="CF-INVAL-1",
                instrument_id="INST-ERPA-1",
                currency="USD",
                liable_party=SELLER,
                claimant=BUYER,
                payment_date=date(2027, 2, 10),
                kind=ComplianceChargeKind.INVALIDATION_COMPENSATION,
                affected_quantity=Decimal("5000"),
                compensation_or_replacement_price=Decimal("30"),
                original_contract_price=Decimal("18"),
                charge_replacement_differential_only=True,
                requires_replacement_credit_delivery=True,
                replacement_registry_name="REGISTRY_EXAMPLE",
            ),
            perspective_party=BUYER,
        )
        assert comp.cashflow.cashflow_type is CashFlowType.DAMAGES
        assert comp.cashflow.economic_purpose is EconomicPurpose.COMPENSATION
        assert comp.cashflow.signed_amount == Decimal("60000")
        assert comp.replacement_registry_obligation is not None
        assert comp.replacement_registry_obligation.is_non_monetary is True


class TestRenewableCertificatesAndSustainabilityPerformance:
    def test_production_linked_rec_go_and_attribute_premium(self) -> None:
        prod_spec = CertificatePaymentSpec(
            cashflow_id="CF-GO-2026M05",
            instrument_id="INST-PPA-WIND-1",
            currency="EUR",
            buyer=BUYER,
            seller=SELLER,
            payment_date=date(2026, 6, 15),
            certificate_kind=EnvironmentalCertificateKind.GUARANTEE_OF_ORIGIN,
            unit_price=Decimal("4.50"),
            production_quantity_key="WIND_MWH",
            registry_action=RegistryActionKind.RETIREMENT,
            registry_name="AIB_HUB",
        )
        missing = build_certificate_payment(prod_spec, observations={})
        assert isinstance(missing.cashflow.amount, UnresolvedAmount)
        assert missing.registry_obligation is None

        resolved = build_certificate_payment(
            prod_spec, observations={"WIND_MWH": Decimal("12000")}, perspective_party=BUYER
        )
        assert resolved.cashflow.signed_amount == Decimal("-54000.00")
        assert resolved.registry_obligation is not None
        assert resolved.registry_obligation.action is RegistryActionKind.RETIREMENT
        assert resolved.registry_obligation.is_non_monetary is True

        # Environmental attribute premium has no separate certificate transfer obligation
        prem = build_certificate_payment(
            CertificatePaymentSpec(
                cashflow_id="CF-GREEN-PREM",
                instrument_id="INST-GREEN-STEEL-1",
                currency="EUR",
                buyer=BUYER,
                seller=SELLER,
                payment_date=date(2026, 7, 1),
                certificate_kind=EnvironmentalCertificateKind.ENVIRONMENTAL_ATTRIBUTE_PREMIUM,
                unit_price=Decimal("40"),
                quantity=Decimal("500"),
            ),
            perspective_party=BUYER,
        )
        assert prem.cashflow.signed_amount == Decimal("-20000")
        assert prem.registry_obligation is None

    def test_sustainability_linked_pending_verified_and_carbon_intensity_reversal(self) -> None:
        ci_spec = SustainabilityPerformanceSpec(
            cashflow_id="CF-CI-ADJ",
            instrument_id="INST-SL-SUPPLY-1",
            currency="USD",
            nominal_payer=BUYER,
            nominal_receiver=SELLER,
            payment_date=date(2026, 12, 20),
            kind=SustainabilityPaymentKind.CARBON_INTENSITY_ADJUSTMENT,
            quantity=Decimal("10000"),
            unit_rate=Decimal("25"),
            target_carbon_intensity=Decimal("0.40"),
            actual_carbon_intensity=Decimal("0.52"),  # Dirtier than target by 0.12 => Seller rebates Buyer $30,000!
        )
        pending = build_performance_payment(ci_spec, verification_state=VerificationState.PENDING)
        assert isinstance(pending.amount, ConditionalAmount)

        verified = build_performance_payment(
            ci_spec, verification_state=VerificationState.VERIFIED, perspective_party=BUYER
        )
        assert verified.payer == SELLER
        assert verified.receiver == BUYER
        assert verified.signed_amount == Decimal("30000.00")

        failed = build_performance_payment(ci_spec, verification_state=VerificationState.FAILED)
        assert isinstance(failed.amount, ZeroAmount)
