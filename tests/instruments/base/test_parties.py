"""Tests for commodex.instruments.base.parties (Sections 12.1 & 12.2)."""

from __future__ import annotations

from datetime import date

import pytest

from commodex.instruments.base.contract import create_bilateral_contract
from commodex.instruments.base.parties import (
    FORBIDDEN_PARTY_FIELDS,
    CounterpartyResolverProtocol,
    PartyRelationship,
    PartyRole,
    get_parties,
    get_party,
    get_party_by_role,
    get_roles_for_party,
    resolve_counterparty_reference,
    validate_party_relationships,
    validate_party_roles,
)
from commodex.instruments.base.types import InstrumentReference, InstrumentTerms, PartyReference


class _StubCounterpartyResolver:
    def __init__(self, records: dict[str, dict[str, object]]) -> None:
        self._records = records

    def resolve_party(self, party_id: str, *, role=None, context=None):
        return self._records[party_id]


def test_section_12_1_all_twenty_one_party_roles() -> None:
    expected = {
        "buyer",
        "seller",
        "payer",
        "receiver",
        "fixed_payer",
        "floating_payer",
        "option_holder",
        "option_writer",
        "issuer",
        "borrower",
        "lender",
        "supplier",
        "offtaker",
        "shipper",
        "carrier",
        "storage_operator",
        "capacity_holder",
        "clearing_member",
        "central_counterparty",
        "agent",
        "guarantor",
    }
    assert len(PartyRole) == 21
    assert {r.value for r in PartyRole} == expected


def test_section_12_2_party_queries_validation_and_opaque_resolution() -> None:
    p_sup = PartyReference(party_id="ENT.PRODUCER", role=PartyRole.SUPPLIER)
    p_off = PartyReference(party_id="ENT.UTILITY", role=PartyRole.OFFTAKER)
    p_gua = PartyReference(party_id="ENT.BANK_G", role=PartyRole.GUARANTOR)
    p_car = PartyReference(party_id="ENT.VESSEL_CO", role=PartyRole.CARRIER)
    p_shp = PartyReference(party_id="ENT.PRODUCER", role=PartyRole.SHIPPER)

    ctr = create_bilateral_contract(
        contract_id="COMMODEX:CTR:OFFTAKE:001",
        instrument_reference=InstrumentReference(instrument_id="COMMODEX:INST:LNG:2027"),
        formation_date=date(2027, 1, 5),
        terms=InstrumentTerms(currency="USD"),
        party_references=(p_sup, p_off, p_gua, p_car, p_shp),
    )

    assert len(get_parties(ctr)) == 5
    assert get_party(ctr, "ENT.UTILITY") == p_off
    assert get_party(ctr, "ENT.PRODUCER", role=PartyRole.SHIPPER) == p_shp
    assert get_party_by_role(ctr, PartyRole.GUARANTOR) == (p_gua,)
    assert get_roles_for_party(ctr, "ENT.PRODUCER") == ("shipper", "supplier")

    # Role and relationship validation succeed for coherent multi-party supply contract
    assert validate_party_roles(ctr, required_roles=(PartyRole.SUPPLIER, PartyRole.OFFTAKER)).is_valid is True
    rels = (
        PartyRelationship(
            relationship_type="guarantee",
            from_party_id="ENT.BANK_G",
            to_party_id="ENT.UTILITY",
            from_role=PartyRole.GUARANTOR,
            to_role=PartyRole.OFFTAKER,
        ),
    )
    assert validate_party_relationships(ctr, relationships=rels).is_valid is True

    # Opposing roles on same party rejected
    bad_same = (
        PartyReference(party_id="ENT.SELF", role=PartyRole.BUYER),
        PartyReference(party_id="ENT.SELF", role=PartyRole.SELLER),
    )
    res_bad = validate_party_roles(bad_same)
    assert res_bad.is_valid is False
    assert res_bad.errors[0].code == "PARTY_CONFLICTING_ROLES"

    # Unmatched complementary role and self-relationship rejected
    only_holder = (PartyReference(party_id="ENT.A", role=PartyRole.OPTION_HOLDER),)
    res_unmatched = validate_party_relationships(
        only_holder,
        relationships=(
            PartyRelationship(relationship_type="guarantee", from_party_id="ENT.A", to_party_id="ENT.A"),
        ),
    )
    assert res_unmatched.is_valid is False
    assert {"PARTY_UNMATCHED_COMPLEMENTARY_ROLE", "PARTY_SELF_RELATIONSHIP"} <= {e.code for e in res_unmatched.errors}

    # Opaque external resolution succeeds for clean reference records and rejects banking/KYC PII
    resolver = _StubCounterpartyResolver(
        {
            "ENT.UTILITY": {
                "entity_name": "Synthetic Utility Corp",
                "legal_entity_identifier": "549300SYNTH0000001",
                "jurisdiction": "GB",
            },
            "ENT.LEAKY": {
                "entity_name": "Leaky Record",
                "iban": "GB29NWBK60161331926819",
                "kyc_dossier": "SENSITIVE",
            },
        }
    )
    assert isinstance(resolver, CounterpartyResolverProtocol)
    resolved = resolve_counterparty_reference(p_off, resolver=resolver)
    assert resolved.legal_entity_identifier == "549300SYNTH0000001"

    assert "iban" in FORBIDDEN_PARTY_FIELDS and "kyc_dossier" in FORBIDDEN_PARTY_FIELDS
    with pytest.raises(ValueError, match="Sensitive counterparty/banking/KYC"):
        resolve_counterparty_reference(
            PartyReference(party_id="ENT.LEAKY", role=PartyRole.BUYER),
            resolver=resolver,
        )
