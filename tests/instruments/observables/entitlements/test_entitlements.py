"""Unit tests for Section 26 — Entitlement observables (observables/entitlements/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.entitlements import (
    CancellationReason,
    EligibilityOutcome,
    EncumbranceKind,
    EntitlementKind,
    EntitlementObservation,
    RegistryEntitlementStatus,
    create_certificate_observation,
    create_eligibility_observation,
    create_entitlement_balance,
    create_entitlement_cancellation,
    create_entitlement_issuance,
    create_entitlement_redemption,
    create_entitlement_retirement,
    create_entitlement_surrender,
    create_entitlement_transfer,
    create_ownership_observation,
    create_registry_status_observation,
    create_vintage_observation,
    create_warehouse_receipt_observation,
    create_warehouse_warrant_observation,
    is_transferable_status,
    reconcile_entitlement_balance,
    validate_balance_consistency,
    validate_eligibility_on_date,
    validate_transfer_against_registry_status,
    validate_vintage_validity,
)


def _utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def test_all_seventeen_entitlement_modules_importable() -> None:
    modules = (
        "types",
        "balance",
        "ownership",
        "issuance",
        "registry_status",
        "transfer",
        "redemption",
        "retirement",
        "surrender",
        "cancellation",
        "eligibility",
        "vintage",
        "warehouse_warrant",
        "warehouse_receipt",
        "certificate",
        "validation",
    )
    base = "commodex.instruments.observables.entitlements"
    pkg = importlib.import_module(base)
    assert hasattr(pkg, "EntitlementObservation")
    for mod in modules:
        imported = importlib.import_module(f"{base}.{mod}")
        assert imported is not None


def test_entitlement_balances_ownership_status_and_event_observations() -> None:
    base_obs = EntitlementObservation(
        observation_id="ENT-BASE-1",
        entitlement_reference="WARRANT-CU-001",
        entitlement_kind=EntitlementKind.WAREHOUSE_WARRANT,
        registry_reference="EXCH_WARRANT_REG",
        quantity=Decimal("25"),
        unit="t",
        registry_status=RegistryEntitlementStatus.ON_WARRANT,
    )
    assert base_obs.registry_status is RegistryEntitlementStatus.ON_WARRANT

    # Balance split consistency & reconciliation without overwriting closing observation
    open_bal = create_entitlement_balance(
        "EBAL-OPEN",
        account_reference="ACC-TRADER-1",
        registry_reference="CARBON_REG_EU",
        entitlement_kind=EntitlementKind.CARBON_ALLOWANCE,
        total_quantity=Decimal("1000"),
        available_quantity=Decimal("800"),
        encumbered_quantity=Decimal("200"),
        unit="allowance",
    )
    assert validate_balance_consistency(open_bal).is_valid

    bad_bal = create_entitlement_balance(
        "EBAL-BAD",
        account_reference="ACC-TRADER-1",
        registry_reference="CARBON_REG_EU",
        entitlement_kind=EntitlementKind.CARBON_ALLOWANCE,
        total_quantity=Decimal("1000"),
        available_quantity=Decimal("700"),
        encumbered_quantity=Decimal("200"),
        unit="allowance",
    )
    assert not validate_balance_consistency(bad_bal).is_valid
    assert "BALANCE_SPLIT_MISMATCH" in validate_balance_consistency(bad_bal).error_codes

    close_bal = create_entitlement_balance(
        "EBAL-CLOSE",
        account_reference="ACC-TRADER-1",
        registry_reference="CARBON_REG_EU",
        entitlement_kind=EntitlementKind.CARBON_ALLOWANCE,
        total_quantity=Decimal("850"),
        unit="allowance",
    )
    recon = reconcile_entitlement_balance(
        open_bal,
        close_bal,
        issued=Decimal("200"),
        transferred_out=Decimal("150"),
        surrendered=Decimal("200"),
    )
    assert recon.is_reconciled is True
    assert recon.variance == Decimal("0")

    # Ownership & encumbrance
    own = create_ownership_observation(
        "OWN-1",
        entitlement_reference="WARRANT-CU-001",
        entitlement_kind=EntitlementKind.WAREHOUSE_WARRANT,
        registry_reference="EXCH_WARRANT_REG",
        holder_reference="PARTY_HOLDER_A",
        account_reference="ACC-001",
        encumbrance=EncumbranceKind.MARGIN_COLLATERAL,
        pledgee_reference="CCP_CLEARING_1",
    )
    assert own.is_unencumbered is False

    # Registry status transferability guard
    st_active = create_registry_status_observation(
        "ST-1",
        entitlement_reference="EUA-LOT-1",
        entitlement_kind=EntitlementKind.CARBON_ALLOWANCE,
        registry_reference="CARBON_REG_EU",
        registry_status=RegistryEntitlementStatus.ACTIVE,
        observed_at=_utc(2026, 5, 1, 9),
    )
    st_retired = create_registry_status_observation(
        "ST-2",
        entitlement_reference="EUA-LOT-1",
        entitlement_kind=EntitlementKind.CARBON_ALLOWANCE,
        registry_reference="CARBON_REG_EU",
        registry_status=RegistryEntitlementStatus.RETIRED,
        observed_at=_utc(2026, 5, 2, 9),
    )
    assert is_transferable_status(st_active) is True
    assert st_retired.is_terminal is True
    assert is_transferable_status(st_retired) is False

    # Issuance, transfer, redemption, retirement, surrender, cancellation
    iss = create_entitlement_issuance(
        "ISS-1",
        entitlement_reference="EUA-LOT-1",
        entitlement_kind=EntitlementKind.CARBON_ALLOWANCE,
        registry_reference="CARBON_REG_EU",
        issued_quantity=Decimal("500"),
        unit="allowance",
        issued_at=_utc(2026, 1, 15, 10),
    )
    xfer = create_entitlement_transfer(
        "XFER-1",
        entitlement_reference="EUA-LOT-1",
        entitlement_kind=EntitlementKind.CARBON_ALLOWANCE,
        registry_reference="CARBON_REG_EU",
        from_account_reference="ACC-A",
        to_account_reference="ACC-B",
        transferred_quantity=Decimal("100"),
        unit="allowance",
        transferred_at=_utc(2026, 5, 1, 12),
    )
    assert validate_transfer_against_registry_status(xfer, st_active).is_valid
    bad_xfer = validate_transfer_against_registry_status(xfer, st_retired)
    assert not bad_xfer.is_valid
    assert "NON_TRANSFERABLE_REGISTRY_STATUS" in bad_xfer.error_codes

    red = create_entitlement_redemption(
        "RED-1",
        entitlement_reference="WARRANT-CU-001",
        entitlement_kind=EntitlementKind.WAREHOUSE_WARRANT,
        registry_reference="EXCH_WARRANT_REG",
        redeemed_quantity=Decimal("25"),
        unit="t",
        redeemed_at=_utc(2026, 6, 1, 8),
        warehouse_or_facility_reference="WH-ROTTERDAM-01",
    )
    ret = create_entitlement_retirement(
        "RET-1",
        entitlement_reference="GO-2026-001",
        entitlement_kind=EntitlementKind.RENEWABLE_CERTIFICATE,
        registry_reference="AIB_HUB",
        retired_quantity=Decimal("1000"),
        unit="MWh",
        retired_at=_utc(2026, 6, 5, 14),
    )
    surr = create_entitlement_surrender(
        "SURR-1",
        entitlement_reference="EUA-LOT-1",
        entitlement_kind=EntitlementKind.CARBON_ALLOWANCE,
        registry_reference="CARBON_REG_EU",
        scheme_reference="EU_ETS",
        compliance_period="2025",
        surrendered_quantity=Decimal("200"),
        unit="allowance",
        surrendered_at=_utc(2026, 4, 25, 11),
    )
    canc = create_entitlement_cancellation(
        "CANC-1",
        entitlement_reference="WARRANT-CU-001",
        entitlement_kind=EntitlementKind.WAREHOUSE_WARRANT,
        registry_reference="EXCH_WARRANT_REG",
        cancelled_quantity=Decimal("25"),
        unit="t",
        cancelled_at=_utc(2026, 5, 20, 15),
        reason=CancellationReason.LOADOUT_OR_DELIVERY,
    )
    assert iss.issued_quantity == Decimal("500")
    assert red.redeemed_quantity == Decimal("25")
    assert ret.is_irreversible is True
    assert surr.compliance_period == "2025"
    assert canc.reason is CancellationReason.LOADOUT_OR_DELIVERY


def test_warrants_receipts_certificates_eligibility_vintage_and_guards() -> None:
    warrant = create_warehouse_warrant_observation(
        "W-1",
        warrant_number="WRT-998877",
        registry_reference="METALS_REG_1",
        commodity="copper",
        net_weight=Decimal("25.125"),
        gross_weight=Decimal("25.250"),
        unit="t",
        warehouse_location="ROTTERDAM",
        brand="GRADE_A_BRAND",
        rent_paid_to_date=date(2026, 12, 31),
    )
    assert warrant.net_weight == Decimal("25.125")

    with pytest.raises(ValueError, match="gross_weight"):
        create_warehouse_warrant_observation(
            "W-BAD",
            warrant_number="WRT-BAD",
            registry_reference="METALS_REG_1",
            commodity="copper",
            net_weight=Decimal("25"),
            gross_weight=Decimal("24"),
            unit="t",
            warehouse_location="ROTTERDAM",
        )

    receipt = create_warehouse_receipt_observation(
        "WR-1",
        receipt_number="AG-REC-4455",
        registry_reference="AGRI_ELEVATOR_REG",
        commodity="wheat",
        quantity=Decimal("5000"),
        unit="bu",
        facility_or_elevator_location="CHICAGO_ELEV_3",
        grade="NO2_SRW",
        crop_year="2026",
    )
    assert receipt.is_negotiable is True

    cert = create_certificate_observation(
        "CERT-1",
        certificate_type="guarantee_of_origin",
        scheme_reference="AIB_EECS",
        registry_reference="REG-DE",
        quantity=Decimal("2500"),
        unit="MWh",
        vintage_year=2026,
        issue_date=date(2026, 2, 1),
        expiry_date=date(2027, 2, 1),
    )
    assert cert.vintage_year == 2026

    elig = create_eligibility_observation(
        "ELIG-1",
        entitlement_reference="WRT-998877",
        entitlement_kind=EntitlementKind.WAREHOUSE_WARRANT,
        target_venue_or_scheme="EXCHANGE_CU_CONTRACT",
        outcome=EligibilityOutcome.ELIGIBLE,
        valid_from=date(2026, 1, 1),
        valid_to=date(2026, 12, 31),
    )
    assert validate_eligibility_on_date(elig, as_of_date=date(2026, 6, 1)).is_valid
    assert not validate_eligibility_on_date(elig, as_of_date=date(2027, 1, 1)).is_valid

    vint = create_vintage_observation(
        "VINT-1",
        entitlement_reference="CERT-1",
        entitlement_kind=EntitlementKind.RENEWABLE_CERTIFICATE,
        vintage_year=2026,
        production_start_date=date(2026, 1, 1),
        production_end_date=date(2026, 1, 31),
        expiry_date=date(2027, 1, 31),
        is_bankable=False,
    )
    assert validate_vintage_validity(vint, as_of_date=date(2026, 12, 1)).is_valid
    exp_res = validate_vintage_validity(vint, as_of_date=date(2027, 2, 15))
    assert not exp_res.is_valid
    assert "ENTITLEMENT_VINTAGE_EXPIRED" in exp_res.error_codes
