"""Tests for commodex.instruments.base.contract (Sections 10.1 - 10.3)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json

import pytest

from commodex.core.calendar.types import UTCTimestamp
from commodex.instruments.base.contract import (
    ContractRevisionRecord,
    ContractStructureType,
    InstrumentContract,
    MasterAgreementReference,
    amend_contract,
    create_bilateral_contract,
    create_cleared_bilateral_contract,
    create_framework_contract,
    create_physical_contract,
    create_subsequent_transaction_contract,
    get_contract_attribution,
    novate_contract,
    validate_contract,
)
from commodex.instruments.base.enums import ClearingType, MarketType
from commodex.instruments.base.types import (
    InstrumentLeg,
    InstrumentQuantity,
    InstrumentReference,
    InstrumentTerms,
    PartyReference,
    SettlementDefinition,
)


def _parties() -> tuple[PartyReference, PartyReference]:
    return (
        PartyReference(party_id="PARTY.BUYER", role="buyer"),
        PartyReference(party_id="PARTY.SELLER", role="seller"),
    )


def test_section_10_1_and_10_2_contract_structures_amendment_novation_and_roundtrip() -> None:
    assert len(ContractStructureType) == 8
    iref = InstrumentReference(instrument_id="COMMODEX:INST:GAS_FWD:202706", version="1.0.0")
    ma = MasterAgreementReference(
        agreement_id="EFET-2024-001",
        agreement_type="EFET",
        version="2.1",
        execution_date=date(2024, 5, 1),
        jurisdiction="DE",
        party_references=_parties(),
    )
    assert MasterAgreementReference.from_dict(json.loads(json.dumps(ma.to_dict()))) == ma

    # 1. Bilateral OTC forward contract (Section 10.2 fields)
    ctr = create_bilateral_contract(
        contract_id="COMMODEX:CTR:GAS_FWD:OTC-001",
        instrument_reference=iref,
        formation_date=date(2027, 1, 10),
        effective_date=date(2027, 6, 1),
        termination_date=date(2027, 6, 30),
        terms=InstrumentTerms(
            effective_date=date(2027, 6, 1),
            maturity_date=date(2027, 6, 30),
            currency="EUR",
            quantity_definition=InstrumentQuantity(quantity=Decimal("10000"), unit="MWh"),
            settlement_definition=SettlementDefinition(settlement_method="physical", delivery_mechanism="pipeline_delivery"),
            parameters={"fixed_price": Decimal("34.50")},
        ),
        party_references=_parties(),
        master_agreement=ma,
        version="1.0.0",
    )
    assert ctr.governing_agreement_reference == "EFET-2024-001"
    assert ctr.is_listed is False
    assert ctr.is_cleared is False
    assert validate_contract(ctr).is_valid is True

    # Two independent OTC contracts with identical economic terms have distinct legal identities
    ctr_twin = create_bilateral_contract(
        contract_id="COMMODEX:CTR:GAS_FWD:OTC-002",
        instrument_reference=iref,
        formation_date=date(2027, 1, 10),
        effective_date=date(2027, 6, 1),
        termination_date=date(2027, 6, 30),
        terms=ctr.terms,
        party_references=_parties(),
        master_agreement=ma,
        version="1.0.0",
    )
    assert ctr.contract_id != ctr_twin.contract_id
    assert ctr.equivalent_to(ctr_twin, ignore_contract_id=False) is False
    assert ctr.equivalent_to(ctr_twin, ignore_contract_id=True) is True

    # Amendment creates a ContractRevisionRecord WITHOUT changing contract_id
    amended = amend_contract(
        ctr,
        new_version="1.1.0",
        effective_date=date(2027, 2, 1),
        recorded_at=UTCTimestamp(datetime(2027, 2, 1, 10, 0, tzinfo=timezone.utc)),
        reason="Updated delivery tolerance",
        changes={"tolerance": Decimal("0.02")},
    )
    assert amended.contract_id == ctr.contract_id
    assert amended.version == "1.1.0"
    assert amended.is_amended is True
    assert len(amended.revisions) == 1
    assert isinstance(amended.revisions[0], ContractRevisionRecord)

    # Lossless JSON round-trip preserves revisions and fingerprint
    rt = InstrumentContract.from_dict(json.loads(json.dumps(amended.to_dict())))
    assert rt.fingerprint() == amended.fingerprint()
    assert len(rt.revisions) == 1

    # Novation creates a BRAND-NEW ContractId pointing back to the replaced contract
    ccp_parties = (
        PartyReference(party_id="PARTY.BUYER", role="buyer"),
        PartyReference(party_id="CCP.ECC", role="central_counterparty"),
    )
    novated = novate_contract(
        amended,
        formation_date=date(2027, 3, 1),
        new_party_references=ccp_parties,
        agreement_key="NOV-ECC-001",
        clearing_house_id="ECC",
    )
    assert novated.contract_id != amended.contract_id
    assert novated.replaces_contract_id == amended.contract_id
    assert novated.is_cleared is True
    assert novated.contract_structure is ContractStructureType.CLEARED_BILATERAL_CONTRACT
    assert validate_contract(novated).is_valid is True

    # Cleared bilateral, physical, and framework -> subsequent transaction contracts
    cleared = create_cleared_bilateral_contract(
        contract_id="COMMODEX:CTR:CLR:001",
        instrument_reference=iref,
        formation_date=date(2027, 1, 15),
        terms=ctr.terms,
        clearing_house_id="ICE_CLEAR_EUROPE",
        party_references=ccp_parties,
    )
    assert validate_contract(cleared).is_valid is True

    phys = create_physical_contract(
        contract_id="COMMODEX:CTR:PHYS:001",
        instrument_reference=iref,
        formation_date=date(2027, 1, 15),
        terms=ctr.terms,
        party_references=_parties(),
    )
    assert phys.market_type is MarketType.PHYSICAL
    assert validate_contract(phys).is_valid is True

    framework = create_framework_contract(
        contract_id="COMMODEX:CTR:FW:2027",
        instrument_reference=iref,
        formation_date=date(2027, 1, 1),
        terms=InstrumentTerms(currency="EUR"),
        party_references=_parties(),
        master_agreement=ma,
    )
    child = create_subsequent_transaction_contract(
        framework,
        contract_id="COMMODEX:CTR:FW:2027-TX1",
        formation_date=date(2027, 1, 20),
        terms=ctr.terms,
    )
    assert child.parent_framework_contract_id == framework.contract_id
    assert validate_contract(child).is_valid is True


def test_section_10_3_listed_vs_otc_attribution_and_validation_guards() -> None:
    listed_attr = get_contract_attribution(ContractStructureType.LISTED_INSTRUMENT)
    otc_attr = get_contract_attribution(MarketType.OTC)

    assert listed_attr.is_listed is True
    assert listed_attr.maturity_owner == "instrument_definition"
    assert listed_attr.contract_quantity_owner == "product_specification"
    assert listed_attr.agreed_execution_price_owner == "trade"
    assert listed_attr.counterparty_owner == "trade_or_clearing_arrangement"
    assert listed_attr.position_quantity_owner == "portfolio"
    assert listed_attr.settlement_owner == "product_specification"

    assert otc_attr.is_listed is False
    assert otc_attr.maturity_owner == "contractual_terms"
    assert otc_attr.contract_quantity_owner == "agreed_contract_quantity"
    assert otc_attr.agreed_execution_price_owner == "contractual_fixed_price"
    assert otc_attr.counterparty_owner == "contractual_party_reference"
    assert otc_attr.settlement_owner == "agreed_contractual_terms"

    # Validation catches missing parties, cash-only physical contract, and multi-leg with <2 legs
    iref = InstrumentReference(instrument_id="COMMODEX:INST:TEST:1")
    bad_phys = InstrumentContract(
        contract_id="COMMODEX:CTR:BAD:PHYS",
        instrument_reference=iref,
        formation_date=date(2027, 1, 1),
        terms=InstrumentTerms(settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="USD")),
        contract_structure=ContractStructureType.PHYSICAL_CONTRACT,
        market_type=MarketType.PHYSICAL,
    )
    res_phys = validate_contract(bad_phys)
    assert res_phys.is_valid is False
    assert {"CTR_PARTIES_REQUIRED", "CTR_PHYSICAL_CASH_ONLY"} <= {e.code for e in res_phys.errors}

    bad_multi = InstrumentContract(
        contract_id="COMMODEX:CTR:BAD:MULTI",
        instrument_reference=iref,
        formation_date=date(2027, 1, 1),
        terms=InstrumentTerms(legs=(InstrumentLeg(leg_id="L1"),)),
        contract_structure=ContractStructureType.MULTI_LEG_CONTRACT,
    )
    assert validate_contract(bad_multi).errors[0].code == "CTR_MULTI_LEG_INSUFFICIENT"

    # Termination date before formation date rejected at construction
    with pytest.raises(ValueError, match="termination_date cannot precede formation_date"):
        InstrumentContract(
            contract_id="COMMODEX:CTR:BAD:DATES",
            instrument_reference=iref,
            formation_date=date(2027, 5, 1),
            termination_date=date(2027, 4, 1),
            terms=InstrumentTerms(),
        )
