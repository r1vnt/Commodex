"""Tests for commodex.instruments.base.identifiers (Sections 5.1 - 5.4)."""

from __future__ import annotations

import ast
from datetime import date
import inspect

import pytest

from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.base import identifiers as id_mod
from commodex.instruments.base.identifiers import (
    ContractId,
    IdentifierRegistry,
    IdentifierScheme,
    IdentityLevel,
    InstrumentId,
    InstrumentRevisionId,
    LegId,
    ProductId,
    compare_identifiers,
    create_contract_id,
    create_instrument_id,
    create_leg_id,
    create_revision_id,
    detect_identifier_collision,
    get_identifier_components,
    get_product_identifier,
    normalise_instrument_id,
    parse_instrument_id,
    resolve_canonical_id,
    resolve_external_id,
    validate_instrument_id,
)


def test_section_5_1_and_5_3_creation_parsing_normalisation_and_components() -> None:
    # Deterministic listed futures instrument ID (same across trades)
    prod = ProductId("COMMODEX:PROD:CRUDE_FUT")
    inst1 = create_instrument_id(prod, series="2027Z", venue_id="XCME")
    inst2 = create_instrument_id("comModex:prod:crude_fut", series="2027z", venue_id="xcme")
    assert inst1 == inst2
    assert str(inst1) == "COMMODEX:INST:CRUDE_FUT:XCME:2027Z"
    assert isinstance(inst1, InstrumentId)

    # Parse, normalise, validate, extract product & components
    parsed = parse_instrument_id(inst1)
    assert parsed.kind is IdentityLevel.INSTRUMENT
    assert parsed.product_id == ProductId("COMMODEX:PROD:CRUDE_FUT")
    assert parsed.venue_code == "XCME"
    assert parsed.series_code == "2027Z"
    assert get_product_identifier(inst1) == ProductId("COMMODEX:PROD:CRUDE_FUT")
    comps = get_identifier_components(inst1)
    assert comps["product_code"] == "CRUDE_FUT"
    assert comps["series_code"] == "2027Z"

    assert normalise_instrument_id("commodex:inst:crude_fut:xcme:2027z") == str(inst1)
    assert validate_instrument_id(inst1) is True

    # Leg ID creation & product extraction
    leg = create_leg_id(inst1, "floating", index=1)
    assert isinstance(leg, LegId)
    assert parse_instrument_id(leg).kind is IdentityLevel.LEG
    assert parse_instrument_id(leg).leg_code == "FLOATING_1"
    assert get_product_identifier(leg) == ProductId("COMMODEX:PROD:CRUDE_FUT")

    # UTI must be rejected as an instrument identifier
    with pytest.raises(ValueError, match="UTI"):
        validate_instrument_id("UTI:12345678901234567890ABC")


def test_section_5_4_otc_contracts_amendments_novation_and_ticker_changes() -> None:
    prod = ProductId("COMMODEX:PROD:GAS_SWAP")

    # Two independent OTC agreements with identical economic terms have distinct contractual IDs
    c1 = create_contract_id(product_id=prod, agreement_key="ISDA-2027-001")
    c2 = create_contract_id(product_id=prod, agreement_key="ISDA-2027-002")
    assert isinstance(c1, ContractId) and isinstance(c2, ContractId)
    assert c1 != c2
    cmp_otc = compare_identifiers(c1, c2)
    assert cmp_otc.equal is False
    assert cmp_otc.same_product is True
    assert cmp_otc.same_contract is False
    assert cmp_otc.relationship == "distinct_contracts_same_product"

    # Unique OTC contracts without explicit keys also get distinct IDs
    u1 = create_contract_id(product_id=prod, unique=True)
    u2 = create_contract_id(product_id=prod, unique=True)
    assert u1 != u2

    # Amendment creates a new revision ID without changing the ContractId
    rev1 = create_revision_id(c1, 1)
    rev2 = create_revision_id(c1, 2)
    assert isinstance(rev1, InstrumentRevisionId)
    assert rev1 != rev2
    assert str(rev1).startswith(str(c1))

    # Contract replacement / novation creates a brand-new ContractId
    c1_novated = create_contract_id(
        product_id=prod,
        agreement_key="ISDA-2027-001",
        replaces_contract_id=c1,
    )
    assert c1_novated != c1
    assert get_product_identifier(c1_novated) == prod

    # External ticker change does NOT change canonical InstrumentId
    inst = create_instrument_id("COMMODEX:PROD:BRENT_FUT", series="2027Z")
    reg = IdentifierRegistry()
    old_alias = reg.register_alias(
        "BRNZ27",
        inst,
        scheme=IdentifierScheme.EXCHANGE_CONTRACT_CODE,
        namespace="IFEU",
        effective_period=EffectivePeriod(date(2026, 1, 1), date(2026, 7, 1)),
    )
    assert old_alias.canonical_id == inst
    reg.register_alias(
        "BZ27",
        inst,
        scheme=IdentifierScheme.EXCHANGE_CONTRACT_CODE,
        namespace="IFEU",
        effective_period=EffectivePeriod(date(2026, 7, 1), None),
    )

    assert (
        resolve_canonical_id(
            "EXCHANGE_CONTRACT_CODE:IFEU:BRNZ27",
            registry=reg,
            effective_date=date(2026, 3, 1),
        )
        == inst
    )
    assert (
        resolve_canonical_id(
            "EXCHANGE_CONTRACT_CODE:IFEU:BZ27",
            registry=reg,
            effective_date=date(2026, 9, 1),
        )
        == inst
    )
    ext_after = resolve_external_id(
        inst,
        registry=reg,
        scheme=IdentifierScheme.EXCHANGE_CONTRACT_CODE,
        namespace="IFEU",
        effective_date=date(2026, 9, 1),
    )
    assert [e.value for e in ext_after] == ["BZ27"]

    # Comparing old alias vs new alias across ticker change (or alias vs canonical)
    cmp_alias = compare_identifiers(
        "EXCHANGE_CONTRACT_CODE:IFEU:BZ27",
        inst,
        registry=reg,
        effective_date=date(2026, 9, 1),
    )
    assert cmp_alias.equal is True
    assert cmp_alias.same_instrument is True
    assert cmp_alias.relationship == "identical"


def test_section_5_3_collision_detection_and_no_builtin_hash_usage() -> None:
    inst_a = create_instrument_id("COMMODEX:PROD:COPPER", series="2027H")
    inst_b = create_instrument_id("COMMODEX:PROD:COPPER", series="2027M")

    reg = IdentifierRegistry()
    reg.register_alias(
        "HGH27",
        inst_a,
        scheme=IdentifierScheme.EXCHANGE_CONTRACT_CODE,
        namespace="XCEC",
    )
    assert (
        detect_identifier_collision(
            "HGH27",
            inst_b,
            registry=reg,
            scheme=IdentifierScheme.EXCHANGE_CONTRACT_CODE,
            namespace="XCEC",
        )
        is True
    )
    assert (
        detect_identifier_collision(
            "HGH27",
            inst_a,
            registry=reg,
            scheme=IdentifierScheme.EXCHANGE_CONTRACT_CODE,
            namespace="XCEC",
        )
        is False
    )

    # Map-based collision check
    assert detect_identifier_collision("SYM1", inst_b, existing_bindings={"SYM1": str(inst_a)}) is True
    assert detect_identifier_collision("SYM1", inst_a, existing_bindings={"SYM1": str(inst_a)}) is False

    # Verify built-in hash() is never called anywhere in identifiers.py AST
    tree = ast.parse(inspect.getsource(id_mod))
    hash_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "hash"
    ]
    assert hash_calls == []
