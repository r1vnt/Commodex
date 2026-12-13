from datetime import date, time
from decimal import Decimal

import pytest

from commodex.core.conventions import settlement
from commodex.core.conventions.settlement import (
    CashObligation,
    DeliveryPeriodRule,
    DocumentaryRequirement,
    NominationRule,
    PhysicalDeliveryMechanism,
    PhysicalDischargeEvidence,
    PhysicalDischargeMode,
    PhysicalObligation,
    PhysicalPaymentRule,
    PhysicalQualityRule,
    PhysicalSettlementConvention,
    SettlementEvent,
    SettlementMethod,
    SettlementPeriod,
    SettlementQuantityRule,
    TransferRule,
    evaluate_physical_settlement,
    physical,
    validate_documentary_requirements,
)


@pytest.mark.parametrize("name", physical.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(physical, name)


def test_all_fifteen_physical_mechanisms_and_discharge_modes():
    expected = (
        "PIPELINE_DELIVERY",
        "GRID_DELIVERY",
        "WAREHOUSE_WARRANT_TRANSFER",
        "VAULT_OR_ACCOUNT_TRANSFER",
        "WAREHOUSE_RECEIPT",
        "SHIPPING_CERTIFICATE",
        "VESSEL_LOADING",
        "VESSEL_DISCHARGE",
        "TRUCK_DELIVERY",
        "RAIL_DELIVERY",
        "TERMINAL_TRANSFER",
        "BOOK_TRANSFER",
        "REGISTRY_TRANSFER",
        "BILATERAL_TITLE_TRANSFER",
        "CUSTOM_MECHANISM",
    )
    assert tuple(m.name for m in PhysicalDeliveryMechanism) == expected

    # Entitlement/title transfers do NOT imply physical transportation of material
    non_transport = {
        PhysicalDeliveryMechanism.WAREHOUSE_WARRANT_TRANSFER,
        PhysicalDeliveryMechanism.VAULT_OR_ACCOUNT_TRANSFER,
        PhysicalDeliveryMechanism.WAREHOUSE_RECEIPT,
        PhysicalDeliveryMechanism.SHIPPING_CERTIFICATE,
        PhysicalDeliveryMechanism.BOOK_TRANSFER,
        PhysicalDeliveryMechanism.REGISTRY_TRANSFER,
        PhysicalDeliveryMechanism.BILATERAL_TITLE_TRANSFER,
    }
    for mech in non_transport:
        assert mech.discharge_mode is PhysicalDischargeMode.ENTITLEMENT_OR_TITLE_TRANSFER
        assert mech.involves_material_transport is False

    # Pipeline, grid, vessel, truck, rail, terminal involve physical movement/flow
    transport = {
        PhysicalDeliveryMechanism.PIPELINE_DELIVERY,
        PhysicalDeliveryMechanism.GRID_DELIVERY,
        PhysicalDeliveryMechanism.VESSEL_LOADING,
        PhysicalDeliveryMechanism.VESSEL_DISCHARGE,
        PhysicalDeliveryMechanism.TRUCK_DELIVERY,
        PhysicalDeliveryMechanism.RAIL_DELIVERY,
        PhysicalDeliveryMechanism.TERMINAL_TRANSFER,
    }
    for mech in transport:
        assert mech.discharge_mode is PhysicalDischargeMode.PHYSICAL_MOVEMENT
        assert mech.involves_material_transport is True

    assert PhysicalDeliveryMechanism.CUSTOM_MECHANISM.discharge_mode is PhysicalDischargeMode.CUSTOM
    assert PhysicalDeliveryMechanism.CUSTOM_MECHANISM.involves_material_transport is False


def test_physical_settlement_convention_required_attributes_and_entitlement_discharge():
    conv = PhysicalSettlementConvention(
        mechanism=PhysicalDeliveryMechanism.WAREHOUSE_WARRANT_TRANSFER,
        delivery_location="LME-ROTTERDAM",
        delivery_calendar_id="LME",
        delivery_period_rule=DeliveryPeriodRule("prompt_date", calendar_id="LME"),
        quantity_rule=SettlementQuantityRule(quantity_unit="mt", contract_size=25),
        quality_rule=PhysicalQualityRule("LME-COPPER-GRADE-A"),
        nomination_rule=NominationRule(
            notice_days=2,
            nominating_party="seller",
            calendar_id="LME",
            cutoff_time=time(12, 0),
            timezone="Europe/London",
        ),
        title_transfer_rule=TransferRule(
            transfer_point="warrant_allocation",
            trigger="warrant_transfer",
            registry_or_custodian="LMEsword",
        ),
        risk_transfer_rule=TransferRule(
            transfer_point="warrant_allocation",
            trigger="warrant_transfer",
        ),
        payment_rule=PhysicalPaymentRule(
            payment_timing="delivery_versus_payment",
            currency="USD",
            payment_lag_days=0,
            delivery_versus_payment=True,
        ),
        documentary_requirements=(
            DocumentaryRequirement("lme_warrant", mandatory=True, issuer_role="warehouse"),
            DocumentaryRequirement("weight_certificate", mandatory=False),
        ),
        convention_id="LME-CA-PHYS",
        version="2026.1",
    )
    assert conv.discharge_mode is PhysicalDischargeMode.ENTITLEMENT_OR_TITLE_TRANSFER
    assert conv.involves_material_transport is False

    # Missing mandatory warrant raises
    with pytest.raises(ValueError, match="lme_warrant"):
        validate_documentary_requirements(conv, PhysicalDischargeEvidence(provided_documents=["weight_certificate"]))

    evidence = PhysicalDischargeEvidence(
        provided_documents=["lme_warrant"],
        entitlement_reference="WRT-RTM-001234",
        transferred_at=date(2026, 6, 17),
    )
    delivery = SettlementPeriod(date(2026, 6, 17), date(2026, 6, 18), calendar_id="LME")
    payment_ob = CashObligation(
        obligation_id="pay-1",
        contract_id="LME-CA-3M",
        payer_id="buyer-1",
        receiver_id="seller-1",
        due_date=date(2026, 6, 17),
        convention_id="LME-CA-PHYS",
        reference_version="2026.1",
        amount=Decimal("237500.00"),
        currency="USD",
    )

    result = evaluate_physical_settlement(
        conv,
        contract_id="LME-CA-3M",
        seller_id="seller-1",
        buyer_id="buyer-1",
        commodity_id="COPPER-GRADE-A",
        quantity=25,
        delivery_period=delivery,
        due_date=date(2026, 6, 17),
        cash_obligation=payment_ob,
        evidence=evidence,
    )
    assert result.event is SettlementEvent.PHYSICAL_DELIVERY
    assert result.method is SettlementMethod.PHYSICAL
    assert len(result.physical_obligations) == 1
    phys = result.physical_obligations[0]
    assert isinstance(phys, PhysicalObligation)
    assert phys.quantity == Decimal("25")
    assert phys.quantity_unit == "mt"
    assert phys.delivery_location == "LME-ROTTERDAM"
    assert result.cash_obligations == (payment_ob,)
    assert result.instructions[0].parameters["entitlement_reference"] == "WRT-RTM-001234"
    assert result.instructions[0].parameters["involves_material_transport"] is False

    projected = conv.to_settlement_convention()
    assert projected.convention_id == "LME-CA-PHYS"
    assert projected.parameters["physical_mechanism"] == "warehouse_warrant_transfer"
    assert projected.parameters["mandatory_documents"] == ("lme_warrant",)


def test_registry_transfer_vessel_loading_and_custom_mechanism():
    # Carbon allowance registry transfer (string shorthand for documentary_requirements)
    eua = PhysicalSettlementConvention(
        mechanism="registry_transfer",
        delivery_location="EU-UNION-REGISTRY",
        delivery_calendar_id="TARGET",
        delivery_period_rule=DeliveryPeriodRule("delivery_day"),
        quantity_rule=SettlementQuantityRule(quantity_unit="tCO2e", contract_size=1000),
        quality_rule=PhysicalQualityRule("EU-ETS-PHASE-4-EUA"),
        nomination_rule=NominationRule(notice_days=1, nominating_party="seller"),
        title_transfer_rule=TransferRule("registry_account_credit", trigger="registry_transfer"),
        risk_transfer_rule=TransferRule("registry_account_credit", trigger="registry_transfer"),
        payment_rule=PhysicalPaymentRule("spot_settlement", currency="EUR", payment_lag_days=2),
        documentary_requirements=("registry_transfer_confirmation",),
    )
    assert eua.involves_material_transport is False
    assert eua.documentary_requirements[0].document_type == "registry_transfer_confirmation"

    # Vessel loading with provisional invoice allowed
    cargo = PhysicalSettlementConvention(
        mechanism=PhysicalDeliveryMechanism.VESSEL_LOADING,
        delivery_location="HOUSTON-FOB",
        delivery_calendar_id="US-OIL",
        delivery_period_rule=DeliveryPeriodRule("laycan_window"),
        quantity_rule=SettlementQuantityRule(quantity_unit="bbl", basis="outturn"),
        quality_rule=PhysicalQualityRule("WTI-MIDLAND", allow_off_spec_with_adjustment=True),
        nomination_rule=NominationRule(notice_days=15, nominating_party="buyer", allow_renomination=True),
        title_transfer_rule=TransferRule("vessel_flange", incoterm="FOB"),
        risk_transfer_rule=TransferRule("vessel_flange", incoterm="FOB"),
        payment_rule=PhysicalPaymentRule(
            "bill_of_lading_plus_30d",
            currency="USD",
            payment_lag_days=30,
            allow_provisional_invoice=True,
        ),
        documentary_requirements=("bill_of_lading", "certificate_of_quantity", "certificate_of_quality"),
        convention_id="FOB-WTI-CARGO",
        version="1",
    )
    assert cargo.involves_material_transport is True
    res = evaluate_physical_settlement(
        cargo,
        contract_id="CARGO-01",
        seller_id="exporter",
        buyer_id="refiner",
        commodity_id="WTI-MIDLAND",
        quantity=600_000,
        delivery_period=SettlementPeriod(date(2026, 7, 10), date(2026, 7, 13)),
        due_date=date(2026, 7, 12),
        is_provisional=True,
    )
    assert res.is_provisional is True
    assert res.metadata["involves_material_transport"] is True

    # Custom mechanism
    custom = PhysicalSettlementConvention(
        mechanism=PhysicalDeliveryMechanism.CUSTOM_MECHANISM,
        delivery_location="BESPOKE-HUB",
        custom_mechanism_name="bilateral_storage_reallocation",
    )
    assert custom.custom_mechanism_name == "bilateral_storage_reallocation"

    with pytest.raises(ValueError, match="custom_mechanism_name"):
        PhysicalSettlementConvention(
            mechanism=PhysicalDeliveryMechanism.BOOK_TRANSFER,
            delivery_location="HUB",
            custom_mechanism_name="invalid",
        )
    with pytest.raises(ValueError, match="incompatible with physical"):
        PhysicalSettlementConvention(
            mechanism=PhysicalDeliveryMechanism.PIPELINE_DELIVERY,
            delivery_location="HENRY-HUB",
            settlement_method=SettlementMethod.CASH,
        )
